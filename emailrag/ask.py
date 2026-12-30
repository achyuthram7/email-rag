"""Ask questions about one user's emails.

Usage (from the project folder, with the virtual environment active):
    python -m emailrag.ask --user alice "What did Sarah say about the Q4 budget?"
    python -m emailrag.ask --user alice          # interactive: ask many questions

Options:
    --debug      also show the search plan and every retrieved source with its score
    --no-plan    skip the LLM planning step and use simple rules instead

Each question's timings are appended to data/metrics/queries.jsonl.
"""

import argparse
import shutil
import textwrap
import json
import sys
import time
from datetime import datetime, timezone

from . import config, db
from .answering import answer_question
from .embeddings import embed_query, get_model, get_reranker, rerank
from .formatting import media_offset, sender_name, short_date
from .media import media_kind


def wrap_for_terminal(text):
    """Wrap long lines a few characters short of the terminal's width. Some terminals
    (VS Code's included) hide the last column under the scrollbar."""
    width = max(40, shutil.get_terminal_size((100, 24)).columns - 4)
    lines = []
    for line in text.splitlines():
        head = line.split(" ", 1)[0]
        indent = "  " if head == "-" else (" " * (len(head) + 1) if head[:-1].isdigit() and head.endswith(".") else "")
        lines.append(textwrap.fill(line, width, subsequent_indent=indent) if len(line) > width else line)
    return "\n".join(lines)


def print_result(result, debug):
    if debug:
        plan = result.plan
        print(f"\nPlan ({plan.planned_by}): intent={plan.intent} sender={plan.sender or '-'} "
              f"search_text={plan.search_text!r} after={plan.after or '-'} before={plan.before or '-'}")
        candidates = result.timings.get("candidates")
        best = result.timings.get("best_rerank_score")
        passed = (f" ({len(result.sources)} kept from {candidates} candidates, best score {best:.3f})"
                  if candidates else "")
        print(f"Retrieved sources{passed}:")
        for number, hit in enumerate(result.sources, start=1):
            first_line = hit.content.split("\n\n", 1)[-1].replace("\n", " ")[:90]
            print(f"  [{number}] score={hit.score:.3f}  {hit.subject}  | {first_line}")

    print(f"\n{wrap_for_terminal(result.answer)}\n")
    for note in result.notes:
        print(f"Note: {note}")

    numbers = result.cited or range(1, len(result.sources) + 1)
    if result.sources:
        print("Sources:")
        for number in numbers:
            hit = result.sources[number - 1]
            attachment = f" (attachment: {hit.filename})" if hit.kind == "attachment" else ""
            print(f"  [{number}] {hit.subject}{attachment} | {sender_name(hit.sender)} | "
                  f"{short_date(hit.sent_at)}")
            print(f"       {hit.link}")
            if hit.attachment_id:
                offset = media_offset(hit.content, result.question) if media_kind(hit.filename) else None
                moment = f"#t={offset}" if offset is not None else ""  # browsers start playback here
                print(f"       original file: {config.APP_BASE_URL}/attachments/{hit.attachment_id}{moment}")

    t, g = result.timings, result.generation
    search = (f"search {t['retrieval_seconds']:.2f} s (semantic {t.get('semantic_seconds', 0):.2f}, "
              f"keyword {t.get('bm25_seconds', 0):.2f}, rerank {t.get('rerank_seconds', 0):.2f})")
    answer = (f"answer {g['seconds']:.1f} s ({g['output_tokens']} tokens, "
              f"{g['tokens_per_second']:.0f} tokens/s)" if g else "answer skipped")
    print(f"\nTiming: plan {t['plan_seconds']:.1f} s | {search} | {answer} | "
          f"total {t['total_seconds']:.1f} s")


def save_metrics(user_id, result):
    config.METRICS_DIR.mkdir(parents=True, exist_ok=True)
    record = {"time": datetime.now(timezone.utc).isoformat(), "user": user_id,
              "question": result.question, "intent": result.plan.intent,
              "planned_by": result.plan.planned_by, "sources": len(result.sources),
              "cited": result.cited, "llm_model": config.LLM_MODEL,
              "embedding_model": config.EMBEDDING_MODEL, "rerank_model": config.RERANK_MODEL,
              **result.timings, **{f"llm_{key}": value for key, value in result.generation.items()}}
    with open(config.METRICS_DIR / "queries.jsonl", "a") as file:
        file.write(json.dumps(record) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--user", required=True, help="user id, e.g. alice")
    parser.add_argument("question", nargs="?", help="leave out to ask questions interactively")
    parser.add_argument("--debug", action="store_true", help="show the plan and all retrieved sources")
    parser.add_argument("--no-plan", action="store_true", help="use rules instead of the LLM planner")
    args = parser.parse_args()

    conn = db.connect()
    if not db.user_exists(conn, args.user):
        sys.exit(f"Unknown user '{args.user}'.")

    print("Loading models...", end=" ", flush=True)
    started = time.perf_counter()
    get_model(), get_reranker()
    embed_query("warm-up"), rerank("warm-up", ["warm-up"])  # first calls initialise the GPU
    print(f"ready in {time.perf_counter() - started:.1f} s")

    def ask(question):
        result = answer_question(conn, args.user, question, use_planner=not args.no_plan)
        print_result(result, args.debug)
        save_metrics(args.user, result)

    if args.question:
        ask(args.question)
    else:
        print(f"Asking as {args.user}. Type a question, or press Enter on an empty line to quit.")
        while True:
            try:
                question = input("\nQuestion: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not question:
                break
            ask(question)
    conn.close()


if __name__ == "__main__":
    main()
