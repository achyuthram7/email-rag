"""Evaluate the pipeline: accuracy against the answer key, latency, and throughput.

Usage (from the project folder, with the virtual environment active):
    python scripts/evaluate.py                    # full evaluation with the configured models
    python scripts/evaluate.py --tag baseline     # label this run

Compare other models by overriding settings for one run, for example:
    LLM_MODEL=llama3.1:8b python scripts/evaluate.py --tag llama3.1-8b

What it measures:
  Retrieval   did the right emails come back? (hit rate and recall against answer_key.json)
  Answers     does the answer contain the expected facts? (exact fact matching)
  Planning    did the planner pick the right kind of question?
  Latency     planning, search (semantic, keyword, rerank), generation: median and 95th percentile
  Throughput  embedding speed on a realistic batch, retrieval speed without the LLM

Writes data/metrics/evaluation_<tag>.json and docs/evaluation_results_<tag>.md.
"""

import argparse
import json
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from emailrag import config, db, retrieval  # noqa: E402
from emailrag.answering import answer_question  # noqa: E402
from emailrag.embeddings import embed_passages, embed_query, get_model, get_reranker, rerank  # noqa: E402
from emailrag.retrieval import Filters  # noqa: E402


def expected_intent(question):
    """The kind of question each test question is, for checking the planner."""
    text = question.lower()
    if text.startswith("show me"):
        return "list"
    if "last hear" in text:
        return "latest"
    if text.startswith("summarize"):
        return "summarize"
    return "answer"


def normalize(text):
    """Lowercase and unify money formats, so '$1.71 million' matches '$1.71M'."""
    text = text.lower().replace(" million", "m").replace("$", "")
    return re.sub(r"\s+", " ", text)


def percentile(values, share):
    values = sorted(values)
    if not values:
        return 0.0
    index = min(len(values) - 1, max(0, round(share * (len(values) - 1))))
    return values[index]


def stage_summary(values):
    return {"p50": percentile(values, 0.5), "p95": percentile(values, 0.95),
            "mean": statistics.mean(values) if values else 0.0}


def message_ids(conn, user_id, email_ids):
    """Message-ID headers for retrieved emails, to compare with the answer key."""
    with db.user_transaction(conn, user_id):
        rows = conn.execute("SELECT message_id FROM emails WHERE id = ANY(%s)", (list(email_ids),)).fetchall()
    return {row[0] for row in rows}


def relevant_ids(conn, user_id, question, expected_ids):
    """The answer key lists whole conversations. For "What did Sarah say..." only
    Sarah's own emails are relevant, not the user's replies, so keep just those."""
    match = re.match(r"what did (\w+) (?:say|write|mention)", question.lower())
    if not match:
        return set(expected_ids)
    with db.user_transaction(conn, user_id):
        rows = conn.execute("SELECT message_id FROM emails WHERE message_id = ANY(%s) AND sender ILIKE %s",
                            (list(expected_ids), f"%{match.group(1)}%")).fetchall()
    return {row[0] for row in rows} or set(expected_ids)


def benchmark_embedding(admin, target=640):
    """Embed a realistic batch of stored chunks; returns chunks per second."""
    texts = [row[0] for row in admin.execute("SELECT content FROM chunks ORDER BY id LIMIT 400").fetchall()]
    if not texts:
        return {}
    batch = (texts * (target // len(texts) + 1))[:target]
    started = time.perf_counter()
    embed_passages(batch, batch_size=32)
    seconds = time.perf_counter() - started
    words = statistics.mean(len(text.split()) for text in batch)
    return {"chunks": len(batch), "seconds": seconds, "chunks_per_second": len(batch) / seconds,
            "mean_words_per_chunk": words}


def benchmark_retrieval(conn, questions, repeats=3):
    """Search latency without the LLM: semantic, keyword, rerank and total."""
    stages = {"semantic_seconds": [], "bm25_seconds": [], "rerank_seconds": [], "total_seconds": []}
    for item in questions:
        for _ in range(repeats):
            timings, started = {}, time.perf_counter()
            retrieval.search(conn, item["user"], item["question"], item["question"], Filters(), timings)
            timings["total_seconds"] = time.perf_counter() - started
            for stage in stages:
                stages[stage].append(timings.get(stage, 0.0))
    return {stage: stage_summary(values) for stage, values in stages.items()}


def evaluate_question(conn, item):
    result = answer_question(conn, item["user"], item["question"])
    expected_ids = relevant_ids(conn, item["user"], item["question"], item["expected_message_ids"])
    retrieved_ids = message_ids(conn, item["user"], {hit.email_id for hit in result.sources})
    found_facts = [fact for fact in item["expected_facts"] if normalize(fact) in normalize(result.answer)]
    return {
        "user": item["user"],
        "question": item["question"],
        "expected_intent": expected_intent(item["question"]),
        "planned_intent": result.plan.intent,
        "retrieval_hit": bool(expected_ids & retrieved_ids),
        "retrieval_recall": len(expected_ids & retrieved_ids) / len(expected_ids) if expected_ids else 0.0,
        "sources": len(result.sources),
        "expected_facts": item["expected_facts"],
        "found_facts": found_facts,
        "fact_score": len(found_facts) / len(item["expected_facts"]) if item["expected_facts"] else 0.0,
        "answer": result.answer,
        "timings": result.timings,
        "generation": result.generation,
    }


def summarize_results(rows):
    def mean(key, subset=None):
        subset = rows if subset is None else subset
        return statistics.mean(row[key] for row in subset) if subset else 0.0

    by_intent = {}
    for intent in ("answer", "list", "latest", "summarize"):
        subset = [row for row in rows if row["expected_intent"] == intent]
        if subset:
            by_intent[intent] = {"questions": len(subset), "retrieval_recall": mean("retrieval_recall", subset),
                                 "fact_score": mean("fact_score", subset)}
    stages = {}
    for stage in ("plan_seconds", "retrieval_seconds", "generation_seconds", "total_seconds"):
        stages[stage] = stage_summary([row["timings"].get(stage, 0.0) for row in rows])
    speeds = [row["generation"]["tokens_per_second"] for row in rows if row["generation"]]
    return {
        "questions": len(rows),
        "retrieval_hit_rate": mean("retrieval_hit"),
        "retrieval_recall": mean("retrieval_recall"),
        "fact_score": mean("fact_score"),
        "fully_correct": sum(row["fact_score"] == 1.0 for row in rows) / len(rows),
        "planner_accuracy": sum(row["planned_intent"] == row["expected_intent"] for row in rows) / len(rows),
        "by_intent": by_intent,
        "latency": stages,
        "tokens_per_second": statistics.mean(speeds) if speeds else 0.0,
    }


def markdown_report(report):
    s, cfg = report["summary"], report["config"]
    lines = [
        f"# Evaluation results: {report['tag']}",
        "",
        f"Run {report['time'][:16].replace('T', ' ')} UTC. LLM `{cfg['llm_model']}`, embeddings "
        f"`{cfg['embedding_model']}`, reranker `{cfg['rerank_model']}`. {s['questions']} questions "
        "from `data/synthetic/answer_key.json`.",
        "",
        "## Summary",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| Retrieval hit rate (an expected email was retrieved) | {s['retrieval_hit_rate']:.0%} |",
        f"| Retrieval recall (share of expected emails retrieved) | {s['retrieval_recall']:.0%} |",
        f"| Answer fact score (share of expected facts in the answer) | {s['fact_score']:.0%} |",
        f"| Fully correct answers (all expected facts present) | {s['fully_correct']:.0%} |",
        f"| Planner chose the right question type | {s['planner_accuracy']:.0%} |",
        f"| Generation speed | {s['tokens_per_second']:.0f} tokens/s |",
        "",
        "## Accuracy by question type",
        "",
        "| Type | Questions | Retrieval recall | Fact score |",
        "|---|---|---|---|",
    ]
    for intent, values in s["by_intent"].items():
        lines.append(f"| {intent} | {values['questions']} | {values['retrieval_recall']:.0%} | "
                     f"{values['fact_score']:.0%} |")
    lines += ["", "## End-to-end latency per question (warm models)", "",
              "| Stage | Median | 95th percentile | Mean |", "|---|---|---|---|"]
    names = {"plan_seconds": "Planning (LLM)", "retrieval_seconds": "Retrieval",
             "generation_seconds": "Answer generation (LLM)", "total_seconds": "Total"}
    for stage, label in names.items():
        v = s["latency"][stage]
        lines.append(f"| {label} | {v['p50']:.2f} s | {v['p95']:.2f} s | {v['mean']:.2f} s |")
    r = report["retrieval_benchmark"]
    lines += ["", "## Retrieval latency without the LLM", "",
              f"Each test question was searched {report['retrieval_repeats']} "
              f"time{'s' if report['retrieval_repeats'] != 1 else ''}.", "",
              "| Stage | Median | 95th percentile |", "|---|---|---|"]
    for stage, label in (("semantic_seconds", "Semantic search (pgvector)"), ("bm25_seconds", "Keyword search (BM25)"),
                         ("rerank_seconds", "Fusion and reranking"), ("total_seconds", "Total, including query embedding")):
        lines.append(f"| {label} | {r[stage]['p50'] * 1000:.0f} ms | {r[stage]['p95'] * 1000:.0f} ms |")
    e = report["embedding_benchmark"]
    if e:
        lines += ["", "## Embedding throughput", "",
                  f"{e['chunks']} stored chunks (about {e['mean_words_per_chunk']:.0f} words each) embedded in "
                  f"{e['seconds']:.2f} s: **{e['chunks_per_second']:.0f} chunks/s**. "
                  f"Model load and warm-up: {report['model_load_seconds']:.1f} s."]
    lines += ["", "## Per question", "",
              "| User | Question | Type (planned) | Recall | Facts found | Total |", "|---|---|---|---|---|---|"]
    for row in report["results"]:
        planned = row["planned_intent"] + ("" if row["planned_intent"] == row["expected_intent"] else " ✗")
        lines.append(f"| {row['user']} | {row['question']} | {planned} | {row['retrieval_recall']:.0%} | "
                     f"{len(row['found_facts'])}/{len(row['expected_facts'])} | "
                     f"{row['timings']['total_seconds']:.1f} s |")
    missed = [row for row in report["results"] if row["fact_score"] < 1.0]
    if missed:
        lines += ["", "## Answers with missing facts", ""]
        for row in missed:
            missing = [fact for fact in row["expected_facts"] if fact not in row["found_facts"]]
            lines += [f"**{row['user']}: {row['question']}** (missing: {', '.join(missing)})", "",
                      "> " + row["answer"].replace("\n", "\n> "), ""]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tag", default="baseline", help="a label for this run, used in file names")
    parser.add_argument("--repeats", type=int, default=3, help="retrieval benchmark repeats per question")
    args = parser.parse_args()

    questions = json.loads((PROJECT_DIR / "data" / "synthetic" / "answer_key.json").read_text())["questions"]
    conn, admin = db.connect(), db.connect_admin()

    print("Loading models...")
    started = time.perf_counter()
    get_model(), get_reranker()
    embed_query("warm-up"), rerank("warm-up", ["warm-up"])
    model_load_seconds = time.perf_counter() - started

    print("Benchmarking embedding throughput...")
    embedding = benchmark_embedding(admin)
    print("Benchmarking retrieval latency...")
    retrieval_bench = benchmark_retrieval(conn, questions, args.repeats)

    print("Warming up the LLM (not counted)...")
    answer_question(conn, questions[0]["user"], questions[0]["question"])

    rows = []
    for number, item in enumerate(questions, start=1):
        row = evaluate_question(conn, item)
        rows.append(row)
        print(f"[{number}/{len(questions)}] {item['user']}: {item['question']} -> recall "
              f"{row['retrieval_recall']:.0%}, facts {len(row['found_facts'])}/{len(row['expected_facts'])}, "
              f"{row['timings']['total_seconds']:.1f} s")

    report = {
        "tag": args.tag,
        "time": datetime.now(timezone.utc).isoformat(),
        "config": {"llm_model": config.LLM_MODEL, "embedding_model": config.EMBEDDING_MODEL,
                   "rerank_model": config.RERANK_MODEL, "rerank_min_score": config.RERANK_MIN_SCORE,
                   "llm_context_tokens": config.LLM_CONTEXT_TOKENS},
        "model_load_seconds": model_load_seconds,
        "embedding_benchmark": embedding,
        "retrieval_benchmark": retrieval_bench,
        "retrieval_repeats": args.repeats,
        "summary": summarize_results(rows),
        "results": rows,
    }
    config.METRICS_DIR.mkdir(parents=True, exist_ok=True)
    json_path = config.METRICS_DIR / f"evaluation_{args.tag}.json"
    json_path.write_text(json.dumps(report, indent=2, default=str))
    docs = PROJECT_DIR / "docs"
    docs.mkdir(exist_ok=True)
    md_path = docs / f"evaluation_results_{args.tag}.md"
    md_path.write_text(markdown_report(report))

    s = report["summary"]
    print(f"\nRetrieval hit rate {s['retrieval_hit_rate']:.0%} | recall {s['retrieval_recall']:.0%} | "
          f"fact score {s['fact_score']:.0%} | fully correct {s['fully_correct']:.0%} | "
          f"planner {s['planner_accuracy']:.0%}")
    print(f"Median total {s['latency']['total_seconds']['p50']:.1f} s | "
          f"generation {s['tokens_per_second']:.0f} tokens/s | "
          f"embedding {embedding.get('chunks_per_second', 0):.0f} chunks/s")
    print(f"Saved {json_path} and {md_path}")


if __name__ == "__main__":
    main()
