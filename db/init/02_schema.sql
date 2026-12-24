-- Enable pgvector (adds the "vector" column type)
CREATE EXTENSION IF NOT EXISTS vector;

-- One row per person using the system
CREATE TABLE users (
    user_id      TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One row per email
CREATE TABLE emails (
    id          BIGSERIAL PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    message_id  TEXT NOT NULL,        -- the email's Message-ID header
    gmail_id    TEXT,                 -- only for emails synced from Gmail
    thread_id   TEXT,
    sender      TEXT,
    recipients  TEXT,
    subject     TEXT,
    sent_at     TIMESTAMPTZ,
    body        TEXT,
    link        TEXT,                 -- where the user can open the original
    source      TEXT NOT NULL,        -- 'mbox' or 'gmail'
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, message_id),     -- the same email is never stored twice
    UNIQUE (id, user_id)              -- lets chunks prove they share an owner
);

-- One row per searchable piece of text (an email body or an attachment)
CREATE TABLE chunks (
    id          BIGSERIAL PRIMARY KEY,
    user_id     TEXT NOT NULL,
    email_id    BIGINT NOT NULL,
    chunk_index INT NOT NULL,
    kind        TEXT NOT NULL,        -- 'body' or 'attachment'
    filename    TEXT,                 -- attachment name, if any
    content     TEXT NOT NULL,
    embedding   vector(768) NOT NULL, -- 768 numbers from bge-base
    UNIQUE (email_id, chunk_index),
    -- A chunk must belong to the same user as its email
    FOREIGN KEY (email_id, user_id) REFERENCES emails (id, user_id) ON DELETE CASCADE
);

CREATE INDEX emails_user_date_idx ON emails (user_id, sent_at DESC);
CREATE INDEX chunks_user_idx ON chunks (user_id);
CREATE INDEX chunks_embedding_idx ON chunks USING hnsw (embedding vector_cosine_ops);

-- Row-level security: every query only sees rows owned by app.user_id
ALTER TABLE emails ENABLE ROW LEVEL SECURITY;
ALTER TABLE emails FORCE ROW LEVEL SECURITY;
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks FORCE ROW LEVEL SECURITY;

CREATE POLICY emails_owner ON emails
    USING (user_id = current_setting('app.user_id', true))
    WITH CHECK (user_id = current_setting('app.user_id', true));

CREATE POLICY chunks_owner ON chunks
    USING (user_id = current_setting('app.user_id', true))
    WITH CHECK (user_id = current_setting('app.user_id', true));

-- What the app account may do
GRANT SELECT ON users TO app_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON emails, chunks TO app_user;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO app_user;

-- The three test users
INSERT INTO users (user_id, display_name) VALUES
    ('alice', 'Alice'),
    ('bob',   'Bob'),
    ('carol', 'Carol');