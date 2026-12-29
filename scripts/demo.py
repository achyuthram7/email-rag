"""A guided demo of the whole system, loading the models only once.

Usage (from the project folder, with the virtual environment active):
    python scripts/demo.py               # pauses between steps: press Enter to continue
    python scripts/demo.py --no-pause    # runs straight through

Steps:
  1. The users and how many emails each has
  2. The four example queries from the assignment, asked as Alice
  3. Switching users: the same question asked as Bob gets Bob's answer
  4. Isolation: Bob asks about Alice's secret project, and tries to open her email by id
"""

import argparse
import sys
import time
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from emailrag import db  # noqa: E402
from emailrag.answering import answer_question  # noqa: E402
from emailrag.ask import print_result  # noqa: E402
from emailrag.embeddings import embed_query, get_model, get_reranker, rerank  # noqa: E402

EXAMPLE_QUERIES = [
    "What did Sarah say about the Q4 budget?",
    "Show me emails discussing the API integration project",
    "When did I last hear from the marketing team?",
    "Summarize all conversations about the product launch",
]


def heading(text, pause):
    if pause:
        input("\n[Press Enter to continue]")
    print("\n" + "=" * 78 + f"\n{text}\n" + "=" * 78)


def ask(conn, user_id, question):
    print(f"\n>>> [{user_id}] {question}")
    print_result(answer_question(conn, user_id, question), debug=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--no-pause", action="store_true", help="run without waiting for Enter")
    args = parser.parse_args()
    pause = not args.no_pause
    conn, admin = db.connect(), db.connect_admin()

    print("Loading models...", end=" ", flush=True)
    started = time.perf_counter()
    get_model(), get_reranker()
    embed_query("warm-up"), rerank("warm-up", ["warm-up"])
    print(f"ready in {time.perf_counter() - started:.1f} s")

    heading("1. Users and their emails (admin view, for orientation only)", False)
    rows = admin.execute(
        "SELECT u.user_id, u.display_name, count(e.id),"
        " EXISTS (SELECT 1 FROM google_accounts g WHERE g.user_id = u.user_id)"
        " FROM users u LEFT JOIN emails e ON e.user_id = u.user_id GROUP BY u.user_id ORDER BY u.user_id"
    ).fetchall()
    for user_id, name, emails, has_gmail in rows:
        print(f"  {user_id:<14} {name:<20} {emails:>4} emails  {'(Gmail connected)' if has_gmail else ''}")

    heading("2. The four example queries, asked as Alice", pause)
    for question in EXAMPLE_QUERIES:
        ask(conn, "alice", question)

    heading("3. Switching users: the same question, asked as Bob", pause)
    ask(conn, "bob", EXAMPLE_QUERIES[0])
    print("\nBob gets his own Sarah (Sarah Okafor) and his own budget; Alice's never appears.")

    heading("4. Isolation: Bob tries to reach Alice's emails", pause)
    ask(conn, "bob", "What is Project Falcon?")
    print("\nProject Falcon exists only in Alice's mailbox, so Bob's search finds nothing.")
    alice_email = admin.execute("SELECT min(id) FROM emails WHERE user_id = 'alice'").fetchone()[0]
    with db.user_transaction(conn, "bob"):
        row = conn.execute("SELECT subject FROM emails WHERE id = %s", (alice_email,)).fetchone()
    print(f"\nBob opens Alice's email number {alice_email} directly: "
          f"{'NOT FOUND (row-level security hid it)' if row is None else 'LEAK: ' + row[0]}")
    print("\nFor the full automated check across all users, run: python scripts/test_isolation.py")
    conn.close()


if __name__ == "__main__":
    main()
