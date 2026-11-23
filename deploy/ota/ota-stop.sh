#!/usr/bin/env bash
# Stop only the OTA static server and its own cloudflared quick tunnel (pidfiles under
# /workspace/astro/ota-site/). Never touches the live API tunnel (cloudflared on
# :8741, supervisor, cf-edge-forward, tunnel.log, or server.json).
set -euo pipefail

ASTRO=${ASTRO:-/workspace/astro}
SITE=${OTA_SITE:-$ASTRO/ota-site}

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*"; }

# Kill pid if it is still a process whose cmdline contains $pattern.
# Does not pkill/killall and never matches the live API tunnel pattern
# (cloudflared tunnel --url http://127.0.0.1:8741).
stop_pidfile() {
  local pf=$1 pattern=$2 name=$3
  if [ ! -f "$pf" ]; then
    return 0
  fi
  local pid
  pid=$(tr -d '[:space:]' < "$pf" || true)
  if ! [[ "${pid:-}" =~ ^[0-9]+$ ]]; then
    log "ignoring bad pidfile $pf"
    rm -f "$pf"
    return 0
  fi
  if [ ! -d "/proc/$pid" ]; then
    log "$name pid $pid already gone"
    rm -f "$pf"
    return 0
  fi
  local cmd
  cmd=$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)
  if [ -z "$cmd" ] || [ "${cmd#*"$pattern"}" = "$cmd" ]; then
    log "refusing to kill pid $pid for $name: cmdline does not match '$pattern'"
    rm -f "$pf"
    return 0
  fi
  log "stopping $name pid $pid"
  kill "$pid" 2>/dev/null || true
  local i
  for i in 1 2 3 4 5 6 7 8 9 10; do
    [ -d "/proc/$pid" ] || break
    sleep 0.2
  done
  if [ -d "/proc/$pid" ]; then
    log "$name pid $pid still running; kill -9"
    kill -9 "$pid" 2>/dev/null || true
    sleep 0.2
  fi
  rm -f "$pf"
  if [ -d "/proc/$pid" ]; then
    log "WARN $name pid $pid still present after kill -9"
    return 1
  fi
}

# Reap a leftover OTA process if the pidfile was lost. Pattern must include the
# OTA bind (127.0.0.1:$PORT), never a bare 'cloudflared'.
reap_pattern() {
  local pattern=$1 name=$2
  local pids
  pids=$(pgrep -f "$pattern" || true)
  if [ -z "$pids" ]; then
    return 0
  fi
  local pid
  for pid in $pids; do
    log "stopping leftover $name pid $pid (no pidfile)"
    kill "$pid" 2>/dev/null || true
    local i
    for i in 1 2 3 4 5; do
      [ -d "/proc/$pid" ] || break
      sleep 0.2
    done
    if [ -d "/proc/$pid" ]; then
      kill -9 "$pid" 2>/dev/null || true
    fi
  done
}

if [ ! -d "$SITE" ]; then
  log "no OTA site at $SITE; nothing to stop"
  exit 0
fi

PORT=${OTA_PORT:-}
if [ -z "$PORT" ] && [ -f "$SITE/port" ]; then
  PORT=$(tr -d '[:space:]' < "$SITE/port" || true)
fi
PORT=${PORT:-8780}

stop_pidfile "$SITE/http.pid" "ota-http.py" "ota-http" || true
stop_pidfile "$SITE/cloudflared.pid" "cloudflared tunnel --url http://127.0.0.1:${PORT}" "ota-cloudflared" || true
reap_pattern "ota-http.py --bind 127.0.0.1 --port ${PORT}" "ota-http" || true
reap_pattern "cloudflared tunnel --url http://127.0.0.1:${PORT}" "ota-cloudflared" || true

log "OTA server and tunnel stopped (live API tunnel not touched)"
exit 0
