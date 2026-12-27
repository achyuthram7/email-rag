"""Database connections.

Every query that touches emails or chunks must run inside user_transaction().
It tells Postgres which user is asking, and row-level security then hides
every other user's rows, even if a query forgets to filter by user.
"""

from contextlib import contextmanager

import psycopg
from pgvector.psycopg import register_vector

from . import config


def connect():
    """Open a connection as the limited app_user account."""
    conn = psycopg.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        dbname=config.DB_NAME,
        user=config.APP_DB_USER,
        password=config.APP_DB_PASSWORD,
        autocommit=True,  # each user_transaction() block is its own transaction
    )
    register_vector(conn)  # lets us pass numpy arrays as vector values
    return conn


def connect_admin():
    """Open a connection as the database admin. Only for admin tools: it
    bypasses row-level security, so the app itself never uses it."""
    if not config.ADMIN_DB_PASSWORD:
        raise RuntimeError("POSTGRES_PASSWORD is missing from .env; admin tools need it.")
    return psycopg.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        dbname=config.DB_NAME,
        user=config.ADMIN_DB_USER,
        password=config.ADMIN_DB_PASSWORD,
        autocommit=True,
    )


@contextmanager
def user_transaction(conn, user_id):
    """Run a block of queries as one user.

    set_config(..., true) is the same as SET LOCAL: the setting lasts only
    until this transaction ends, so it can never leak into the next one.
    """
    with conn.transaction():
        conn.execute("SELECT set_config('app.user_id', %s, true)", (user_id,))
        yield conn


def user_exists(conn, user_id):
    """True if the user is registered in the users table."""
    row = conn.execute("SELECT 1 FROM users WHERE user_id = %s", (user_id,)).fetchone()
    return row is not None


def password_hash(conn, user_id):
    """The stored password hash for a user (None if the user or password is missing)."""
    row = conn.execute("SELECT password_hash FROM users WHERE user_id = %s", (user_id,)).fetchone()
    return row[0] if row else None
