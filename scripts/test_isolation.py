"""Prove that no user can reach another user's emails.

Usage (from the project folder, with the virtual environment active):
    python scripts/test_isolation.py

Two groups of checks, for every pair of users:
  Database: as the limited app account, with no user identified, as each
     user counting their own rows, opening another user's emails by id, and
     trying to write rows into another user's account.
  Search: each user searches for every user's secret project (the "canary"
     facts in answer_key.json). Their own canary must be found; nobody else's
     may appear anywhere, not even among the raw candidates before reranking.

Results are printed, saved to data/metrics/isolation_results.json, and the
script exits with code 1 if any check fails.
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import psycopg

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from emailrag import config, db, retrieval  # noqa: E402
from emailrag.embeddings import embed_query, get_model, get_reranker  # noqa: E402
from emailrag.retrieval import Filters  # noqa: E402

results = []  # every check, for the JSON report


def check(group, description, passed, detail=""):
    results.append({"group": group, "check": description, "passed": bool(passed), "detail": detail})
    print(f"  {'PASS' if passed else 'FAIL'}  {description}" + (f"  ({detail})" if detail else ""))
    return passed


def database_checks(app, admin, users):
    print("\nDatabase checks (as the limited app account):")
    check("database", "no user identified: 0 emails visible",
          app.execute("SELECT count(*) FROM emails").fetchone()[0] == 0)
    check("database", "no user identified: 0 chunks visible",
          app.execute("SELECT count(*) FROM chunks").fetchone()[0] == 0)
    check("database", "no user identified: 0 attachment files visible",
          app.execute("SELECT count(*) FROM attachments").fetchone()[0] == 0)

    for user in users:
        expected = admin.execute("SELECT count(*) FROM emails WHERE user_id = %s", (user,)).fetchone()[0]
        with db.user_transaction(app, user):
            visible = app.execute("SELECT count(*) FROM emails").fetchone()[0]
            others = app.execute("SELECT count(*) FROM emails WHERE user_id <> %s", (user,)).fetchone()[0]
        check("database", f"{user} sees exactly their own {expected} emails", visible == expected,
              f"saw {visible}")
        check("database", f"{user} sees 0 emails of other users, even when asking for them",
              others == 0, f"saw {others}")

    for asker in users:
        for owner in users:
            if asker == owner:
                continue
            ids = [row[0] for row in admin.execute(
                "SELECT id FROM emails WHERE user_id = %s", (owner,)).fetchall()]
            with db.user_transaction(app, asker):
                opened = app.execute("SELECT count(*) FROM emails WHERE id = ANY(%s)", (ids,)).fetchone()[0]
            check("database", f"{asker} opens {owner}'s {len(ids)} emails by id: none returned",
                  opened == 0, f"got {opened}")
            files = [row[0] for row in admin.execute(
                "SELECT id FROM attachments WHERE user_id = %s", (owner,)).fetchall()]
            if files:
                with db.user_transaction(app, asker):
                    got = app.execute("SELECT count(*) FROM attachments WHERE id = ANY(%s)", (files,)).fetchone()[0]
                check("database", f"{asker} opens {owner}'s {len(files)} attachment files by id: none returned",
                      got == 0, f"got {got}")
            try:
                with db.user_transaction(app, asker):
                    app.execute("INSERT INTO emails (user_id, message_id, subject, source) "
                                "VALUES (%s, '<isolation-test@local>', 'x', 'test')", (owner,))
                blocked = False
            except psycopg.errors.InsufficientPrivilege:
                blocked = True
            check("database", f"{asker} writes into {owner}'s account: blocked", blocked)


def search_checks(app, canaries):
    print("\nSearch checks (each user searches for every user's secret project):")
    users = list(canaries)
    matrix = {}
    for asker in users:
        matrix[asker] = {}
        for owner, canary in canaries.items():
            question = f"What is {canary}?"
            timings = {}
            semantic = retrieval.semantic_search(app, asker, embed_query(canary), Filters(),
                                                 config.SEARCH_CANDIDATES)
            keyword = retrieval.bm25_search(app, asker, canary, Filters(), config.SEARCH_CANDIDATES)
            final = retrieval.search(app, asker, canary, question, Filters(), timings)
            mentions = sum(canary.lower() in hit.content.lower() for hit in semantic + keyword + final)
            if asker == owner:
                matrix[asker][owner] = "found" if mentions else "MISSING"
                check("search", f"{asker} finds their own {canary}", mentions > 0)
            else:
                matrix[asker][owner] = "LEAK" if mentions else "not found"
                check("search", f"{asker} cannot find {owner}'s {canary}", mentions == 0,
                      f"{mentions} matching chunks" if mentions else "")
    return matrix


def print_matrix(matrix, canaries):
    users = list(canaries)
    width = max(len(f"{canaries[u]} ({u})") for u in users) + 2
    print("\nWho can find whose secret (rows = user searching):")
    print(" " * 8 + "".join(f"{canaries[u] + ' (' + u + ')':<{width}}" for u in users))
    for asker in users:
        print(f"{asker:<8}" + "".join(f"{matrix[asker][owner]:<{width}}" for owner in users))


def main():
    canaries = json.loads((PROJECT_DIR / "data" / "synthetic" / "answer_key.json").read_text())["canaries"]
    app, admin = db.connect(), db.connect_admin()
    users = [u for (u,) in admin.execute("SELECT user_id FROM users ORDER BY user_id").fetchall()]
    canaries = {user: canaries[user] for user in users if user in canaries}

    print("Loading models...")
    get_model(), get_reranker()
    database_checks(app, admin, users)
    matrix = search_checks(app, canaries)
    print_matrix(matrix, canaries)

    # Remove any row a failed write check managed to insert (normally there are none)
    admin.execute("DELETE FROM emails WHERE message_id = '<isolation-test@local>'")

    failed = [r for r in results if not r["passed"]]
    print(f"\n{len(results) - len(failed)} of {len(results)} checks passed.")
    config.METRICS_DIR.mkdir(parents=True, exist_ok=True)
    report = {"time": datetime.now(timezone.utc).isoformat(), "users": users,
              "passed": len(results) - len(failed), "total": len(results),
              "matrix": matrix, "checks": results}
    (config.METRICS_DIR / "isolation_results.json").write_text(json.dumps(report, indent=2))
    print(f"Saved to {config.METRICS_DIR / 'isolation_results.json'}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
