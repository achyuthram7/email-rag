"""Import emails from connected Gmail accounts, and keep them in sync.

Usage (from the project folder, with the virtual environment active):
    python -m emailrag.gmail_sync --user alice.test   # one connected user
    python -m emailrag.gmail_sync --all               # every connected account (what cron runs)
    python -m emailrag.gmail_sync --user alice.test --rebuild   # delete and re-import that Gmail

First run: lists the mailbox (up to GMAIL_MAX_MESSAGES messages matching
GMAIL_QUERY) and imports them, attachments included.
Later runs: asks Gmail's history API only for messages added since the last
checkpoint, so a sync with nothing new takes a second or two.
"""

import argparse
import base64
import sys
import time
from datetime import datetime
from urllib.parse import quote

from google.auth.exceptions import RefreshError
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from . import config, db, google_auth
from .embeddings import embed_passages, get_model
from .ingest import ingest_emails, print_report, save_metrics

SKIP_LABELS = {"SPAM", "TRASH", "DRAFT"}


class HistoryExpired(Exception):
    """Gmail no longer has history back to our checkpoint (usually after about a week)."""


def call(request, attempts=5):
    """Run a Gmail API request, waiting and retrying when Google asks us to slow down."""
    for attempt in range(attempts):
        try:
            return request.execute()
        except HttpError as error:
            if error.resp.status in (429, 500, 503) and attempt < attempts - 1:
                time.sleep(2 ** attempt)  # wait 1, 2, 4, 8 seconds
                continue
            raise


def list_all_ids(service):
    """Message ids for a full sync, newest first, capped at GMAIL_MAX_MESSAGES."""
    ids = []
    request = service.users().messages().list(userId="me", q=config.GMAIL_QUERY, maxResults=500)
    while request is not None and len(ids) < config.GMAIL_MAX_MESSAGES:
        response = call(request)
        ids += [message["id"] for message in response.get("messages", [])]
        request = service.users().messages().list_next(request, response)
    return ids[: config.GMAIL_MAX_MESSAGES]


def ids_since(service, history_id):
    """Ids of messages added since the checkpoint (spam, trash and drafts skipped)."""
    ids = []
    request = service.users().history().list(userId="me", startHistoryId=history_id,
                                             historyTypes=["messageAdded"])
    try:
        while request is not None:
            response = call(request)
            for record in response.get("history", []):
                for added in record.get("messagesAdded", []):
                    message = added["message"]
                    if not SKIP_LABELS & set(message.get("labelIds", [])):
                        ids.append(message["id"])
            request = service.users().history().list_next(request, response)
    except HttpError as error:
        if error.resp.status == 404:
            raise HistoryExpired from error
        raise
    return list(dict.fromkeys(ids))  # remove duplicates, keep order


def fetch_emails(service, ids, account_email, timing):
    """Yield (raw bytes, extra fields) for each message, as ingest_emails expects."""
    for gmail_id in ids:
        started = time.perf_counter()
        message = call(service.users().messages().get(userId="me", id=gmail_id, format="raw"))
        timing["fetch_seconds"] += time.perf_counter() - started
        yield base64.urlsafe_b64decode(message["raw"]), {
            "gmail_id": gmail_id,
            "thread_id": message.get("threadId"),
            # Opens the email in Gmail, in the right account if several are signed in
            "link": f"https://mail.google.com/mail/?authuser={quote(account_email)}#all/{gmail_id}",
        }


def sync_user(conn, user_id):
    """Sync one user's Gmail. Returns the ingestion stats."""
    total_started = time.perf_counter()
    email_address, history_id = conn.execute(
        "SELECT email, history_id FROM google_accounts WHERE user_id = %s", (user_id,)).fetchone()
    service = build("gmail", "v1", credentials=google_auth.credentials_for(conn, user_id),
                    cache_discovery=False)

    # Take the new checkpoint before listing, so mail arriving during a long
    # sync is picked up next time (anything seen twice is skipped as a duplicate)
    checkpoint = call(service.users().getProfile(userId="me"))["historyId"]
    mode, ids = "incremental", None
    if history_id:
        try:
            ids = ids_since(service, history_id)
        except HistoryExpired:
            ids = None
    if ids is None:
        mode, ids = "full", list_all_ids(service)

    with db.user_transaction(conn, user_id):
        known = {row[0] for row in conn.execute("SELECT gmail_id FROM emails WHERE gmail_id IS NOT NULL")}
    new_ids = [gmail_id for gmail_id in ids if gmail_id not in known]

    model_load_seconds = 0.0
    if new_ids:  # only load the embedding model when there is something to embed
        started = time.perf_counter()
        get_model()
        embed_passages(["warm-up"])
        model_load_seconds = time.perf_counter() - started

    timing = {"fetch_seconds": 0.0}
    stats = ingest_emails(conn, user_id, fetch_emails(service, new_ids, email_address, timing),
                          source="gmail")
    stats.update(timing, mode=mode, gmail_listed=len(ids), model_load_seconds=model_load_seconds,
                 total_seconds=time.perf_counter() - total_started)
    conn.execute(
        "UPDATE google_accounts SET history_id = %s, last_sync_at = now(), last_sync_status = %s "
        "WHERE user_id = %s",
        (checkpoint, f"ok ({mode}): {stats['new_emails']} new emails", user_id))
    return stats


def sync_and_report(conn, user_id):
    """Sync one user, print a report, and record the outcome. Returns True on success."""
    print(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] Syncing Gmail for {user_id}")
    try:
        stats = sync_user(conn, user_id)
    except RefreshError:
        status = "needs reconnect: Google sign-in expired or was revoked; sign in with Google again"
    except Exception as error:  # one account's problem must not stop the others
        status = f"error: {type(error).__name__}: {error}"
    else:
        print(f"  Mode: {stats['mode']} | Gmail listed {stats['gmail_listed']} messages | "
              f"fetch: {stats['fetch_seconds']:.1f} s")
        print_report(stats)
        save_metrics(stats)
        return True
    conn.execute("UPDATE google_accounts SET last_sync_at = now(), last_sync_status = %s "
                 "WHERE user_id = %s", (status, user_id))
    print(f"  {status}")
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--user", help="sync one user")
    group.add_argument("--all", action="store_true", help="sync every connected Google account")
    parser.add_argument("--rebuild", action="store_true",
                        help="delete the stored Gmail emails first, then import everything again")
    args = parser.parse_args()

    if not google_auth.is_configured():
        sys.exit("Gmail is not set up yet: client_secret.json or TOKEN_ENCRYPTION_KEY is missing.")
    conn = db.connect()
    if args.all:
        users = [row[0] for row in conn.execute("SELECT user_id FROM google_accounts ORDER BY user_id")]
        if not users:
            print("No connected Google accounts yet.")
    else:
        if not conn.execute("SELECT 1 FROM google_accounts WHERE user_id = %s", (args.user,)).fetchone():
            sys.exit(f"{args.user} has not connected a Google account.")
        users = [args.user]
    if args.rebuild:
        for user_id in users:
            with db.user_transaction(conn, user_id):
                deleted = conn.execute("DELETE FROM emails WHERE source = 'gmail'").rowcount
            conn.execute("UPDATE google_accounts SET history_id = NULL WHERE user_id = %s", (user_id,))
            print(f"Deleted {deleted} stored Gmail emails for {user_id}; re-importing.")
    results = [sync_and_report(conn, user_id) for user_id in users]
    conn.close()
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
