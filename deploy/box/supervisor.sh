#!/usr/bin/env bash
# Box supervisor for Star Party (this box's PID 1 is tini, not systemd, and there is no cron).
# Every loop: install docker/cloudflared if the box wiped /usr, then start dockerd / the compose stack /
# the edge forwarder / cloudflared ONLY if missing, take an hourly DB dump (db-backup.sh, keeps 48),
# recover a running-but-dead quick tunnel (recover-stale-tunnel.sh), and run the read-only tunnel
# watchdog every 5 minutes. Once per start it also sweeps test leftovers from crashed test runs
# (sweep_test_leftovers, deploy/testclean/testclean.py sweep). SKIP_SWEEP=1 in its environment skips it (p22b-deploy.sh restarts).
# It never kills or restarts the api/worker/db containers or the edge forwarder.
# A running cloudflared is restarted only when ALL of: local /api/health is 200, public tunnel
# health has failed for 2+ consecutive checks or about 10 minutes, and recent tunnel.log lines
# show 'Tunnel not found' or no 'Registered tunnel connection' has appeared since the last start.
# Restarts are at most once per 15 minutes; each is logged as TUNNEL_RESTART old=... new=....
# Named mode (P2-2): it also keeps tunnel-ready-watch.sh running, which polls cloudflared's /ready every 15 s and
# restarts the named tunnel after 2 failed polls in a row (or starts it when missing), keeping the pidfile current.
set -u
ASTRO=${ASTRO:-/workspace/astro}
REPO=${REPO:-$ASTRO/repo}
OPS=${OPS:-$REPO/deploy/box}
SLOG=${SLOG:-$ASTRO/supervisor.log}
# P2-2b: where forwarders are installed (tests point this at a temp dir; live = /usr/local/bin via sudo install)
FWD_BIN_DIR=${FWD_BIN_DIR:-/usr/local/bin}
OLD_FWD_PORTS=${OLD_FWD_PORTS:-"7844 7845 7846 7847"}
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

# P2-2b (QA review_p22b_a610de3.md P1-4): each forwarder is checked by ITS OWN listening ports (not a pgrep that either
# forwarder satisfies) and respawned with its own ports, script and pidfile:
#   old  cf-edge-forward.py       OLD_FWD_PORTS 7844-7847   quick tunnel + OTA (unchanged code)  cf-edge-forward.log
#   p22b cf-edge-forward-p22b.py  NAMED_CF_EDGE_PORTS       named tunnel only, when set in tunnel.env (rotating own log)
ports_listening() {
  # all of "$@" (ports) LISTEN on 127.0.0.1 or 0.0.0.0? read-only /proc/net/tcp
  python3 - "$@" <<'PY'
import sys
want = {int(p) for p in sys.argv[1:]}
have = set()
for line in open("/proc/net/tcp").readlines()[1:]:
    f = line.split()
    if f[3] == "0A" and f[1].split(":")[0] in ("0100007F", "00000000"):
        have.add(int(f[1].split(":")[1], 16))
sys.exit(0 if want <= have else 1)
PY
}

install_fwd() {
  local src=$1 dst=$2
  cmp -s "$src" "$dst" 2>/dev/null && return 0
  if [ -w "$(dirname "$dst")" ]; then install -m 755 "$src" "$dst"; else sudo -n install -m 755 "$src" "$dst"; fi
}

# Does PID own a LISTEN socket on every one of the ports? (read-only /proc; QA D2: the pidfile is written only then)
ports_owned_by() {
  python3 - "$@" <<'PY'
import os, sys
pid, want = sys.argv[1], {int(p) for p in sys.argv[2:]}
inodes = {}
for line in open("/proc/net/tcp").readlines()[1:]:
    f = line.split()
    if f[3] == "0A":
        inodes[f[9]] = int(f[1].split(":")[1], 16)
owned = set()
try:
    for fd in os.listdir(f"/proc/{pid}/fd"):
        try:
            link = os.readlink(f"/proc/{pid}/fd/{fd}")
        except OSError:
            continue
        if link.startswith("socket:["):
            port = inodes.get(link[8:-1])
            if port is not None:
                owned.add(port)
except OSError:
    sys.exit(1)
sys.exit(0 if want <= owned else 1)
PY
}

ensure_one_forwarder() {
  local name=$1 script=$2 ports=$3 logf=$4 pidf=$5 pid="" i tmp
  shift 5
  # shellcheck disable=SC2086
  ports_listening $ports && return 0
  install_fwd "$OPS/$script" "$FWD_BIN_DIR/$script" || { log "edge forwarder $name: install failed"; return 1; }
  log "edge forwarder $name not listening on all of: $ports; starting it"
  # `cd || exit` then a bare `&`: $! is the python pid itself (a `cd && cmd &` list would fork a subshell)
  pid=$(cd "$REPO" || exit 1; env "$@" CF_FWD_PORTS="${ports// /,}" setsid nohup python3 "$FWD_BIN_DIR/$script" >> "$logf" 2>&1 < /dev/null & echo $!)
  # QA D2 (497f230): write the pidfile only once THIS pid owns all its ports. A second copy that lost the bind
  # race (EADDRINUSE) exits, and must never overwrite the pidfile of the one that is serving.
  for i in $(seq 1 50); do
    # shellcheck disable=SC2086
    if [ -n "$pid" ] && [ -d "/proc/$pid" ] && ports_owned_by "$pid" $ports; then
      tmp=$(mktemp "$pidf.XXXX") && echo "$pid" > "$tmp" && mv -f "$tmp" "$pidf"
      log "edge forwarder $name started pid=$pid ports: $ports"
      return 0
    fi
    [ -n "$pid" ] && [ -d "/proc/$pid" ] || break
    sleep 0.1
  done
  log "edge forwarder $name: pid ${pid:-none} did not bind all of: $ports (see $logf); pidfile not written"
  return 1
}

ensure_forwarder() {
  local named_ports mode
  mode=$(bash -c ". '$OPS/tunnel-mode.sh'; tunnel_mode")
  named_ports=$(bash -c ". '$OPS/tunnel-mode.sh'; echo \"\${NAMED_CF_EDGE_PORTS:-}\"" | tr ',' ' ')
  if [ "$mode" != named ] || [ -z "$named_ports" ]; then
    # QA N1 (497f230): keys unset = the 0ad4ead check, unchanged (pgrep, no pidfile).
    pgrep -f 'cf-edge-forward.py' >/dev/null && return 0
    install_fwd "$OPS/cf-edge-forward.py" "$FWD_BIN_DIR/cf-edge-forward.py"
    log "edge forwarder not running; starting it"
    (cd "$REPO" && nohup python3 "$FWD_BIN_DIR/cf-edge-forward.py" >> "$ASTRO/cf-edge-forward.log" 2>&1 &)
    return 0
  fi
  # P2-2b on: each forwarder by its own ports (QA a610de3 P1-4), each with a verified pidfile.
  ensure_one_forwarder old cf-edge-forward.py "$OLD_FWD_PORTS" "$ASTRO/cf-edge-forward.log" "$ASTRO/cf-edge-forward.pid"
  ensure_one_forwarder p22b cf-edge-forward-p22b.py "$named_ports" "$ASTRO/cf-edge-forward-p22b.stdout.log" \
    "$ASTRO/cf-edge-forward-p22b.pid" CF_FWD_LOG_FILE="$ASTRO/cf-edge-forward-p22b.log"
}

ensure_cloudflared() {
  # Mode comes from $ASTRO/tunnel.env (absent = quick). Re-read every loop so a cutover/rollback needs no restart
  # of this supervisor; the start command itself lives only in recover-stale-tunnel.sh (start_tunnel).
  local mode pattern
  mode=$(bash -c ". '$OPS/tunnel-mode.sh'; tunnel_mode")
  pattern=$(bash -c ". '$OPS/tunnel-mode.sh'; tunnel_cf_pattern")
  # QA D6: only a real cloudflared with that command line counts (not a shell/tail whose args contain the pattern)
  [ -n "$(bash -c ". '$OPS/tunnel-mode.sh'; cf_verified_pids \"\$1\"" _ "$pattern")" ] && return 0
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
  forwarders) ensure_forwarder ;;   # P2-2b: forwarder checks only (selftest / manual)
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
      # QA NEW-4: SKIP_SWEEP=1 (p22b-deploy.sh restarts) skips this start's sweep: a restart must never run a second
      # sweep next to one that is still running, nor hold the watch back for up to 900 s. Unset = unchanged.
      if [ "$swept" = 0 ] && [ "${SKIP_SWEEP:-0}" = 1 ]; then log "test-leftover sweep skipped (SKIP_SWEEP=1)"; swept=1; fi
      if [ "$swept" = 0 ] && sudo -n docker info >/dev/null 2>&1; then sweep_test_leftovers; swept=1; fi
      ensure_forwarder
      ensure_cloudflared
      ensure_ready_watch
      recover_stale_tunnel
      "$OPS/tunnel-watchdog.sh" || log "watchdog exited $?"
      sleep "$INTERVAL"
    done ;;
esac
