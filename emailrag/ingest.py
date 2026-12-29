"""Load emails from an .mbox file into the database for one user.

Usage (from the project folder, with the virtual environment active):
    python -m emailrag.ingest --user alice data/synthetic/alice.mbox

Running it again is safe: emails already stored for that user are skipped.
Add --replace to delete this user's previously imported mbox emails first and
import them fresh (for example after improving attachment extraction).
Timing results are printed and appended to data/metrics/ingest_runs.jsonl.
"""

import argparse
import json
import mailbox
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import config, db
from .chunking import chunk_email
from .embeddings import embed_passages, get_model
from .extract_text import MAX_ATTACHMENT_BYTES
from .media import media_kind
from .parsing import ParsedEmail, parse_email

BATCH_SIZE = 50  # emails embedded together; bigger batches use the GPU better


def read_mbox(path):
    """Yield (raw bytes, extra fields) for every email in an .mbox file."""
    box = mailbox.mbox(path, create=False)
    for key in box.iterkeys():
        yield box.get_bytes(key), {}


def existing_message_ids(conn, user_id):
    """Message-IDs already stored for this user, so reruns skip them."""
    with db.user_transaction(conn, user_id):
        rows = conn.execute("SELECT message_id FROM emails").fetchall()
    return {row[0] for row in rows}


def store_email(conn, user_id, email, source, chunks, vectors, extraction):
    """Insert one email, its original attachments and its chunks in one transaction (all or nothing)."""
    with db.user_transaction(conn, user_id):
        row = conn.execute(
            """
            INSERT INTO emails (user_id, message_id, gmail_id, thread_id, sender, recipients,
                                subject, sent_at, body, link, source)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (user_id, message_id) DO NOTHING
            RETURNING id
            """,
            (user_id, email.message_id, email.gmail_id, email.thread_id, email.sender,
             email.recipients, email.subject, email.sent_at, email.body, email.link, source),
        ).fetchone()
        if row is None:
            return False  # stored by an earlier run in the meantime
        email_id = row[0]
        if not email.link:  # local emails link to this app's email viewer
            conn.execute("UPDATE emails SET link = %s WHERE id = %s",
                         (f"{config.APP_BASE_URL}/emails/{email_id}", email_id))
        attachment_ids = []  # keep the original files, so answers can show them
        for attachment, how in zip(email.attachments, extraction):
            limit = (config.MAX_MEDIA_BYTES if media_kind(attachment.filename, attachment.content_type)
                     else MAX_ATTACHMENT_BYTES)
            keep = len(attachment.data) <= limit
            attachment_ids.append(conn.execute(
                """INSERT INTO attachments (user_id, email_id, filename, content_type, size_bytes, data, extraction)
                   VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                (user_id, email_id, attachment.filename, attachment.content_type, len(attachment.data),
                 attachment.data if keep else None, how),
            ).fetchone()[0])
        with conn.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO chunks (user_id, email_id, chunk_index, kind, filename, content, embedding,
                                    attachment_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [(user_id, email_id, index, chunk["kind"], chunk["filename"], chunk["content"], vector,
                  attachment_ids[chunk["attachment_index"]] if chunk["attachment_index"] is not None else None)
                 for index, (chunk, vector) in enumerate(zip(chunks, vectors))],
            )
    return True


def ingest_emails(conn, user_id, raw_emails, source):
    """Parse, chunk, embed and store emails. Returns a stats dict.

    raw_emails yields (raw bytes, extra fields): extra fields override what the
    parser found, e.g. Gmail's own id, thread id and a link to open the email.
    """
    stats = {"user": user_id, "source": source, "new_emails": 0, "already_stored": 0,
             "body_chunks": 0, "attachment_chunks": 0, "ocr_attachments": 0, "described_images": 0,
             "transcribed_media": 0, "key_frames": 0,
             "skipped_attachments": [],
             "parse_seconds": 0.0, "embed_seconds": 0.0, "db_seconds": 0.0}
    known = existing_message_ids(conn, user_id)

    def flush(batch):
        """Embed every chunk of a batch of emails in one go, then store each email."""
        texts = [chunk["content"] for _, chunks, _ in batch for chunk in chunks]
        started = time.perf_counter()
        vectors = embed_passages(texts)
        stats["embed_seconds"] += time.perf_counter() - started

        started, position = time.perf_counter(), 0
        for email, chunks, extraction in batch:
            email_vectors = vectors[position : position + len(chunks)]
            position += len(chunks)
            if store_email(conn, user_id, email, source, chunks, email_vectors, extraction):
                stats["new_emails"] += 1
                for chunk in chunks:
                    stats[f"{chunk['kind']}_chunks"] += 1
            else:
                stats["already_stored"] += 1
        stats["db_seconds"] += time.perf_counter() - started

    batch = []
    for raw, extra in raw_emails:
        started = time.perf_counter()
        email = raw if isinstance(raw, ParsedEmail) else parse_email(raw)  # Drive files arrive ready-made
        for name, value in extra.items():
            setattr(email, name, value)
        if email.message_id in known:
            stats["already_stored"] += 1
            stats["parse_seconds"] += time.perf_counter() - started
            continue
        known.add(email.message_id)
        chunks, skipped, extraction = chunk_email(email)
        for name, how in zip((a.filename for a in email.attachments), extraction):
            if "no transcript (" in how:  # Whisper failed but frames were still used: say why
                stats["skipped_attachments"].append({"subject": email.subject, "filename": name,
                                                     "reason": how[how.index("no transcript"):].split(") +")[0] + ")"})
        stats["ocr_attachments"] += sum("ocr" in how for how in extraction)
        stats["described_images"] += sum("vision" in how for how in extraction)
        stats["transcribed_media"] += sum("transcript (" in how and "no transcript" not in how
                                          for how in extraction)
        stats["key_frames"] += sum(how.startswith("video key frame") for how in extraction)
        stats["parse_seconds"] += time.perf_counter() - started
        stats["skipped_attachments"] += [
            {"subject": email.subject, "filename": name, "reason": reason} for name, reason in skipped
        ]
        batch.append((email, chunks, extraction))
        if len(batch) >= BATCH_SIZE:
            flush(batch)
            batch = []
    if batch:
        flush(batch)
    return stats


def print_report(stats):
    chunks = stats["body_chunks"] + stats["attachment_chunks"]
    rate = chunks / stats["embed_seconds"] if stats["embed_seconds"] else 0
    print(f"\nUser {stats['user']}: {stats['new_emails']} new emails stored, "
          f"{stats['already_stored']} already stored")
    print(f"  Chunks: {chunks} ({stats['body_chunks']} from bodies, "
          f"{stats['attachment_chunks']} from attachments)"
          + (f" | {stats['ocr_attachments']} attachments read with OCR" if stats["ocr_attachments"] else "")
          + (f" | {stats['described_images']} image{'s' if stats['described_images'] != 1 else ''} described"
             if stats["described_images"] else "")
          + (f" | {stats['transcribed_media']} recordings transcribed" if stats["transcribed_media"] else "")
          + (f" | {stats['key_frames']} video key frames" if stats["key_frames"] else ""))
    for item in stats["skipped_attachments"]:
        print(f"  Skipped attachment '{item['filename']}' in '{item['subject']}': {item['reason']}")
    print(f"  Model load: {stats['model_load_seconds']:.1f} s | parse and chunk: "
          f"{stats['parse_seconds']:.2f} s | embed: {stats['embed_seconds']:.2f} s "
          f"({rate:.0f} chunks/s) | database: {stats['db_seconds']:.2f} s | "
          f"total: {stats['total_seconds']:.1f} s")


def save_metrics(stats):
    config.METRICS_DIR.mkdir(parents=True, exist_ok=True)
    record = {"time": datetime.now(timezone.utc).isoformat(), "embedding_model": config.EMBEDDING_MODEL,
              **{key: value for key, value in stats.items() if key != "skipped_attachments"},
              "skipped_attachments": len(stats["skipped_attachments"])}
    with open(config.METRICS_DIR / "ingest_runs.jsonl", "a") as file:
        file.write(json.dumps(record) + "\n")


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--user", required=True, help="user id, e.g. alice")
    parser.add_argument("mbox", type=Path, help="path to the .mbox file")
    parser.add_argument("--replace", action="store_true",
                        help="delete this user's mbox emails first, then import them fresh")
    args = parser.parse_args()

    if not args.mbox.exists():
        sys.exit(f"File not found: {args.mbox}")
    conn = db.connect()
    if not db.user_exists(conn, args.user):
        sys.exit(f"Unknown user '{args.user}'. Known users are listed in the users table.")

    if args.replace:
        with db.user_transaction(conn, args.user):  # chunks and attachments are deleted with their emails
            deleted = conn.execute("DELETE FROM emails WHERE source = 'mbox'").rowcount
        print(f"Deleted {deleted} previously imported emails for {args.user}.")

    total_started = time.perf_counter()
    started = time.perf_counter()
    get_model()
    embed_passages(["warm-up"])  # the first call initialises the GPU; keep it out of the timings
    model_load_seconds = time.perf_counter() - started

    stats = ingest_emails(conn, args.user, read_mbox(args.mbox), source="mbox")
    stats["model_load_seconds"] = model_load_seconds
    stats["total_seconds"] = time.perf_counter() - total_started
    print_report(stats)
    save_metrics(stats)
    conn.close()


if __name__ == "__main__":
    main()
