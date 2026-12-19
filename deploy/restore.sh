#!/usr/bin/env bash
# Restore a backup made by deploy/backup.sh into the Compose deployment.
#   deploy/restore.sh backups/artframe-20260101T031500Z
# Stops the API, replaces the database and media, then starts the API again.
set -euo pipefail
cd "$(dirname "$0")/.."
SRC="${1:?usage: deploy/restore.sh <backup-dir>}"
COMPOSE=(docker compose -f deploy/compose.yaml --env-file deploy/.env)
( cd "$SRC" && sha256sum -c SHA256SUMS )

read -r -p "This REPLACES the live database and media with $SRC. Type 'restore' to continue: " answer
[ "$answer" = "restore" ] || { echo "aborted"; exit 1; }

"${COMPOSE[@]}" stop api web
"${COMPOSE[@]}" up -d postgres
echo "[restore] database"
"${COMPOSE[@]}" exec -T postgres psql -U artframe -d postgres -v ON_ERROR_STOP=1 \
  -c "DROP DATABASE IF EXISTS artframe WITH (FORCE)" -c "CREATE DATABASE artframe OWNER artframe"
"${COMPOSE[@]}" exec -T postgres pg_restore -U artframe -d artframe --no-owner --exit-on-error < "$SRC/db.dump"

echo "[restore] media"
"${COMPOSE[@]}" run --rm --no-deps -T --entrypoint sh api -c "rm -rf /data/media && tar -C /data -xzf -" < "$SRC/media.tar.gz"

"${COMPOSE[@]}" up -d api web
echo "[restore] done. Check: curl -fsS https://\$ARTFRAME_API_DOMAIN/api/v1/ready"
