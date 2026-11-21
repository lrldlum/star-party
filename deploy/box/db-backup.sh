#!/usr/bin/env bash
# Hourly Postgres dump for the box, called from supervisor.sh every loop (no cron on this box).
# Writes $ASTRO/backups/auto/stacktogether_auto_YYYYmmdd_HHMMSS.sql.gz only if the newest one is
# older than BACKUP_EVERY_SEC (default 3600), and keeps the newest BACKUP_KEEP (default 48).
# `db-backup.sh now` forces a dump. Plain SQL (pg_dump), restorable with restore.sh.
set -u
ASTRO=${ASTRO:-/workspace/astro}
REPO=$ASTRO/repo
DIR=$ASTRO/backups/auto
EVERY=${BACKUP_EVERY_SEC:-3600}
KEEP=${BACKUP_KEEP:-48}
mkdir -p "$DIR"
newest=$(ls -1t "$DIR"/stacktogether_auto_*.sql.gz 2>/dev/null | head -1)
if [ "${1:-}" != "now" ] && [ -n "$newest" ]; then
  age=$(( $(date +%s) - $(stat -c %Y "$newest") ))
  [ "$age" -lt "$EVERY" ] && exit 0
fi
out="$DIR/stacktogether_auto_$(date -u +%Y%m%d_%H%M%S).sql.gz"
tmp="$out.partial"
if (cd "$REPO" && sudo -n docker compose exec -T db pg_dump -U stack -d stacktogether --no-owner) | gzip -9 > "$tmp" \
   && [ "$(zcat "$tmp" | grep -c '^COPY ')" -gt 0 ]; then
  mv "$tmp" "$out"; echo "$(date -Iseconds) backup ok $out ($(stat -c %s "$out") bytes)"
else
  rm -f "$tmp"; echo "$(date -Iseconds) backup FAILED"; exit 1
fi
ls -1t "$DIR"/stacktogether_auto_*.sql.gz 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -f
