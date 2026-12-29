-- Connected Google accounts, for Gmail sync. Refresh tokens are stored
-- encrypted (Fernet, key in .env), never in plain text.
-- New installs run this automatically; an existing database runs it once by hand.
CREATE TABLE IF NOT EXISTS google_accounts (
    user_id                 TEXT PRIMARY KEY REFERENCES users (user_id) ON DELETE CASCADE,
    google_sub              TEXT UNIQUE NOT NULL,   -- Google's permanent id for the account
    email                   TEXT NOT NULL,
    refresh_token_encrypted TEXT NOT NULL,
    history_id              TEXT,                   -- Gmail sync checkpoint
    last_sync_at            TIMESTAMPTZ,
    last_sync_status        TEXT,
    connected_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);
GRANT SELECT, INSERT, UPDATE, DELETE ON google_accounts TO app_user;
GRANT INSERT, UPDATE ON users TO app_user;  -- signing in with Google creates the user
