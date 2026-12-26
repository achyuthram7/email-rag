"""Show one stored email, so an answer's sources can be checked.

Usage:
    python -m emailrag.show --user alice 3

The number is the one at the end of a source link (http://localhost:8000/emails/3).
Row-level security applies: a user can only open their own emails, and any
other id reports "not found", exactly as if it did not exist.
"""

import argparse
import sys

from . import db


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--user", required=True, help="user id, e.g. alice")
    parser.add_argument("email_id", type=int, help="the number at the end of a source link")
    args = parser.parse_args()

    conn = db.connect()
    with db.user_transaction(conn, args.user):
        email = conn.execute(
            "SELECT sender, recipients, subject, sent_at, body FROM emails WHERE id = %s",
            (args.email_id,),
        ).fetchone()
        attachments = conn.execute(
            "SELECT DISTINCT filename FROM chunks WHERE email_id = %s AND kind = 'attachment'",
            (args.email_id,),
        ).fetchall()
    conn.close()

    if email is None:
        sys.exit(f"Email {args.email_id} not found for user {args.user}.")
    sender, recipients, subject, sent_at, body = email
    when = f"{sent_at.astimezone():%A, %B %d, %Y %H:%M %Z}" if sent_at else "unknown date"
    print(f"From:    {sender}\nTo:      {recipients}\nDate:    {when}\n"
          f"Subject: {subject}")
    if attachments:
        print(f"Attached: {', '.join(row[0] for row in attachments)}")
    print(f"\n{body}")


if __name__ == "__main__":
    main()
