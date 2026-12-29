-- Google Drive sync status, kept next to the Gmail status for each connected account.
-- Drive files themselves are stored like emails (source = 'drive'), so row-level
-- security, search and citations work for them unchanged.
-- New installs run this automatically; an existing database runs it once by hand.
ALTER TABLE google_accounts ADD COLUMN IF NOT EXISTS drive_last_sync_at TIMESTAMPTZ;
ALTER TABLE google_accounts ADD COLUMN IF NOT EXISTS drive_last_sync_status TEXT;
