-- Original attachment files, kept so answers can show the real document,
-- image or scan rather than only its extracted text. Protected by row-level
-- security exactly like emails and chunks.
-- New installs run this automatically; an existing database runs it once by hand.
CREATE TABLE IF NOT EXISTS attachments (
    id            BIGSERIAL PRIMARY KEY,
    user_id       TEXT NOT NULL,
    email_id      BIGINT NOT NULL,
    filename      TEXT NOT NULL,
    content_type  TEXT NOT NULL,
    size_bytes    INT NOT NULL,
    data          BYTEA,              -- the file itself (not kept above 10 MB)
    extraction    TEXT NOT NULL,      -- how its text was obtained: text, ocr, tables, or why it was skipped
    UNIQUE (id, user_id),
    FOREIGN KEY (email_id, user_id) REFERENCES emails (id, user_id) ON DELETE CASCADE
);
ALTER TABLE attachments ENABLE ROW LEVEL SECURITY;
ALTER TABLE attachments FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS attachments_owner ON attachments;
CREATE POLICY attachments_owner ON attachments
    USING (user_id = current_setting('app.user_id', true))
    WITH CHECK (user_id = current_setting('app.user_id', true));
GRANT SELECT, INSERT, UPDATE, DELETE ON attachments TO app_user;
GRANT USAGE ON SEQUENCE attachments_id_seq TO app_user;

-- Each attachment chunk points at its original file
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS attachment_id BIGINT;
DO $$ BEGIN
    ALTER TABLE chunks ADD CONSTRAINT chunks_attachment_fk
        FOREIGN KEY (attachment_id, user_id) REFERENCES attachments (id, user_id) ON DELETE CASCADE;
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;
