#!/usr/bin/env bash
# backup_db.sh -- daily/weekly backup of the payroll SQLite database.
#
# Usage:
#   ./backup_db.sh /path/to/payroll_system/db.sqlite3 /path/to/backup/folder [days_to_keep]
#
# Example cron entry (daily at 11:30pm) -- edit the paths for your setup,
# then add with `crontab -e`:
#   30 23 * * * /path/to/payroll_system/scripts/backup_db.sh /path/to/payroll_system/db.sqlite3 /path/to/backups >> /path/to/backups/backup.log 2>&1

set -euo pipefail

DB_PATH="${1:?Usage: backup_db.sh <path-to-db.sqlite3> <backup-folder> [days_to_keep]}"
BACKUP_DIR="${2:?Usage: backup_db.sh <path-to-db.sqlite3> <backup-folder> [days_to_keep]}"
KEEP_DAYS="${3:-30}"

if [ ! -f "$DB_PATH" ]; then
    echo "ERROR: database not found at $DB_PATH" >&2
    exit 1
fi

mkdir -p "$BACKUP_DIR"

TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
DEST="$BACKUP_DIR/db-$TIMESTAMP.sqlite3"

# Prefer sqlite3's own .backup command over a plain `cp`: it's safe even
# if the app happens to be writing to the database at the same moment.
# A plain file copy of a live SQLite file can occasionally grab a
# half-written page and produce a corrupt backup.
if command -v sqlite3 >/dev/null 2>&1; then
    sqlite3 "$DB_PATH" ".backup '$DEST'"
else
    echo "WARNING: sqlite3 CLI not found, falling back to a plain file copy." >&2
    cp "$DB_PATH" "$DEST"
fi

echo "Backed up $DB_PATH -> $DEST"

# Prune backups older than KEEP_DAYS so this doesn't grow forever.
find "$BACKUP_DIR" -name 'db-*.sqlite3' -mtime "+$KEEP_DAYS" -print -delete
