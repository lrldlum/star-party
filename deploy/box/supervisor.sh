#!/usr/bin/env bash
# Box supervisor for Star Party (this box's PID 1 is tini, not systemd, and there is no cron).
# Every loop: install docker/cloudflared if the box wiped /usr, then start dockerd / the compose stack /
# the edge forwarder / cloudflared ONLY if missing, take an hourly DB dump (db-backup.sh, keeps 48),
# and run the read-only tunnel watchdog every 5 minutes. It never kills or restarts a running process.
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
  [ -x /usr/local/bin/cf-edge-forward.py ] || sudo -n install -m 755 "$OPS/cf-edge-forward.py" /usr/local/bin/cf-edge-forward.py
  pgrep -f 'cf-edge-forward.py' >/dev/null && return 0
  log "edge forwarder not running; starting it"
  (cd "$REPO" && nohup python3 /usr/local/bin/cf-edge-forward.py >> "$ASTRO/cf-edge-forward.log" 2>&1 &)
}

ensure_cloudflared() {
  pgrep -f 'cloudflared tunnel --url http://127.0.0.1:8741' >/dev/null && return 0
  log "cloudflared not running; starting a quick tunnel (the URL WILL change; the watchdog will alert)"
  (cd "$REPO" && TUNNEL_TRANSPORT_PROTOCOL=http2 nohup cloudflared tunnel --url http://127.0.0.1:8741 --edge 127.0.0.1:7844 --protocol http2 --no-autoupdate --no-prechecks >> "$ASTRO/tunnel.log" 2>&1 &)
}

case "${1:-loop}" in
  once)
    ensure_packages
    ensure_docker && ensure_stack; ensure_forwarder; ensure_cloudflared; sleep 20; "$OPS/tunnel-watchdog.sh" ;;
  loop)
    echo $$ > "$ASTRO/supervisor.pid"
    log "supervisor started pid $$"
    while true; do
      ensure_packages
      ensure_docker && ensure_stack && ensure_backup
      ensure_forwarder
      ensure_cloudflared
      "$OPS/tunnel-watchdog.sh" || log "watchdog exited $?"
      sleep "$INTERVAL"
    done ;;
esac
