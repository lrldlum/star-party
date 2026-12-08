#!/usr/bin/env bash
# Box supervisor for Star Party (this box's PID 1 is tini, not systemd, and there is no cron).
# Every loop: install docker/cloudflared if the box wiped /usr, then start dockerd / the compose stack /
# the edge forwarder / cloudflared ONLY if missing, take an hourly DB dump (db-backup.sh, keeps 48),
# recover a running-but-dead quick tunnel (recover-stale-tunnel.sh), and run the read-only tunnel
# watchdog every 5 minutes. Once per start it also sweeps test leftovers from crashed test runs
# (sweep_test_leftovers, deploy/testclean/testclean.py sweep).
# It never kills or restarts the api/worker/db containers or the edge forwarder.
# A running cloudflared is restarted only when ALL of: local /api/health is 200, public tunnel
# health has failed for 2+ consecutive checks or about 10 minutes, and recent tunnel.log lines
# show 'Tunnel not found' or no 'Registered tunnel connection' has appeared since the last start.
# Restarts are at most once per 15 minutes; each is logged as TUNNEL_RESTART old=... new=....
# Named mode (P2-2): it also keeps tunnel-ready-watch.sh running, which polls cloudflared's /ready every 15 s and
# restarts the named tunnel after 2 failed polls in a row (or starts it when missing), keeping the pidfile current.
set -u
ASTRO=${ASTRO:-/workspace/astro}
REPO=$ASTRO/repo
OPS=$REPO/deploy/box
SLOG=$ASTRO/supervisor.log
INTERVAL=${INTERVAL:-300}
log() { echo "$(date -Iseconds) $*" >> "$SLOG"; }

ensure_packages() {
  "$OPS/ensure-packages.sh" >> "$SLOG" 2>&1 || log "ensure-packages failed"
}

ensure_docker() {
  sudo -n docker info >/dev/null 2>&1 && return 0
  if ! pgrep -x dockerd >/dev/null; then
    log "dockerd not running; starting it"
    sudo -n nohup /usr/sbin/dockerd --host=unix:///var/run/docker.sock --iptables=true >> "$ASTRO/dockerd.log" 2>&1 &
  fi
  for _ in $(seq 1 30); do sudo -n docker info >/dev/null 2>&1 && return 0; sleep 2; done
  log "dockerd did not come up"; return 1
}

ensure_stack() {
  local want running
  # Load persisted images if /var/lib/docker was wiped. Never rebuild from $REPO (may be a newer main).
  # ensure-images.sh logs the missing line once per state change; do not run compose up (which would
  # spam "No such image: repo-asiair:latest" every 5 minutes) until the tags exist.
  if ! "$OPS/ensure-images.sh" >> "$SLOG" 2>&1; then
    return 1
  fi
  want=$(cd "$REPO" && sudo -n docker compose config --services | sort)
  running=$(cd "$REPO" && sudo -n docker compose ps --status running --services 2>/dev/null | sort)
  if [ "$want" != "$running" ]; then
    log "compose services not all running (running: $(echo $running)); docker compose up -d"
    # no --build: never rebuild api/worker from whatever is on main; use the already-deployed images
    (cd "$REPO" && sudo -n docker compose up -d --no-build >> "$SLOG" 2>&1)
  fi
}

ensure_backup() {
  "$OPS/db-backup.sh" >> "$ASTRO/backup.log" 2>&1 || log "db backup failed (see backup.log)"
}

ensure_forwarder() {
  pgrep -f 'cf-edge-forward.py' >/dev/null && return 0
  sudo -n install -m 755 "$OPS/cf-edge-forward.py" /usr/local/bin/cf-edge-forward.py
  log "edge forwarder not running; starting it"
  (cd "$REPO" && nohup python3 /usr/local/bin/cf-edge-forward.py >> "$ASTRO/cf-edge-forward.log" 2>&1 &)
}

ensure_cloudflared() {
  # Mode comes from $ASTRO/tunnel.env (absent = quick). Re-read every loop so a cutover/rollback needs no restart
  # of this supervisor; the start command itself lives only in recover-stale-tunnel.sh (start_tunnel).
  local mode pattern
  mode=$(bash -c ". '$OPS/tunnel-mode.sh'; tunnel_mode")
  pattern=$(bash -c ". '$OPS/tunnel-mode.sh'; tunnel_cf_pattern")
  pgrep -f "$pattern" >/dev/null && return 0
  if [ "$mode" = named ]; then
    log "cloudflared not running; starting the NAMED tunnel (permanent URL; no server.json change expected)"
  else
    log "cloudflared not running; starting a quick tunnel (the URL WILL change; the watchdog will alert)"
  fi
  "$OPS/recover-stale-tunnel.sh" start
}

sweep_test_leftovers() {
  # Once per supervisor start (box replacement / manual restart): finish every test-run registry whose owner
  # process is gone (a crashed or SIGKILLed test run), and remove @example.com accounts on the live api that are
  # older than 12 h and claimed by no running test (admin API; real accounts, user 4, party 3 and stack
  # fc32ed885bdb are refused in code). Never stops, restarts or rebuilds api/worker/db. See deploy/testclean/CLEANUP.md.
  timeout 900 python3 "$REPO/deploy/testclean/testclean.py" sweep >> "$ASTRO/testclean.log" 2>&1 || log "test-leftover sweep exited $?"
}

ensure_ready_watch() {
  # P2-2: the 15-second named-tunnel /ready loop (tunnel-ready-watch.sh). Started if missing; it exits by itself when
  # this supervisor is gone. Harmless in quick mode (it only re-reads tunnel.env).
  local wp
  wp=$(cat "$ASTRO/tunnel-ready-watch.pid" 2>/dev/null | tr -d '[:space:]')
  [ -n "$wp" ] && kill -0 "$wp" 2>/dev/null && grep -q tunnel-ready-watch "/proc/$wp/cmdline" 2>/dev/null && return 0
  log "tunnel-ready-watch not running; starting it"
  setsid nohup "$OPS/tunnel-ready-watch.sh" loop >/dev/null 2>&1 < /dev/null &
}

recover_stale_tunnel() {
  # May restart a running cloudflared only under the conditions in recover-stale-tunnel.sh.
  # Never touches api/worker/db or the edge forwarder. DRY_RUN=1 is a no-op restart-wise.
  "$OPS/recover-stale-tunnel.sh" run || log "recover-stale-tunnel exited $?"
}

case "${1:-loop}" in
  once)
    ensure_packages
    ensure_docker && ensure_stack; ensure_forwarder; ensure_cloudflared; sleep 20; recover_stale_tunnel; "$OPS/tunnel-watchdog.sh" ;;
  loop)
    echo $$ > "$ASTRO/supervisor.pid"
    log "supervisor started pid $$"
    swept=0
    while true; do
      ensure_packages
      ensure_docker && ensure_stack && ensure_backup
      if [ "$swept" = 0 ] && sudo -n docker info >/dev/null 2>&1; then sweep_test_leftovers; swept=1; fi
      ensure_forwarder
      ensure_cloudflared
      ensure_ready_watch
      recover_stale_tunnel
      "$OPS/tunnel-watchdog.sh" || log "watchdog exited $?"
      sleep "$INTERVAL"
    done ;;
esac
