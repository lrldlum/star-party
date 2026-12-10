#!/usr/bin/env bash
# One-command recovery for the Star Party backend on this box (e.g. after a box move wiped /var/lib, /usr/local, /tmp).
# Idempotent: safe to run on a healthy box; it only installs/starts what is missing and only restores the DB if it is EMPTY.
#   1. installs docker (engine + compose plugin) and cloudflared if missing (ensure-packages.sh; persisted debs in $ASTRO/deploy/packages), and loads images from $ASTRO/deploy/packages/stack-images.tar.gz (ensure-images.sh; never rebuilds from main)
#   2. starts dockerd (no systemd here) and brings the compose stack up from the bind mounts in $ASTRO/data/{pg,minio,spool}
#   3. restores the newest dump (backups/auto/*.sql.gz, backups/*.sql.gz, backups/*.dump) if the DB has no tables
#   4. installs + starts the edge forwarder, the quick tunnel and the supervisor (which does hourly dumps)
#   5. prints local + tunnel health and the tunnel URL
# Never prints secrets. Does not touch DNS / Cloudflare accounts. Canonical copy: repo deploy/box/restore.sh
set -u
# NB: no --build on purpose: a healthy box must not get its api recreated by a restore run (images build only if missing).
ASTRO=${ASTRO:-/workspace/astro}
REPO=$ASTRO/repo
OPS=$REPO/deploy/box
# (a copy also lives at $ASTRO/deploy/restore.sh; keep them identical)
DATA=${ASTRO_DATA:-$ASTRO/data}
say() { echo "[restore $(date -u +%H:%M:%SZ)] $*"; }
dc() { (cd "$REPO" && sudo -n docker compose "$@"); }

# 1. packages (persisted debs in $ASTRO/deploy/packages; no-op if already installed)
"$OPS/ensure-packages.sh" || { say "ensure-packages failed"; exit 1; }
say "docker: $(docker --version 2>/dev/null) / $(docker compose version 2>/dev/null) / $(cloudflared --version 2>/dev/null)"

# 2. dockerd + data dirs + stack
if ! sudo -n docker info >/dev/null 2>&1; then
  pgrep -x dockerd >/dev/null || { say "starting dockerd"; sudo -n nohup /usr/sbin/dockerd --host=unix:///var/run/docker.sock --iptables=true >> "$ASTRO/dockerd.log" 2>&1 & }
  for _ in $(seq 1 60); do sudo -n docker info >/dev/null 2>&1 && break; sleep 1; done
fi
sudo -n docker info >/dev/null 2>&1 || { say "dockerd failed to start; see $ASTRO/dockerd.log"; exit 1; }
mkdir -p "$DATA/pg" "$DATA/minio" "$DATA/spool"
[ -n "$(ls -A "$DATA/pg" 2>/dev/null)" ] || { sudo -n chown 70:70 "$DATA/pg"; sudo -n chmod 700 "$DATA/pg"; }   # postgres:16-alpine uid
# Recursive: a box copy leaves objects owned by the copying uid (e.g. box/1000); chainguard minio is 65532.
# Only the top-level chown left MinIO crash-looping ("Unable to write to the backend") after the 2026-11-29 replace.
sudo -n chown -R 65532:65532 "$DATA/minio"
# If a persisted PG data dir lost its empty runtime folders (common after a box copy) or a stale
# postmaster.pid (PID 1 from the previous container), fix those only. Never drop or restore data here.
if [ -f "$DATA/pg/PG_VERSION" ]; then
  if [ -f "$DATA/pg/postmaster.pid" ] && ! dc ps --status running --services 2>/dev/null | grep -qx db; then
    say "removing stale postmaster.pid"
    sudo -n rm -f "$DATA/pg/postmaster.pid"
  fi
  sudo -n chown -R 70:70 "$DATA/pg"
  sudo -n chmod 700 "$DATA/pg"
  for d in pg_commit_ts pg_dynshmem pg_notify pg_replslot pg_serial pg_snapshots pg_stat pg_stat_tmp pg_tblspc pg_twophase pg_logical/snapshots pg_logical/mappings; do
    if [ ! -d "$DATA/pg/$d" ]; then
      say "creating missing empty PG dir $d"
      sudo -n mkdir -p -m 700 "$DATA/pg/$d"
      sudo -n chown 70:70 "$DATA/pg/$d"
    fi
  done
fi
say "compose up (bind mounts in $DATA)"
# Never --build from $REPO (main may be ahead of the live engine). Load repo-api, repo-worker,
# repo-asiair, postgres and minio from $ASTRO/deploy/packages/stack-images.tar.gz if they are missing.
if ! "$OPS/ensure-images.sh"; then
  say "images missing; will not rebuild from main; load stack-images.tar.gz or build from deploy-src-<live sha>"
  exit 1
fi
dc up -d --no-build >> "$ASTRO/restore-compose.log" 2>&1 || { say "compose up failed; see $ASTRO/restore-compose.log"; exit 1; }
for _ in $(seq 1 60); do dc exec -T db pg_isready -U stack -d stacktogether >/dev/null 2>&1 && break; sleep 1; done

# 3. restore if empty (the api's startup create_all makes tables, so "empty" = no users rows AND no dump restored)
users=$(dc exec -T db psql -U stack -d stacktogether -Atc "select count(*) from users" 2>/dev/null | tr -d '\r')
if [ -z "$users" ] || [ "$users" = "0" ]; then
  dump=$(ls -1t "$ASTRO"/backups/auto/*.sql.gz "$ASTRO"/backups/*.sql.gz "$ASTRO"/backups/*.dump 2>/dev/null | head -1)
  if [ -n "$dump" ]; then
    say "DB is empty (users=${users:-none}); restoring $dump"
    dc stop api worker >/dev/null 2>&1
    dc exec -T db psql -U stack -d postgres -qc "DROP DATABASE IF EXISTS stacktogether WITH (FORCE);" -c "CREATE DATABASE stacktogether OWNER stack;"
    case "$dump" in
      *.sql.gz) zcat "$dump" | dc exec -T db psql -U stack -d stacktogether -q -v ON_ERROR_STOP=1 > "$ASTRO/restore-db.log" 2>&1 ;;
      *.dump)   dc exec -T db pg_restore -U stack -d stacktogether --no-owner < "$dump" > "$ASTRO/restore-db.log" 2>&1 ;;
    esac
    say "restore exit $? (log $ASTRO/restore-db.log); users now: $(dc exec -T db psql -U stack -d stacktogether -Atc 'select count(*) from users' | tr -d '\r')"
    dc start api worker >/dev/null 2>&1
  else
    say "DB is empty and no dump found under $ASTRO/backups"
  fi
else
  say "DB has $users users; not restoring"
fi
for _ in $(seq 1 60); do curl -sf http://127.0.0.1:8741/api/health >/dev/null && break; sleep 1; done

# 4. forwarder + tunnel + supervisor
sudo -n install -m 755 "$OPS/cf-edge-forward.py" /usr/local/bin/cf-edge-forward.py
if ! pgrep -f cf-edge-forward.py >/dev/null; then
  say "starting edge forwarder"; (cd "$REPO" && setsid nohup python3 /usr/local/bin/cf-edge-forward.py >> "$ASTRO/cf-edge-forward.log" 2>&1 < /dev/null &)
fi
# shellcheck source=tunnel-mode.sh
. "$OPS/tunnel-mode.sh"
if [ "$(tunnel_mode)" = named ]; then
  # Permanent hostname: $ASTRO/tunnel.env + $ASTRO/named-tunnel/{config.yml,credentials.json} (not in the repo).
  if ! pgrep -f "$(tunnel_cf_pattern)" >/dev/null; then
    say "starting NAMED tunnel ($TUNNEL_PUBLIC_URL, http2 via forwarder; URL does not change)"
    echo "=== restore.sh named $(date -u +%FT%TZ)" >> "$ASTRO/tunnel.log"
    "$OPS/recover-stale-tunnel.sh" start || say "named tunnel NOT started (see supervisor.log); set TUNNEL_MODE=quick in $ASTRO/tunnel.env to fall back"
    sleep 8
  fi
elif ! pgrep -f 'cloudflared tunnel --url http://127.0.0.1:8741' >/dev/null; then
  say "starting quick tunnel (http2 via forwarder; URL WILL change)"
  echo "=== restore.sh $(date -u +%FT%TZ)" >> "$ASTRO/tunnel.log"
  read -r -a _edges <<< "$("$OPS/recover-stale-tunnel.sh" edge-flags)"
  (cd "$REPO" && TUNNEL_TRANSPORT_PROTOCOL=http2 setsid nohup cloudflared tunnel --url http://127.0.0.1:8741 "${_edges[@]}" --protocol http2 --no-autoupdate --no-prechecks >> "$ASTRO/tunnel.log" 2>&1 < /dev/null &)
  sleep 8
fi
"$OPS/start-supervisor.sh"

# 5. report
url=$(tunnel_public_url)
echo "$url" > "$ASTRO/tunnel_url.txt"
code=000; for _ in $(seq 1 20); do code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$url/api/health"); [ "$code" = 200 ] && break; sleep 3; done
say "local  /api/health: $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8741/api/health)"
say "tunnel /api/health: $code"
say "TUNNEL URL: $url"
grep -q "$url" "$REPO/mobile/eas.json" || say "NOTE: mobile/eas.json preview EXPO_PUBLIC_API_URL is not $url; update + commit it before an EAS build"
