#!/usr/bin/env bash
# Back up the Compose deployment: PostgreSQL (pg_dump custom format) + media volume.
#   deploy/backup.sh [target-dir]        default: ./backups
# Keeps the newest $KEEP (default 14) backups. Schedule it with cron/systemd, e.g. daily:
#   15 3 * * * cd /opt/artframe && deploy/backup.sh /var/backups/artframe >> /var/log/artframe-backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."
COMPOSE=(docker compose -f deploy/compose.yaml --env-file deploy/.env)
TARGET="${1:-backups}"
KEEP="${KEEP:-14}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST="$TARGET/artframe-$STAMP"
mkdir -p "$DEST"
chmod 700 "$TARGET" "$DEST"

echo "[backup] database -> $DEST/db.dump"
"${COMPOSE[@]}" exec -T postgres pg_dump -U artframe -d artframe --format=custom --no-owner > "$DEST/db.dump"

echo "[backup] media -> $DEST/media.tar.gz"
"${COMPOSE[@]}" exec -T api tar -C /data -czf - media > "$DEST/media.tar.gz"

"${COMPOSE[@]}" exec -T api python -m app.migrations --status > "$DEST/migrations.txt"
( cd "$DEST" && sha256sum db.dump media.tar.gz migrations.txt > SHA256SUMS )

# Sanity: the dump must be readable.
"${COMPOSE[@]}" exec -T postgres pg_restore --list < "$DEST/db.dump" > /dev/null
echo "[backup] ok: $DEST ($(du -sh "$DEST" | cut -f1))"

ls -1d "$TARGET"/artframe-* 2>/dev/null | sort | head -n -"$KEEP" | xargs -r rm -rf
