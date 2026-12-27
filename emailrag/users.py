"""Manage user accounts. An admin tool: it uses the database admin account.

Usage (from the project folder, with the virtual environment active):
    python -m emailrag.users list
    python -m emailrag.users set-password alice
    python -m emailrag.users add dave "Dave Smith"
"""

import argparse
import getpass
import sys

from . import db
from .auth import hash_password


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show all users")
    set_password = commands.add_parser("set-password", help="set a user's web login password")
    set_password.add_argument("user_id")
    add = commands.add_parser("add", help="add a new user")
    add.add_argument("user_id")
    add.add_argument("display_name")
    args = parser.parse_args()

    conn = db.connect_admin()
    if args.command == "list":
        rows = conn.execute(
            "SELECT user_id, display_name, password_hash IS NOT NULL,"
            " (SELECT count(*) FROM emails e WHERE e.user_id = u.user_id)"
            " FROM users u ORDER BY user_id"
        ).fetchall()
        print(f"{'user':<10} {'name':<20} {'password set':<14} emails")
        for user_id, name, has_password, emails in rows:
            print(f"{user_id:<10} {name:<20} {'yes' if has_password else 'no':<14} {emails}")

    elif args.command == "add":
        conn.execute("INSERT INTO users (user_id, display_name) VALUES (%s, %s)",
                     (args.user_id, args.display_name))
        print(f"Added user {args.user_id}. Set a password with: "
              f"python -m emailrag.users set-password {args.user_id}")

    elif args.command == "set-password":
        if not db.user_exists(conn, args.user_id):
            sys.exit(f"Unknown user '{args.user_id}'.")
        password = getpass.getpass(f"New password for {args.user_id}: ")  # typing stays hidden
        if len(password) < 8:
            sys.exit("Please use at least 8 characters.")
        if getpass.getpass("Type it again: ") != password:
            sys.exit("The two passwords did not match. Nothing changed.")
        conn.execute("UPDATE users SET password_hash = %s WHERE user_id = %s",
                     (hash_password(password), args.user_id))
        print(f"Password set for {args.user_id}.")
    conn.close()


if __name__ == "__main__":
    main()
