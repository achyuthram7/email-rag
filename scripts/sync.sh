#!/bin/bash
# Sync every connected Gmail account. Cron runs this every 10 minutes.
# flock skips this run if the previous one is still going, so syncs never overlap.
cd "$(dirname "$0")/.." || exit 1
mkdir -p logs
exec flock -n /tmp/emailrag-sync.lock .venv/bin/python -m emailrag.gmail_sync --all >> logs/sync.log 2>&1
