"""Find the chunks most relevant to a question, for one user only.

Three steps:
  1. Semantic search: pgvector finds chunks whose meaning is closest to the
     question, even when they use different words ("spending plan" vs "budget").
  2. BM25 keyword search: finds chunks that share exact words with the
     question, which embeddings handle poorly (names, "Q4", numbers).
  3. Fusion and reranking: reciprocal rank fusion merges the two ranked
     lists, then a cross-encoder reads the question together with each
     candidate and rescores it.

Every database query runs inside db.user_transaction(), so row-level
security guarantees that only this user's chunks can ever be returned.
"""

import re
import time
from dataclasses import dataclass, replace
from datetime import date, datetime

import numpy as np
import psycopg
from rank_bm25 import BM25Okapi

from . import config, db
from .embeddings import embed_query, rerank


@dataclass
class Hit:
    """One retrieved chunk, with the details of the email it came from."""
    chunk_id: int
    email_id: int
    thread_id: str
    content: str
    sender: str
    subject: str
    sent_at: datetime | None
    link: str
    kind: str
    filename: str | None
    attachment_id: int | None = None
    score: float = 0.0


@dataclass
class Filters:
    """Optional limits on which emails to search."""
    sender: str | None = None  # part of the sender's name or address
    after: date | None = None  # on or after this day
    before: date | None = None  # on or before this day

    def is_empty(self):
        return not (self.sender or self.after or self.before)

    def sql_params(self):
        return {"sender": self.sender, "sender_like": f"%{self.sender}%" if self.sender else None,
                "after": self.after, "before": self.before}

    def matches(self, hit):
        """The same rules as FILTER_SQL, for results that come from BM25."""
        if self.sender and self.sender.lower() not in (hit.sender or "").lower():
            return False
        day = hit.sent_at.date() if hit.sent_at else None
        if self.after and (day is None or day < self.after):
            return False
        if self.before and (day is None or day > self.before):
            return False
        return True


COLUMNS = """c.id, c.email_id, e.thread_id, c.content, e.sender, e.subject, e.sent_at,
             e.link, c.kind, c.filename, c.attachment_id"""

FILTER_SQL = """(%(sender)s::text IS NULL OR e.sender ILIKE %(sender_like)s)
            AND (%(after)s::date IS NULL OR e.sent_at >= %(after)s::date)
            AND (%(before)s::date IS NULL OR e.sent_at < %(before)s::date + 1)"""


# ---------------------------------------------------------------- semantic search

def _tune_vector_index(conn):
    """Let the HNSW index look further, so that filters (including row-level
    security, which hides other users' rows) cannot leave too few results."""
    conn.execute("SET LOCAL hnsw.ef_search = 200")
    try:
        with conn.transaction():  # a savepoint, because older pgvector lacks this setting
            conn.execute("SET LOCAL hnsw.iterative_scan = strict_order")
    except psycopg.Error:
        pass


def semantic_search(conn, user_id, query_vector, filters, limit):
    """The chunks whose embeddings are closest to the question's embedding."""
    sql = f"""
        SELECT {COLUMNS}, 1 - (c.embedding <=> %(vector)s) AS score
        FROM chunks c JOIN emails e ON e.id = c.email_id
        WHERE {FILTER_SQL}
        ORDER BY c.embedding <=> %(vector)s
        LIMIT %(limit)s
    """
    with db.user_transaction(conn, user_id):
        _tune_vector_index(conn)
        rows = conn.execute(sql, {**filters.sql_params(), "vector": query_vector, "limit": limit}).fetchall()
    return [Hit(*row) for row in rows]


# ---------------------------------------------------------------- BM25 keyword search

STOPWORDS = set("""a about all an and any are as at be by can could did do does for from
    had has have how i in is it me my of on or our please say said show tell than that
    the their them then there these this to was we were what when where which who why
    will with would you your""".split())


def tokenize(text):
    """Lowercase words and numbers, keeping things like "q4", "224,000" and "1.8m" whole."""
    words = re.findall(r"[a-z0-9]+(?:[.,'][a-z0-9]+)*", text.lower())
    return [word for word in words if word not in STOPWORDS]


_bm25_cache = {}  # user_id -> (signature, hits, index); rebuilt when that user's chunks change


def _bm25_index(conn, user_id):
    """Build (or reuse) a BM25 index over this user's chunks only."""
    with db.user_transaction(conn, user_id):
        signature = tuple(conn.execute("SELECT count(*), coalesce(max(id), 0) FROM chunks").fetchone())
        cached = _bm25_cache.get(user_id)
        if cached and cached[0] == signature:
            return cached[1], cached[2]
        rows = conn.execute(
            f"SELECT {COLUMNS}, 0.0 FROM chunks c JOIN emails e ON e.id = c.email_id ORDER BY c.id"
        ).fetchall()
    hits = [Hit(*row) for row in rows]
    index = BM25Okapi([tokenize(hit.content) for hit in hits]) if hits else None
    _bm25_cache[user_id] = (signature, hits, index)
    return hits, index


def bm25_search(conn, user_id, query, filters, limit):
    """The chunks that best match the question's keywords."""
    hits, index = _bm25_index(conn, user_id)
    tokens = tokenize(query)
    if index is None or not tokens:
        return []
    scores = index.get_scores(tokens)
    results = []
    for position in sorted(range(len(hits)), key=lambda i: scores[i], reverse=True):
        if scores[position] <= 0 or len(results) >= limit:
            break
        if filters.matches(hits[position]):
            results.append(replace(hits[position], score=float(scores[position])))
    return results


# ---------------------------------------------------------------- fusion and reranking

def fuse(*ranked_lists, k=60):
    """Reciprocal rank fusion: a chunk ranked high in either list ends up high."""
    scores, hits = {}, {}
    for ranked in ranked_lists:
        for rank, hit in enumerate(ranked):
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1 / (k + rank + 1)
            hits.setdefault(hit.chunk_id, hit)
    return [replace(hits[chunk_id], score=scores[chunk_id])
            for chunk_id in sorted(scores, key=scores.get, reverse=True)]


def as_probabilities(scores):
    """Cross-encoders return either probabilities (0 to 1) or raw scores
    (logits), depending on the model and library version. Convert to 0 to 1."""
    scores = np.asarray(scores, dtype=float)
    if scores.size and (scores.min() < 0 or scores.max() > 1):
        scores = 1 / (1 + np.exp(-scores))
    return scores


def search(conn, user_id, query, question, filters, timings, min_score=None, fused_order=False):
    """Hybrid search: semantic + BM25, fused, then reranked against the full question.

    query is the short search text (e.g. "Q4 budget"); question is what the
    user typed, which the reranker reads. Timings are added to `timings`.
    With fused_order=True, every candidate is returned in the order semantic and
    keyword search agreed on (reranker scores attached, no cutoff): a fallback
    for when the reranker rejects everything.
    """
    started = time.perf_counter()
    semantic = semantic_search(conn, user_id, embed_query(query), filters, config.SEARCH_CANDIDATES)
    timings["semantic_seconds"] = time.perf_counter() - started

    started = time.perf_counter()
    keyword = bm25_search(conn, user_id, query, filters, config.SEARCH_CANDIDATES)
    timings["bm25_seconds"] = time.perf_counter() - started

    started = time.perf_counter()
    candidates = fuse(semantic, keyword)
    scores = as_probabilities(rerank(question, [hit.content for hit in candidates]))
    ranked = sorted(zip(candidates, scores), key=lambda pair: pair[1], reverse=True)
    timings["rerank_seconds"] = time.perf_counter() - started
    timings["candidates"] = len(candidates)
    timings["best_rerank_score"] = float(scores.max()) if len(scores) else 0.0
    if fused_order:
        return [replace(hit, score=float(score)) for hit, score in zip(candidates, scores)]
    # Drop sources the reranker considers unrelated to the question
    cutoff = config.RERANK_MIN_SCORE if min_score is None else min_score
    return [replace(hit, score=float(score)) for hit, score in ranked if score >= cutoff]


def expand_threads(conn, user_id, hits):
    """Add every other chunk from the conversations the hits belong to, so a
    summary sees whole conversations rather than isolated messages."""
    thread_ids = list(dict.fromkeys(hit.thread_id for hit in hits if hit.thread_id))
    if not thread_ids:
        return hits
    sql = f"""
        SELECT {COLUMNS}, 0.0
        FROM chunks c JOIN emails e ON e.id = c.email_id
        WHERE e.thread_id = ANY(%(threads)s)
        ORDER BY e.sent_at, c.chunk_index
    """
    with db.user_transaction(conn, user_id):
        rows = conn.execute(sql, {"threads": thread_ids}).fetchall()
    have = {hit.chunk_id for hit in hits}
    return hits + [Hit(*row) for row in rows if row[0] not in have]


def sender_exists(conn, user_id, sender):
    """True if any of this user's emails come from a sender matching the text."""
    with db.user_transaction(conn, user_id):
        row = conn.execute("SELECT 1 FROM emails WHERE sender ILIKE %s LIMIT 1", (f"%{sender}%",)).fetchone()
    return row is not None


def latest_emails(conn, user_id, filters, limit):
    """The most recent emails matching the filters, newest first (one chunk each).

    Used for questions like "When did I last hear from the marketing team?",
    where the answer is a sort by date, not a similarity search.
    """
    sql = f"""
        SELECT {COLUMNS}, 0.0
        FROM emails e JOIN chunks c ON c.email_id = e.id AND c.chunk_index = 0
        WHERE {FILTER_SQL}
        ORDER BY e.sent_at DESC NULLS LAST
        LIMIT %(limit)s
    """
    with db.user_transaction(conn, user_id):
        rows = conn.execute(sql, {**filters.sql_params(), "limit": limit}).fetchall()
    return [Hit(*row) for row in rows]
