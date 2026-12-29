"""Import Google Drive files as searchable documents, and keep them in step with Drive.

Usage (from the project folder, with the virtual environment active):
    python -m emailrag.drive_sync --user alice.test   # one connected user
    python -m emailrag.drive_sync --all               # every connected account (cron runs this too)

Each file becomes one document for its owner, stored like an email (source
'drive'), so row-level security, search and citations work unchanged. Its
content goes through the same pipeline as email attachments. Google's own
formats are converted first:
    Google Docs     -> Word (.docx), keeping tables
    Google Sheets   -> Excel (.xlsx), every sheet
    Google Slides   -> PDF (slide text; OCR for slides that are only images)
    Google Drawings -> PNG (vision description and OCR)
Other files (PDF, Word, Excel, images, scans, audio, video, text) are
downloaded as they are. Every run compares Drive with what is stored: new files
are imported, changed files re-imported, and files deleted from Drive removed.
"""

import argparse
import sys
import time
from datetime import datetime

from google.auth.exceptions import RefreshError
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from . import config, db, google_auth
from .embeddings import embed_passages, get_model
from .gmail_sync import call
from .ingest import ingest_emails, print_report, save_metrics
from .parsing import Attachment, ParsedEmail

# Google format -> (export format, file extension, readable kind)
EXPORTS = {
    "application/vnd.google-apps.document":
        ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx", "Google Doc"),
    "application/vnd.google-apps.spreadsheet":
        ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx", "Google Sheet"),
    "application/vnd.google-apps.presentation": ("application/pdf", ".pdf", "Google Slides"),
    "application/vnd.google-apps.drawing": ("image/png", ".png", "Google Drawing"),
}
FIELDS = "nextPageToken, files(id, name, mimeType, modifiedTime, webViewLink, size, owners(displayName, emailAddress))"


class DriveAccessMissing(Exception):
    """The user's Google sign-in does not include the Drive permission yet."""


def list_files(service):
    files, page_token = [], None
    while len(files) < config.DRIVE_MAX_FILES:
        try:
            response = call(service.files().list(q=config.DRIVE_QUERY, fields=FIELDS, pageSize=100,
                                                 orderBy="modifiedTime desc", pageToken=page_token))
        except HttpError as error:
            if error.resp.status == 403:
                raise DriveAccessMissing from error
            raise
        files += [f for f in response.get("files", [])
                  if f["mimeType"] in EXPORTS or not f["mimeType"].startswith("application/vnd.google-apps")]
        page_token = response.get("nextPageToken")
        if not page_token:
            break
    return files[: config.DRIVE_MAX_FILES]


def modified_at(file):
    return datetime.fromisoformat(file["modifiedTime"].replace("Z", "+00:00"))


def to_document(service, file, timing):
    """Download (or convert) one Drive file and wrap it as a document for ingestion."""
    started = time.perf_counter()
    if file["mimeType"] in EXPORTS:
        export_type, extension, kind = EXPORTS[file["mimeType"]]
        data = call(service.files().export(fileId=file["id"], mimeType=export_type))
        filename, content_type = file["name"] + extension, export_type
    else:
        kind = "file"
        data = call(service.files().get_media(fileId=file["id"]))
        filename, content_type = file["name"], file["mimeType"]
    timing["download_seconds"] += time.perf_counter() - started

    owner = (file.get("owners") or [{}])[0]
    owner_text = f"{owner.get('displayName', 'unknown')} <{owner.get('emailAddress', '')}>".strip()
    when = modified_at(file)
    return ParsedEmail(
        message_id=f"<drive-{file['id']}>",
        thread_id=f"drive:{file['id']}",
        sender=owner_text,
        recipients="Google Drive",
        subject=f"{file['name']} (Google Drive {kind})",
        sent_at=when,
        body=f"Google Drive {kind} '{file['name']}', owned by {owner_text}, last modified "
             f"{when:%B} {when.day}, {when.year}.",
        attachments=[Attachment(filename, content_type, data)],
        link=file.get("webViewLink"),
    )


def sync_user(conn, user_id):
    total_started = time.perf_counter()
    service = build("drive", "v3", credentials=google_auth.credentials_for(conn, user_id), cache_discovery=False)
    files = list_files(service)

    with db.user_transaction(conn, user_id):
        stored = dict(conn.execute("SELECT message_id, sent_at FROM emails WHERE source = 'drive'").fetchall())
    in_drive = {f"<drive-{f['id']}>": f for f in files}
    changed = [mid for mid, f in in_drive.items() if mid in stored and stored[mid] != modified_at(f)]
    removed = [mid for mid in stored if mid not in in_drive]
    to_import = [f for mid, f in in_drive.items() if mid not in stored or mid in changed]
    if changed or removed:  # their old versions go (with chunks and files); changed ones return fresh
        with db.user_transaction(conn, user_id):
            conn.execute("DELETE FROM emails WHERE source = 'drive' AND message_id = ANY(%s)", (changed + removed,))

    model_load_seconds = 0.0
    if to_import:
        started = time.perf_counter()
        get_model()
        embed_passages(["warm-up"])
        model_load_seconds = time.perf_counter() - started

    timing = {"download_seconds": 0.0}
    documents = ((to_document(service, f, timing), {}) for f in to_import)
    stats = ingest_emails(conn, user_id, documents, source="drive")
    stats.update(timing, drive_files=len(files), changed=len(changed), removed=len(removed),
                 model_load_seconds=model_load_seconds, total_seconds=time.perf_counter() - total_started)
    status = (f"ok: {len(files)} files, {stats['new_emails']} imported"
              + (f" ({len(changed)} changed)" if changed else "") + (f", {len(removed)} removed" if removed else ""))
    conn.execute("UPDATE google_accounts SET drive_last_sync_at = now(), drive_last_sync_status = %s "
                 "WHERE user_id = %s", (status, user_id))
    return stats


def sync_and_report(conn, user_id):
    print(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] Syncing Google Drive for {user_id}")
    try:
        stats = sync_user(conn, user_id)
    except DriveAccessMissing:
        status = "needs reconnect: sign in with Google again to grant Drive access"
    except RefreshError:
        status = "needs reconnect: Google sign-in expired or was revoked; sign in with Google again"
    except Exception as error:  # one account's problem must not stop the others
        status = f"error: {type(error).__name__}: {error}"
    else:
        print(f"  Drive files: {stats['drive_files']} | changed: {stats['changed']} | removed: {stats['removed']} "
              f"| download: {stats['download_seconds']:.1f} s")
        print_report(stats)
        save_metrics(stats)
        return True
    conn.execute("UPDATE google_accounts SET drive_last_sync_at = now(), drive_last_sync_status = %s "
                 "WHERE user_id = %s", (status, user_id))
    print(f"  {status}")
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--user", help="sync one user")
    group.add_argument("--all", action="store_true", help="sync every connected Google account")
    args = parser.parse_args()

    if not google_auth.is_configured():
        sys.exit("Google is not set up yet: client_secret.json or TOKEN_ENCRYPTION_KEY is missing.")
    conn = db.connect()
    if args.all:
        users = [row[0] for row in conn.execute("SELECT user_id FROM google_accounts ORDER BY user_id")]
    else:
        if not conn.execute("SELECT 1 FROM google_accounts WHERE user_id = %s", (args.user,)).fetchone():
            sys.exit(f"{args.user} has not connected a Google account.")
        users = [args.user]
    results = [sync_and_report(conn, user_id) for user_id in users]
    conn.close()
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
