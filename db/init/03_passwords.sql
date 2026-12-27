-- Adds web login passwords (stored only as scrypt hashes).
-- New installs run this automatically; an existing database runs it once by hand.
ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash TEXT;
