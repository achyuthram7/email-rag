#!/bin/bash
# Sync every connected Gmail account and Google Drive. Cron runs this every 10 minutes.
# flock skips this run if the previous one is still going, so syncs never overlap.
cd "$(dirname "$0")/.." || exit 1
mkdir -p logs
exec flock -n /tmp/emailrag-sync.lock bash -c \
    '.venv/bin/python -m emailrag.gmail_sync --all; .venv/bin/python -m emailrag.drive_sync --all' >> logs/sync.log 2>&1
