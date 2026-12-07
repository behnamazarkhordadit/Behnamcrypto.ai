#!/usr/bin/env bash
# Usage: API_BASE_URL=https://api.example.com API_KEY=secret ./backup_journal.sh [output_dir]
# Triggers a server-side backup and saves a full JSON export locally. Add to cron for offsite copies.
set -euo pipefail
out="${1:-.}"; mkdir -p "$out"
curl -fsS -X POST -H "X-API-Key: ${API_KEY:-}" "$API_BASE_URL/v1/journal/backup" >/dev/null
curl -fsS -H "X-API-Key: ${API_KEY:-}" "$API_BASE_URL/v1/journal/export" -o "$out/journal_$(date +%Y%m%d_%H%M%S).json"
echo "Backup saved in $out"
