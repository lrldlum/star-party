#!/usr/bin/env bash
# Recover a Cloudflare quick tunnel that is still running but dead on Cloudflare's side.
# Today's failure mode: cloudflared kept running and looped 'Unauthorized: Tunnel not found'
# while the public URL returned 000 and local /api/health stayed 200. supervisor.sh only
# started cloudflared when the process was missing, so it never recovered.
#
# Called each supervisor loop (after ensure_cloudflared). Restarts cloudflared ONLY when
# ALL of these hold:
#   1. local http://127.0.0.1:8741/api/health returns 200
#   2. public tunnel /api/health has failed for 2 or more consecutive checks, or for about
#      10 minutes
#   3. recent tunnel.log lines (since this cloudflared started, looking at the last 15
#      minutes) show 'Tunnel not found', OR no 'Registered tunnel connection' has appeared
#      since the last start
# Then: stop only that cloudflared process (verified kill by pidfile/command line, never pkill; QA D6), start it with
# the exact command
# ensure_cloudflared uses, wait for a new trycloudflare URL and a 200 health check through
# it, run tunnel-watchdog.sh, and run publish-server-config.sh (server.json only, no secrets).
# FAST PATH (Nov 24 2026): if the newest connection event in tunnel.log is 'Tunnel not found' (Cloudflare has
# deleted the quick tunnel; it never comes back) and it is recent, conditions 2-3 are already proven: restart on
# the FIRST failed check instead of waiting a second loop. This box gets frozen for hours at a time; on resume the
# quick tunnel is gone and the box may be frozen again before a second loop runs (18:27 UTC incident).
# RECHECK (same incident): the 18:27:32 check ran 1 s BEFORE Cloudflare's 'Tunnel not found' (18:27:33), so a
# first failure now waits RECHECK_SEC (30 s; cloudflared re-registers a live tunnel within ~2-8 s) and checks
# public health + the log once more in the same run, counting a second failure. Log evidence is still required.
# Restarts are rate-limited to at most one per 15 minutes. Each one is logged to
# supervisor.log and tunnel_alerts.log as: TUNNEL_RESTART old=... new=...
#
# Never touches the api/worker/db containers or the edge forwarder. Never prints secrets.
# Never talks to Cloudflare accounts or DNS.
#
# Named-tunnel mode (TUNNEL_MODE=named in $ASTRO/tunnel.env, see tunnel-mode.sh and NAMED_TUNNEL.md): the
# same rules, but the public URL is the fixed $TUNNEL_PUBLIC_URL, the process is matched by its --config path,
# a public 530 (Cloudflare 1033 'tunnel not connected') counts as log evidence, and a restart waits for the SAME
# URL to answer 200 (it never changes, so server.json and installed apps need no update).
#
# DRY_RUN=1: evaluate and log the decision, change nothing (no kill, no start, no state
# write, no publish). `selftest`: stubbed decision tests; never touches the live tunnel.
# `start`: start a quick tunnel (used by supervisor ensure_cloudflared); does not kill anything.
# `decide`: run the decision function on supplied stub arguments (also used by selftest).
set -u

ASTRO=${ASTRO:-/workspace/astro}
REPO=${REPO:-$ASTRO/repo}
OPS=${OPS:-$(cd "$(dirname "$0")" && pwd)}
SLOG=${SLOG:-$ASTRO/supervisor.log}
ALERTS=${ALERTS:-$ASTRO/tunnel_alerts.log}
LOG=${TUNNEL_LOG:-$ASTRO/tunnel.log}
STATE=${TUNNEL_RECOVER_STATE:-$ASTRO/tunnel_recover.state}
URL_FILE=${URL_FILE:-$ASTRO/tunnel_url.txt}
LOCAL_HEALTH_URL=${LOCAL_HEALTH_URL:-http://127.0.0.1:8741/api/health}
# shellcheck source=tunnel-mode.sh
. "$OPS/tunnel-mode.sh"
CF_PATTERN=$(tunnel_cf_pattern)
CF_EDGE_HOST=${CF_EDGE_HOST:-127.0.0.1}
CF_EDGE_PORTS=${CF_EDGE_PORTS:-"7844 7845 7846 7847"}
CF_EDGE_FORCE_ALL=${CF_EDGE_FORCE_ALL:-0}
# P2-2b (QA review_p22b_a610de3.md P1-3): the NAMED tunnel's own forwarder ports and cloudflared --retries, read from
# $ASTRO/tunnel.env (via tunnel-mode.sh) on every start, so supervisor/watch restarts keep them. Unset = old behaviour
# (7844-7847, cloudflared's default retries). Never used for the quick tunnel.
NAMED_CF_EDGE_PORTS=${NAMED_CF_EDGE_PORTS:-}
NAMED_CF_RETRIES=${NAMED_CF_RETRIES:-}
NAMED_GATE_RECENT_SEC=${NAMED_GATE_RECENT_SEC:-120}
# QA N6 (497f230): range-check every new key; a bad value is ignored (old behaviour / safe default) and logged on
# the next named start. --retries outside 1..5 would give cloudflared unbounded (2^n s) waits or none at all.
NAMED_ENV_NOTES=""
case "$NAMED_CF_RETRIES" in
  '') ;;
  [1-5]) ;;
  *) NAMED_ENV_NOTES+="NAMED_CF_RETRIES='$NAMED_CF_RETRIES' not in 1..5, ignored (cloudflared default). "; NAMED_CF_RETRIES="" ;;
esac
if [ -n "$NAMED_CF_EDGE_PORTS" ]; then
  _ok=1
  [[ "$NAMED_CF_EDGE_PORTS" =~ ^[0-9]{1,5}(,[0-9]{1,5}){0,7}$ ]] || _ok=0
  if [ "$_ok" = 1 ]; then for _p in ${NAMED_CF_EDGE_PORTS//,/ }; do
    { [ "$((10#$_p))" -ge 1024 ] && [ "$((10#$_p))" -le 65535 ]; } || _ok=0; done; fi
  if [ "$_ok" != 1 ]; then
    NAMED_ENV_NOTES+="NAMED_CF_EDGE_PORTS='$NAMED_CF_EDGE_PORTS' is not a comma list of ports 1024..65535, ignored (old ports). "
    NAMED_CF_EDGE_PORTS=""
  fi
  unset _ok _p
fi
case "$NAMED_GATE_RECENT_SEC" in
  ''|*[!0-9]*) NAMED_ENV_NOTES+="NAMED_GATE_RECENT_SEC='$NAMED_GATE_RECENT_SEC' not a number, using 120. "; NAMED_GATE_RECENT_SEC=120 ;;
  *) if [ "$NAMED_GATE_RECENT_SEC" -lt 10 ] || [ "$NAMED_GATE_RECENT_SEC" -gt 900 ]; then
       NAMED_ENV_NOTES+="NAMED_GATE_RECENT_SEC=$NAMED_GATE_RECENT_SEC not in 10..900, using 120. "; NAMED_GATE_RECENT_SEC=120; fi ;;
esac
MIN_FAILS=${MIN_FAILS:-2}
FAIL_WINDOW_SEC=${FAIL_WINDOW_SEC:-600}
RATE_LIMIT_SEC=${RATE_LIMIT_SEC:-900}
LOG_LOOKBACK_SEC=${LOG_LOOKBACK_SEC:-900}
WAIT_URL_SEC=${WAIT_URL_SEC:-90}
DRY_RUN=${DRY_RUN:-0}
RECHECK_SEC=${RECHECK_SEC:-30}

log() { echo "$(date -Iseconds) $*" >> "$SLOG"; }

# Emit --edge <host>:<port> flags for every listening port in CF_EDGE_PORTS
# (read-only /proc/net/tcp check so we never poke the live forwarder).
# Falls back to the first configured port (7844) if none are listening yet.
edge_flags() {
  python3 - "$CF_EDGE_HOST" "$CF_EDGE_PORTS" "$CF_EDGE_FORCE_ALL" "${EDGE_FLAGS_STRICT:-0}" <<'EOF'
import ipaddress, sys
host, raw_ports, force_all = sys.argv[1], sys.argv[2], sys.argv[3] == "1"
strict = len(sys.argv) > 4 and sys.argv[4] == "1"
ports = [int(p) for p in raw_ports.replace(",", " ").split() if p.strip()]
if not ports:
    ports = [7844]
if force_all:
    chosen = ports
else:
    # /proc/net/tcp stores IPv4 in little-endian hex (e.g. 127.0.0.1 -> 0100007F) and state 0A = LISTEN.
    ip_bytes = ipaddress.IPv4Address(host).packed
    want_ips = {ip_bytes[::-1].hex().upper(), "00000000"}
    listening = set()
    try:
        with open("/proc/net/tcp") as fh:
            next(fh, None)
            for line in fh:
                parts = line.split()
                if len(parts) < 4 or parts[3] != "0A":
                    continue
                ip_hex, port_hex = parts[1].split(":")
                if ip_hex.upper() in want_ips:
                    listening.add(int(port_hex, 16))
    except OSError:
        listening = set(ports)
    chosen = [p for p in ports if p in listening] or ([] if strict else [ports[0]])
print(" ".join(f"--edge {host}:{p}" for p in chosen))
EOF
}

# Exact start command used by supervisor.sh ensure_cloudflared — keep these in lockstep.
# `exec 8>&- 9>&-`: neither cloudflared nor the backgrounded `cd && cloudflared` subshell that waits on it may inherit
# the tunnel lock fds (P2-2), or they would hold the lock for the tunnel's lifetime.
start_quick_tunnel() {
  local -a edges=()
  local tok
  for tok in $(edge_flags); do
    edges+=("$tok")
  done
  (exec 8>&- 9>&-; cd "$REPO" && TUNNEL_TRANSPORT_PROTOCOL=http2 nohup cloudflared tunnel --url http://127.0.0.1:8741 "${edges[@]}" --protocol http2 --no-autoupdate --no-prechecks >> "$LOG" 2>&1 &)
}

# Named tunnel (permanent hostname). Same edge forwarder ports; ingress and credentials come from config.yml.
start_named_tunnel() {
  local -a edges=()
  local tok why
  if ! why=$(named_tunnel_ready); then
    log "named tunnel not started: $why (set TUNNEL_MODE=quick in $TUNNEL_ENV to roll back)"
    return 1
  fi
  # P2-2: one start at a time (supervisor ensure_cloudflared, recover run, tunnel-ready-watch). do_restart already
  # holds the lock (HAVE_TUNNEL_LOCK=1); everyone else takes it here and re-checks under it, so two callers that both
  # saw "missing" can never start two named cloudflareds.
  if [ "${HAVE_TUNNEL_LOCK:-0}" != 1 ]; then
    exec 8>>"$TUNNEL_LOCK"
    if ! flock -w 60 8; then log "named tunnel start skipped: $TUNNEL_LOCK busy for 60 s"; exec 8>&-; return 1; fi
  fi
  if [ -n "$(cf_verified_pids "$CF_PATTERN")" ]; then   # QA D6: a shell/tail whose args contain the pattern is not cloudflared
    write_named_pidfile
    [ "${HAVE_TUNNEL_LOCK:-0}" != 1 ] && exec 8>&-
    return 0
  fi
  local flags="" extra=()
  [ -n "$NAMED_ENV_NOTES" ] && log "named tunnel: tunnel.env: $NAMED_ENV_NOTES"
  if [ -n "$NAMED_CF_EDGE_PORTS" ]; then
    flags=$(CF_EDGE_PORTS="$NAMED_CF_EDGE_PORTS" EDGE_FLAGS_STRICT=1 edge_flags)
    [ -n "$flags" ] || log "named tunnel: NAMED_CF_EDGE_PORTS ($NAMED_CF_EDGE_PORTS) not listening; falling back to $CF_EDGE_PORTS"
  fi
  [ -n "$flags" ] || flags=$(edge_flags)
  for tok in $flags; do
    edges+=("$tok")
  done
  [ -n "$NAMED_CF_RETRIES" ] && extra+=(--retries "$NAMED_CF_RETRIES")
  (exec 8>&- 9>&-; cd "$REPO" && TUNNEL_TRANSPORT_PROTOCOL=http2 nohup cloudflared tunnel --config "$NAMED_TUNNEL_CONFIG" "${edges[@]}" --protocol http2 --no-autoupdate "${extra[@]}" run >> "$LOG" 2>&1 &)
  write_named_pidfile
  [ "${HAVE_TUNNEL_LOCK:-0}" != 1 ] && exec 8>&-
  return 0
}

# P2-2 (QA d8683d1: the pidfile still named a cloudflared the supervisor had replaced). Wait up to 10 s for the named
# cloudflared and write its real pid (pgrep, never $! of a subshell wrapper) atomically.
write_named_pidfile() {
  local pid="" i tmp
  for i in $(seq 1 20); do
    pid=$(cf_verified_pids "$CF_PATTERN" | head -1)
    [ -n "$pid" ] && break
    sleep 0.5
  done
  [ -n "$pid" ] || { log "named tunnel pidfile not written: no process matching the config"; return 1; }
  mkdir -p "$(dirname "$NAMED_TUNNEL_PIDFILE")"
  tmp=$(mktemp "$(dirname "$NAMED_TUNNEL_PIDFILE")/.cloudflared-named.pid.XXXX")
  echo "$pid" > "$tmp" && mv "$tmp" "$NAMED_TUNNEL_PIDFILE"
}

start_tunnel() {
  if [ "$(tunnel_mode)" = named ]; then start_named_tunnel; else start_quick_tunnel; fi
}

cf_pid() { cf_verified_pids "$CF_PATTERN" | head -1; }

http_code() {
  local url=$1 code
  [ -n "$url" ] || { echo 000; return; }
  code=$(curl -s -o /dev/null -m 15 -w '%{http_code}' "$url" 2>/dev/null || true)
  echo "${code:-000}"
}

current_url() {
  local url
  if [ "$(tunnel_mode)" = named ]; then
    printf '%s' "${TUNNEL_PUBLIC_URL%/}"
    return
  fi
  url=$(quick_url_from_stream < "$LOG" 2>/dev/null)
  if [ -z "$url" ] && [ -f "$URL_FILE" ]; then
    url=$(tr -d '[:space:]' < "$URL_FILE")
  fi
  printf '%s' "$url"
}

process_start_epoch() {
  local pid=$1
  if [ -z "$pid" ] || [ ! -d "/proc/$pid" ]; then
    echo 0
    return
  fi
  date -d "$(ps -o lstart= -p "$pid")" +%s 2>/dev/null || echo 0
}

# Prints: found_not_found={0|1} registered={0|1} terminal={0|1}
# terminal=1: the last 'Tunnel not found' (>= $2) is newer than the last 'Registered tunnel connection'.
# 'Tunnel not found' is counted in lines with timestamp >= $2 (recent lookback).
# 'Registered tunnel connection' is counted in lines with timestamp >= $1 (process start).
log_evidence() {
  local since=$1 recent=$2
  python3 - "$LOG" "$since" "$recent" <<'PY'
import sys, re
from datetime import datetime, timezone
path, since, recent = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
pat = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})Z")
found = 0
registered = 0
last_reg = -1
last_nf = -1
try:
    fh = open(path, errors="replace")
except OSError:
    print("found_not_found=0 registered=0 terminal=0")
    raise SystemExit
for line in fh:
    m = pat.match(line)
    if not m:
        continue
    epoch = int(datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp())
    if "Registered tunnel connection" in line:
        last_reg = epoch
        if epoch >= since:
            registered = 1
    if "Tunnel not found" in line:
        last_nf = epoch
        if epoch >= recent:
            found = 1
terminal = 1 if (found and last_nf >= recent and last_nf >= last_reg) else 0
print(f"found_not_found={found} registered={registered} terminal={terminal}")
PY
}

load_state() {
  fail_count=0
  first_fail_at=0
  last_restart_at=0
  # shellcheck disable=SC1090
  [ -f "$STATE" ] && . "$STATE"
  : "${fail_count:=0}" "${first_fail_at:=0}" "${last_restart_at:=0}"
  case "$fail_count" in (*[!0-9]*) fail_count=0 ;; esac
  case "$first_fail_at" in (*[!0-9]*) first_fail_at=0 ;; esac
  case "$last_restart_at" in (*[!0-9]*) last_restart_at=0 ;; esac
}

save_state() {
  [ "$DRY_RUN" = 1 ] && return 0
  local dir tmp
  dir=$(dirname "$STATE")
  mkdir -p "$dir"
  tmp=$(mktemp "$dir/.tunnel_recover.XXXX")
  printf 'fail_count=%s\nfirst_fail_at=%s\nlast_restart_at=%s\n' \
    "$fail_count" "$first_fail_at" "$last_restart_at" > "$tmp"
  mv "$tmp" "$STATE"
}

# Stub-friendly decision. Prints: "<verb> <reason>" where verb is
# restart | rate_limited | skip. Arguments:
#   local_code public_code fail_count first_fail_at now last_restart_at \
#   has_not_found has_registered [terminal]
decide() {
  local local_code=$1 public_code=$2 count=$3 first=$4 now=$5 last_restart=$6 has_not_found=$7 has_registered=$8 terminal=${9:-0}
  if [ "$local_code" != 200 ]; then
    echo "skip local_unhealthy code=$local_code"
    return
  fi
  if [ "$public_code" = 200 ]; then
    echo "skip public_healthy"
    return
  fi
  [ "$first" -eq 0 ] && first=$now
  local elapsed=$((now - first))
  local sustained=0
  if [ "$count" -ge "$MIN_FAILS" ] || [ "$elapsed" -ge "$FAIL_WINDOW_SEC" ]; then
    sustained=1
  fi
  # Fast path: Cloudflare rejected the tunnel after its last registration; waiting another loop cannot help.
  [ "$terminal" = 1 ] && sustained=1
  if [ "$sustained" -ne 1 ]; then
    echo "skip not_sustained fails=$count elapsed=${elapsed}s"
    return
  fi
  if [ "$has_not_found" != 1 ] && [ "$has_registered" != 0 ]; then
    echo "skip no_log_evidence not_found=$has_not_found registered=$has_registered"
    return
  fi
  if [ "$last_restart" -gt 0 ] && [ $((now - last_restart)) -lt "$RATE_LIMIT_SEC" ]; then
    echo "rate_limited last_restart_ago=$((now - last_restart))s"
    return
  fi
  echo "restart fails=$count elapsed=${elapsed}s not_found=$has_not_found registered=$has_registered terminal=$terminal"
}

wait_for_new_tunnel() {
  local old=$1 offset=$2
  local deadline=$(( $(date +%s) + WAIT_URL_SEC ))
  local chunk url code
  if [ "$(tunnel_mode)" = named ]; then
    # Fixed hostname: wait for it to answer again (P2-2: first for the local /ready, when metrics are configured).
    url=${TUNNEL_PUBLIC_URL%/}
    local maddr
    maddr=$(named_metrics_addr)
    if [ -n "$maddr" ]; then
      while [ "$(date +%s)" -lt "$deadline" ]; do
        [ "$(http_code "http://$maddr/ready")" = 200 ] && break
        sleep 1
      done
    fi
    while [ "$(date +%s)" -lt "$deadline" ]; do
      [ "$(http_code "$url/api/health")" = 200 ] && { printf '%s' "$url"; return 0; }
      sleep 2
    done
    printf '%s' "$url"
    return 1
  fi
  while [ "$(date +%s)" -lt "$deadline" ]; do
    chunk=""
    if [ -f "$LOG" ]; then
      chunk=$(tail -c +"$((offset + 1))" "$LOG" 2>/dev/null || true)
    fi
    url=$(printf '%s' "$chunk" | quick_url_from_stream)
    if [ -n "$url" ] && [ "$url" != "$old" ]; then
      code=$(http_code "$url/api/health")
      if [ "$code" = 200 ]; then
        printf '%s' "$url"
        return 0
      fi
    fi
    sleep 2
  done
  chunk=$(tail -c +"$((offset + 1))" "$LOG" 2>/dev/null || true)
  url=$(printf '%s' "$chunk" | quick_url_from_stream)
  printf '%s' "${url:-}"
  return 1
}

do_restart() {
  local old=$1 why=${2:-}
  local offset=0 new rc
  # P2-2: hold the tunnel lock for the whole kill + start + wait (see start_named_tunnel).
  exec 9>>"$TUNNEL_LOCK"
  if ! flock -w 120 9; then log "TUNNEL_RECOVER restart skipped: $TUNNEL_LOCK busy for 120 s"; exec 9>&-; return 1; fi
  local HAVE_TUNNEL_LOCK=1
  [ -f "$LOG" ] && offset=$(stat -c %s "$LOG")
  last_restart_at=$(date +%s)
  save_state
  # QA D6: verified kill (cloudflared + exact command-line prefix; named pidfile first), never pkill -f.
  local pidf=""
  [ "$(tunnel_mode)" = named ] && pidf=$NAMED_TUNNEL_PIDFILE
  cf_kill_verified "$CF_PATTERN" "$pidf" || log "TUNNEL_RECOVER warning: cloudflared still running after SIGKILL"
  start_tunnel
  new=""
  rc=0
  new=$(wait_for_new_tunnel "$old" "$offset") || rc=$?
  [ "$(tunnel_mode)" = named ] && write_named_pidfile
  exec 9>&-
  if [ "$rc" -eq 0 ] && [ -n "$new" ]; then
    echo "$(date -Iseconds) TUNNEL_RESTART old=${old:-none} new=$new${why:+ $why}" | tee -a "$SLOG" >> "$ALERTS"
  else
    echo "$(date -Iseconds) TUNNEL_RESTART old=${old:-none} new=${new:-none} (health not 200 yet)${why:+ $why}" | tee -a "$SLOG" >> "$ALERTS"
  fi
  ${TUNNEL_WATCHDOG_CMD:-"$OPS/tunnel-watchdog.sh"} || log "watchdog exited $? after tunnel restart"
  ${TUNNEL_PUBLISH_CMD:-"$OPS/publish-server-config.sh"} || log "publish-server-config exited $? after tunnel restart"
}

# P2-2: restart the named tunnel because its own /ready failed (called by tunnel-ready-watch.sh, which decides when).
# Same kill/start/wait/log path as a recovery restart; records last_restart_at so the 5-min recovery doesn't
# immediately restart again.
# P2-2b: prints a reason to SKIP a supervisor-loop restart of the named tunnel, or nothing to go ahead.
named_restart_gate() {
  [ "$(tunnel_mode)" = named ] || return 0
  # QA N1 (497f230): with NAMED_PATH_PROBE unset the gate is off, so behaviour equals 0ad4ead exactly.
  [ "${NAMED_PATH_PROBE:-0}" = 1 ] || return 0
  local addr rc=0 age
  addr=$(named_metrics_addr)
  if [ -n "$addr" ] && [ "$(curl -s -o /dev/null -m 5 -w '%{http_code}' "http://$addr/ready" 2>/dev/null)" = 200 ]; then
    # /ready 200 skips ONLY right after a restart: that is the double restart. Otherwise a "/ready 200 but public 530"
    # tunnel (stale/zombie connection) is still recovered.
    # QA NEW-1 (89899da): "right after a restart" = the named cloudflared's own process age (ps etimes). run()'s
    # in-memory last_restart_at was loaded before its RECHECK sleep, so a restart by the watch during that sleep was
    # invisible to it (and run() then save_state'd the stale value over the watch's write).
    local p; p=$(cf_pid | head -1)
    age=$(ps -o etimes= -p "${p:-0}" 2>/dev/null | tr -d ' ')
    case "$age" in ''|*[!0-9]*) age=999999 ;; esac
    if [ "$age" -ge 0 ] && [ "$age" -lt "$NAMED_GATE_RECENT_SEC" ]; then
      echo "ready_200_after_recent_restart(${age}s ago)"
    fi
    return 0   # QA N7: /ready 200 proves the path works for cloudflared, so never call it dark
  fi
  if [ -n "${PATH_PROBE_CMD:-}" ]; then
    bash -c "$PATH_PROBE_CMD" >/dev/null 2>&1 || rc=$?
  elif [ -f "${NAMED_CF_FWD_SCRIPT:-/usr/local/bin/cf-edge-forward-p22b.py}" ]; then
    timeout 15 nice -n 10 python3 "${NAMED_CF_FWD_SCRIPT:-/usr/local/bin/cf-edge-forward-p22b.py}" probe >/dev/null 2>&1 || rc=$?
  fi
  [ "$rc" = 1 ] && echo "egress_dark(probe down; tunnel-ready-watch restarts when the path returns)"
  return 0
}

restart_ready() {
  [ "$(tunnel_mode)" = named ] || { echo "restart-ready: named mode only"; return 2; }
  load_state
  do_restart "$(current_url)" "reason=${1:-ready_fail}"
  last_restart_at=$(date +%s); fail_count=0; first_fail_at=0
  save_state
}

run() {
  load_state
  local now pid local_code public_code url start_ep recent_ep ev has_not_found=0 has_registered=1 terminal=0 decision
  now=$(date +%s)
  pid=$(cf_pid)
  if [ -z "$pid" ]; then
    [ "$DRY_RUN" = 1 ] && { log "TUNNEL_RECOVER dry_run decision=skip reason=no_cloudflared_process"; echo "skip no_cloudflared_process"; }
    return 0
  fi
  local_code=$(http_code "$LOCAL_HEALTH_URL")
  url=$(current_url)
  public_code=000
  [ -n "$url" ] && public_code=$(http_code "$url/api/health")

  if [ "$local_code" = 200 ] && [ "$public_code" != 200 ]; then
    fail_count=$((fail_count + 1))
    [ "$first_fail_at" -eq 0 ] && first_fail_at=$now
  elif [ "$public_code" = 200 ]; then
    fail_count=0
    first_fail_at=0
  fi
  # If local is unhealthy, leave the public-fail counters alone (decide will skip).

  start_ep=$(process_start_epoch "$pid")
  [ "$start_ep" -gt 0 ] || start_ep=0
  recent_ep=$((now - LOG_LOOKBACK_SEC))
  [ "$recent_ep" -lt "$start_ep" ] && recent_ep=$start_ep
  ev=$(log_evidence "$start_ep" "$recent_ep")
  case "$ev" in *found_not_found=1*) has_not_found=1 ;; esac
  case "$ev" in *registered=0*) has_registered=0 ;; esac
  case "$ev" in *terminal=1*) terminal=1 ;; esac
  # Named tunnel: Cloudflare answers 530 (error 1033) for a hostname whose tunnel has no live connection.
  [ "$(tunnel_mode)" = named ] && [ "$public_code" = 530 ] && has_not_found=1

  decision=$(decide "$local_code" "$public_code" "$fail_count" "$first_fail_at" "$now" "$last_restart_at" "$has_not_found" "$has_registered" "$terminal")
  case "$decision" in
    skip\ not_sustained*)
      if [ "$RECHECK_SEC" -gt 0 ] 2>/dev/null; then
        sleep "$RECHECK_SEC"
        now=$(date +%s)
        local_code=$(http_code "$LOCAL_HEALTH_URL")
        public_code=$(http_code "$url/api/health")
        if [ "$local_code" = 200 ] && [ "$public_code" != 200 ]; then
          fail_count=$((fail_count + 1))
        elif [ "$public_code" = 200 ]; then
          fail_count=0
          first_fail_at=0
        fi
        recent_ep=$((now - LOG_LOOKBACK_SEC))
        [ "$recent_ep" -lt "$start_ep" ] && recent_ep=$start_ep
        ev=$(log_evidence "$start_ep" "$recent_ep")
        has_not_found=0; has_registered=1; terminal=0
        case "$ev" in *found_not_found=1*) has_not_found=1 ;; esac
        case "$ev" in *registered=0*) has_registered=0 ;; esac
        case "$ev" in *terminal=1*) terminal=1 ;; esac
        [ "$(tunnel_mode)" = named ] && [ "$public_code" = 530 ] && has_not_found=1
        decision=$(decide "$local_code" "$public_code" "$fail_count" "$first_fail_at" "$now" "$last_restart_at" "$has_not_found" "$has_registered" "$terminal")
        decision="$decision (recheck after ${RECHECK_SEC}s)"
      fi
      ;;
  esac
  if [ "$DRY_RUN" = 1 ]; then
    log "TUNNEL_RECOVER dry_run decision=$decision local=$local_code public=$public_code url=${url:-none} pid=$pid"
    echo "$decision"
    return 0
  fi
  if [ "${NAMED_PATH_PROBE:-0}" = 1 ]; then   # QA NEW-1: don't overwrite a newer last_restart_at (the watch's) on disk
    local disk_lr; disk_lr=$(sed -n 's/^last_restart_at=\([0-9]*\)$/\1/p' "$STATE" 2>/dev/null | tail -1)
    [ -n "$disk_lr" ] && [ "$disk_lr" -gt "$last_restart_at" ] && last_restart_at=$disk_lr
  fi
  save_state
  case "$decision" in
    restart*)
      # P2-2b: the supervisor path must not restart into a dark egress path either (Nov 27 09:18 / 10:47: the watch
      # and this loop both restarted). Skip if /ready is already 200 (someone else recovered it) or the probe says down.
      local gate
      gate=$(named_restart_gate)
      if [ -n "$gate" ]; then
        log "TUNNEL_RECOVER skip $gate (decision was: $decision) local=$local_code public=$public_code url=${url:-none}"
        return 0
      fi
      do_restart "$url"
      ;;
    rate_limited*)
      log "TUNNEL_RECOVER $decision local=$local_code public=$public_code url=${url:-none}"
      ;;
    skip*)
      if [ "$public_code" != 200 ]; then
        log "TUNNEL_RECOVER $decision local=$local_code public=$public_code url=${url:-none}"
      fi
      ;;
  esac
}

selftest() {
  local fails=0
  # Isolate SLOG/ALERTS so a mistake cannot append to the live logs.
  local td
  td=$(mktemp -d /tmp/recover-stale-tunnel-test.XXXX)
  SLOG="$td/supervisor.log"; ALERTS="$td/alerts.log"; LOG="$td/tunnel.log"
  : > "$SLOG"; : > "$ALERTS"; : > "$LOG"

  check() {
    local name=$1 expected=$2 got
    shift 2
    got=$(MIN_FAILS=2 FAIL_WINDOW_SEC=600 RATE_LIMIT_SEC=900 decide "$@")
    case "$got" in
      "$expected"*) echo "PASS $name: $got" ;;
      *) echo "FAIL $name: expected '$expected...' got '$got'"; fails=$((fails + 1)) ;;
    esac
  }

  # 1. Healthy public URL: never restart.
  check public_healthy skip 200 200 0 0 1000 0 0 1
  # 2. Local API down, even with every other restart condition met.
  check local_unhealthy skip 000 000 2 100 1000 0 1 0
  check local_500 skip 500 000 2 100 1000 0 1 0
  # 3. First public failure, evidence present, not yet 10 minutes.
  check not_sustained_one_fail skip 200 000 1 1000 1000 0 1 1
  # 4. Two consecutive failures + 'Tunnel not found'.
  check two_fails_not_found restart 200 000 2 400 1000 0 1 1
  # 5. One failure but the outage has lasted 10 minutes.
  check ten_min_window restart 200 000 1 400 1000 0 1 1
  # 6. Two failures, no 'Tunnel not found', but a registration since start: no evidence.
  check no_evidence skip 200 000 2 400 1000 0 0 1
  # 7. Two failures, never registered since start.
  check never_registered restart 200 000 2 400 1000 0 0 0
  # 8. Rate limited (last restart 5 minutes ago).
  check rate_limited rate_limited 200 000 2 400 1000 700 1 1
  # 9. Rate-limit window elapsed (last restart 16 minutes ago).
  check rate_limit_ok restart 200 000 2 400 1000 40 1 1
  # 10. Public 530 (Cloudflare error) + 'Tunnel not found'.
  check public_530 restart 200 530 2 400 1000 0 1 0
  # 11. One failure, 9 minutes elapsed: still wait.
  check nine_min_one_fail skip 200 000 1 461 1000 0 1 1
  # 12. Three failures, both evidence bits set, no prior restart.
  check three_fails restart 200 000 3 100 1000 0 1 0
  # 13. Public 000, registered since start, 'Tunnel not found' recent: restart (the actual incident).
  check expired_tunnel_incident restart 200 000 2 400 1000 0 1 1
  # 14. Nov 24 18:27 incident: FIRST failed check, 'Tunnel not found' is the newest event -> restart now.
  check terminal_first_fail restart 200 000 1 1000 1000 0 1 1 1
  # 15. Terminal, but local API down -> still skip.
  check terminal_local_down skip 000 000 1 1000 1000 0 1 1 1
  # 16. Terminal, but public healthy -> skip.
  check terminal_public_ok skip 200 200 1 1000 1000 0 1 1 1
  # 17. Terminal still honours the 15-minute rate limit.
  check terminal_rate_limited rate_limited 200 000 1 1000 1000 700 1 1 1
  # 18. First failure, NOT terminal (a transient edge drop while reconnecting) -> still wait a loop.
  check transient_first_fail skip 200 000 1 1000 1000 0 0 1 0

  ev=$(log_evidence 0 0)
  case "$ev" in
    found_not_found=0\ registered=0\ terminal=0) echo "PASS log_evidence empty: $ev" ;;
    *) echo "FAIL log_evidence empty: $ev"; fails=$((fails + 1)) ;;
  esac

  cat > "$LOG" <<'EOF'
2026-11-23T08:04:38Z INF |  https://instructions-kodak-dist-lexington.trycloudflare.com                               |
2026-11-23T08:04:39Z INF Registered tunnel connection connIndex=0 connection=41979cac event=0
EOF
  ev=$(log_evidence 0 0)
  case "$ev" in
    found_not_found=0\ registered=1\ terminal=0) echo "PASS log_evidence healthy: $ev" ;;
    *) echo "FAIL log_evidence healthy: $ev"; fails=$((fails + 1)) ;;
  esac

  cat > "$LOG" <<'EOF'
2026-11-23T07:40:01Z ERR failed to serve incoming request error="Unauthorized: Tunnel not found"
2026-11-23T07:40:01Z ERR Register tunnel error from server side error="Unauthorized: Tunnel not found" connIndex=0
2026-11-23T07:45:01Z ERR Connection terminated error="Unauthorized: Tunnel not found"
EOF
  ev=$(log_evidence 0 0)
  case "$ev" in
    found_not_found=1\ registered=0\ terminal=1) echo "PASS log_evidence expired: $ev" ;;
    *) echo "FAIL log_evidence expired: $ev"; fails=$((fails + 1)) ;;
  esac

  ev=$(log_evidence "$(date -u -d '2026-11-23T08:00:00Z' +%s)" "$(date -u -d '2026-11-23T08:00:00Z' +%s)")
  case "$ev" in
    found_not_found=0\ registered=0\ terminal=0) echo "PASS log_evidence lookback excludes old: $ev" ;;
    *) echo "FAIL log_evidence lookback excludes old: $ev"; fails=$((fails + 1)) ;;
  esac

  cat > "$LOG" <<'EOF'
2026-11-23T07:00:00Z ERR error="Unauthorized: Tunnel not found"
2026-11-23T08:04:39Z INF Registered tunnel connection connIndex=0
EOF
  ev=$(log_evidence "$(date -u -d '2026-11-23T08:04:33Z' +%s)" "$(date -u -d '2026-11-23T08:04:33Z' +%s)")
  case "$ev" in
    found_not_found=0\ registered=1\ terminal=0) echo "PASS log_evidence since start: $ev" ;;
    *) echo "FAIL log_evidence since start: $ev"; fails=$((fails + 1)) ;;
  esac

  # The 18:27 incident log: registered 17:35, edge lost 18:27:31, then only 'Tunnel not found'.
  cat > "$LOG" <<'EOF'
2026-11-24T17:35:35Z INF Registered tunnel connection connIndex=0 connection=73fca260 event=0 ip=127.0.0.1 location=ewr14 protocol=http2
2026-11-24T18:27:31Z INF Lost connection with the edge connIndex=0
2026-11-24T18:27:33Z ERR Register tunnel error from server side error="Unauthorized: Tunnel not found" connIndex=0
2026-11-24T18:27:35Z ERR Connection terminated error="Unauthorized: Tunnel not found" connIndex=0
EOF
  ev=$(log_evidence "$(date -u -d '2026-11-24T17:04:31Z' +%s)" "$(date -u -d '2026-11-24T18:15:00Z' +%s)")
  case "$ev" in
    found_not_found=1\ registered=1\ terminal=1) echo "PASS log_evidence incident_terminal: $ev" ;;
    *) echo "FAIL log_evidence incident_terminal: $ev"; fails=$((fails + 1)) ;;
  esac
  # A later successful re-registration clears terminal (Cloudflare accepted the tunnel again).
  echo '2026-11-24T18:28:10Z INF Registered tunnel connection connIndex=0 connection=abc' >> "$LOG"
  ev=$(log_evidence "$(date -u -d '2026-11-24T17:04:31Z' +%s)" "$(date -u -d '2026-11-24T18:15:00Z' +%s)")
  case "$ev" in
    *terminal=0) echo "PASS log_evidence reregistered_not_terminal: $ev" ;;
    *) echo "FAIL log_evidence reregistered_not_terminal: $ev"; fails=$((fails + 1)) ;;
  esac

  # Full run() in DRY_RUN against a temp ASTRO, with pkill/cloudflared stubbed so a
  # logic bug cannot touch the live tunnel. curl is stubbed to 200/200 (healthy).
  mkdir -p "$td/bin" "$td/repo"
  cat > "$td/bin/curl" <<'SH'
#!/bin/sh
printf %s 200
exit 0
SH
  cat > "$td/bin/pkill" <<'SH'
#!/bin/sh
echo "LIVE PKILL STUB INVOKED: $*" >> "${PKILL_LOG:-/tmp/recover-stale-tunnel-pkill.log}"
exit 1
SH
  cat > "$td/bin/pgrep" <<'SH'
#!/bin/sh
# Pretend the current shell is cloudflared so run() has a pid, without using the live one.
echo $$
exit 0
SH
  chmod +x "$td/bin/curl" "$td/bin/pkill" "$td/bin/pgrep"
  cat > "$td/tunnel.log" <<'EOF'
2026-11-23T08:04:38Z INF |  https://example-healthy.trycloudflare.com                               |
2026-11-23T08:04:39Z INF Registered tunnel connection connIndex=0
EOF
  echo 'https://example-healthy.trycloudflare.com' > "$td/tunnel_url.txt"
  printf 'fail_count=0\nfirst_fail_at=0\nlast_restart_at=0\n' > "$td/tunnel_recover.state"
  : > "$td/pkill.log"
  local got
  got=$(
    PATH="$td/bin:$PATH" \
    ASTRO="$td" REPO="$td/repo" SLOG="$td/supervisor.log" ALERTS="$td/alerts.log" \
    TUNNEL_LOG="$td/tunnel.log" TUNNEL_RECOVER_STATE="$td/tunnel_recover.state" \
    URL_FILE="$td/tunnel_url.txt" LOCAL_HEALTH_URL="http://127.0.0.1:8741/api/health" \
    PKILL_LOG="$td/pkill.log" CF_PID_VERIFY=0 DRY_RUN=1 \
    "$OPS/recover-stale-tunnel.sh" run
  )
  case "$got" in
    skip\ public_healthy) echo "PASS dry_run_healthy_run: $got" ;;
    *) echo "FAIL dry_run_healthy_run: $got"; fails=$((fails + 1)) ;;
  esac
  if [ -s "$td/pkill.log" ]; then
    echo "FAIL pkill_not_called: $(cat "$td/pkill.log")"
    fails=$((fails + 1))
  else
    echo "PASS pkill_not_called"
  fi
  if grep -q 'TUNNEL_RESTART ' "$td/alerts.log" "$td/supervisor.log" 2>/dev/null; then
    echo "FAIL no_restart_log_on_healthy_dry_run"
    fails=$((fails + 1))
  else
    echo "PASS no_restart_log_on_healthy_dry_run"
  fi
  # State file must be unchanged in DRY_RUN.
  if grep -q 'fail_count=0' "$td/tunnel_recover.state" && grep -q 'last_restart_at=0' "$td/tunnel_recover.state"; then
    echo "PASS dry_run_state_unchanged"
  else
    echo "FAIL dry_run_state_unchanged: $(tr '\n' ' ' < "$td/tunnel_recover.state")"
    fails=$((fails + 1))
  fi

  # Stubbed expired-tunnel run: public 000, two prior fails already in state, log evidence,
  # DRY_RUN must decide restart and still not call pkill.
  cat > "$td/tunnel.log" <<'EOF'
2026-11-23T07:40:01Z ERR failed to serve incoming request error="Unauthorized: Tunnel not found"
2026-11-23T07:45:01Z ERR Register tunnel error from server side error="Unauthorized: Tunnel not found"
EOF
  printf 'fail_count=1\nfirst_fail_at=1\nlast_restart_at=0\n' > "$td/tunnel_recover.state"
  cat > "$td/bin/curl" <<'SH'
#!/bin/sh
url=""
for a in "$@"; do
  case "$a" in http*|https*) url=$a ;; esac
done
case "$url" in
  *127.0.0.1*) printf %s 200 ;;
  *) printf %s 000 ;;
esac
exit 0
SH
  chmod +x "$td/bin/curl"
  : > "$td/pkill.log"
  got=$(
    PATH="$td/bin:$PATH" \
    ASTRO="$td" REPO="$td/repo" SLOG="$td/supervisor.log" ALERTS="$td/alerts.log" \
    TUNNEL_LOG="$td/tunnel.log" TUNNEL_RECOVER_STATE="$td/tunnel_recover.state" \
    URL_FILE="$td/tunnel_url.txt" LOCAL_HEALTH_URL="http://127.0.0.1:8741/api/health" \
    PKILL_LOG="$td/pkill.log" CF_PID_VERIFY=0 DRY_RUN=1 \
    "$OPS/recover-stale-tunnel.sh" run
  )
  case "$got" in
    restart*) echo "PASS dry_run_expired_would_restart: $got" ;;
    *) echo "FAIL dry_run_expired_would_restart: $got"; fails=$((fails + 1)) ;;
  esac
  if [ -s "$td/pkill.log" ]; then
    echo "FAIL pkill_not_called_on_dry_run_restart: $(cat "$td/pkill.log")"
    fails=$((fails + 1))
  else
    echo "PASS pkill_not_called_on_dry_run_restart"
  fi
  if grep -q 'last_restart_at=0' "$td/tunnel_recover.state" && grep -q 'fail_count=1' "$td/tunnel_recover.state"; then
    echo "PASS dry_run_expired_state_unchanged"
  else
    echo "FAIL dry_run_expired_state_unchanged: $(tr '\n' ' ' < "$td/tunnel_recover.state")"
    fails=$((fails + 1))
  fi

  # api.trycloudflare.com (printed by 'failed to request quick Tunnel') is never taken as the tunnel URL.
  got=$(printf '%s\n' \
    '2026-11-24T12:57:01Z INF |  https://good-words-here-now.trycloudflare.com   |' \
    '2026-11-24T12:58:01Z ERR failed to request quick Tunnel: Post "https://api.trycloudflare.com/tunnel": context deadline exceeded' \
    | quick_url_from_stream)
  case "$got" in
    https://good-words-here-now.trycloudflare.com) echo "PASS ignores_api_trycloudflare: $got" ;;
    *) echo "FAIL ignores_api_trycloudflare: '$got'"; fails=$((fails + 1)) ;;
  esac

  # Named mode (temp ASTRO with its own tunnel.env, config.yml and dummy credentials; nothing live is read).
  mkdir -p "$td/named-tunnel"
  printf 'TUNNEL_MODE=named\nTUNNEL_PUBLIC_URL=https://starparty.example.com\n' > "$td/tunnel.env"
  printf '{}' > "$td/named-tunnel/credentials.json"
  printf 'tunnel: 00000000-0000-0000-0000-000000000000\ncredentials-file: %s\ningress:\n  - service: http://127.0.0.1:8741\n' "$td/named-tunnel/credentials.json" > "$td/named-tunnel/config.yml"
  got=$(ASTRO="$td" TUNNEL_ENV="$td/tunnel.env" TUNNEL_LOG="$td/tunnel.log" "$OPS/recover-stale-tunnel.sh" mode)
  case "$got" in
    "mode=named pattern='cloudflared tunnel --config $td/named-tunnel/config.yml' url=https://starparty.example.com") echo "PASS named_mode_detected" ;;
    *) echo "FAIL named_mode_detected: $got"; fails=$((fails + 1)) ;;
  esac
  got=$(ASTRO="$td/nonexistent" TUNNEL_ENV="$td/nonexistent/tunnel.env" TUNNEL_LOG="$td/tunnel.log" "$OPS/recover-stale-tunnel.sh" mode)
  case "$got" in
    "mode=quick pattern='cloudflared tunnel --url http://127.0.0.1:8741' "*) echo "PASS quick_mode_default" ;;
    *) echo "FAIL quick_mode_default: $got"; fails=$((fails + 1)) ;;
  esac
  # Named: public 530 sustained (state already has 1 fail), registered since start -> restart (530 is the evidence).
  cat > "$td/tunnel.log" <<'EOF'
2026-11-24T17:00:00Z INF Registered tunnel connection connIndex=0 connection=abc event=0 ip=127.0.0.1 location=bos01 protocol=http2
EOF
  printf 'fail_count=1\nfirst_fail_at=1\nlast_restart_at=0\n' > "$td/tunnel_recover.state"
  cat > "$td/bin/curl" <<'SH'
#!/bin/sh
url=""
for a in "$@"; do case "$a" in http*|https*) url=$a ;; esac; done
case "$url" in *127.0.0.1*) printf %s 200 ;; *) printf %s "${PUBLIC_CODE:-530}" ;; esac
exit 0
SH
  chmod +x "$td/bin/curl"
  : > "$td/pkill.log"
  named_run() {
    PATH="$td/bin:$PATH" ASTRO="$td" TUNNEL_ENV="$td/tunnel.env" REPO="$td/repo" SLOG="$td/supervisor.log" ALERTS="$td/alerts.log" \
    TUNNEL_LOG="$td/tunnel.log" TUNNEL_RECOVER_STATE="$td/tunnel_recover.state" URL_FILE="$td/tunnel_url.txt" \
    LOCAL_HEALTH_URL="http://127.0.0.1:8741/api/health" PKILL_LOG="$td/pkill.log" CF_PID_VERIFY=0 DRY_RUN=1 PUBLIC_CODE="$1" \
    "$OPS/recover-stale-tunnel.sh" run
  }
  got=$(named_run 530)
  case "$got" in
    restart*not_found=1*) echo "PASS named_530_would_restart: $got" ;;
    *) echo "FAIL named_530_would_restart: $got"; fails=$((fails + 1)) ;;
  esac
  got=$(named_run 502)
  case "$got" in
    skip\ no_log_evidence*) echo "PASS named_502_origin_error_no_restart: $got" ;;
    *) echo "FAIL named_502_origin_error_no_restart: $got"; fails=$((fails + 1)) ;;
  esac
  got=$(named_run 200)
  case "$got" in
    skip\ public_healthy) echo "PASS named_healthy: $got" ;;
    *) echo "FAIL named_healthy: $got"; fails=$((fails + 1)) ;;
  esac
  if [ -s "$td/pkill.log" ]; then echo "FAIL named_pkill_not_called"; fails=$((fails + 1)); else echo "PASS named_pkill_not_called"; fi

  # Full DRY_RUN run of the incident: state has 0 fails (previous check healthy), public 000, newest log event is
  # 'Tunnel not found' -> must decide restart on this first failure (old code said 'skip not_sustained').
  now_iso=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  printf '%s INF Registered tunnel connection connIndex=0\n%s ERR Register tunnel error from server side error="Unauthorized: Tunnel not found" connIndex=0\n' \
    "$(date -u -d '-20 min' +%Y-%m-%dT%H:%M:%SZ)" "$now_iso" > "$td/tunnel.log"
  rm -f "$td/tunnel.env"
  printf 'fail_count=0\nfirst_fail_at=0\nlast_restart_at=0\n' > "$td/tunnel_recover.state"
  cat > "$td/bin/curl" <<'SH'
#!/bin/sh
url=""
for a in "$@"; do case "$a" in http*|https*) url=$a ;; esac; done
case "$url" in *127.0.0.1*) printf %s 200 ;; *) printf %s 000 ;; esac
exit 0
SH
  cat > "$td/bin/ps" <<'SH'
#!/bin/sh
date -u -d '-30 min' '+%a %b %e %H:%M:%S %Y'
SH
  chmod +x "$td/bin/curl" "$td/bin/ps"
  : > "$td/pkill.log"
  got=$(
    PATH="$td/bin:$PATH" TZ=UTC \
    ASTRO="$td" TUNNEL_ENV="$td/tunnel.env" REPO="$td/repo" SLOG="$td/supervisor.log" ALERTS="$td/alerts.log" \
    TUNNEL_LOG="$td/tunnel.log" TUNNEL_RECOVER_STATE="$td/tunnel_recover.state" \
    URL_FILE="$td/tunnel_url.txt" LOCAL_HEALTH_URL="http://127.0.0.1:8741/api/health" \
    PKILL_LOG="$td/pkill.log" CF_PID_VERIFY=0 DRY_RUN=1 \
    "$OPS/recover-stale-tunnel.sh" run
  )
  case "$got" in
    restart*terminal=1*) echo "PASS dry_run_incident_first_fail_restarts: $got" ;;
    *) echo "FAIL dry_run_incident_first_fail_restarts: $got"; fails=$((fails + 1)) ;;
  esac
  [ -s "$td/pkill.log" ] && { echo "FAIL incident_pkill_not_called"; fails=$((fails + 1)); } || echo "PASS incident_pkill_not_called"

  # Exact 18:27 replay: at the first check the log only shows 'Lost connection'; Cloudflare's 'Tunnel not found'
  # lands 1 s later (written by the curl stub on its 2nd public call). The recheck must catch it and restart.
  printf '%s INF Registered tunnel connection connIndex=0\n%s INF Lost connection with the edge connIndex=0\n' \
    "$(date -u -d '-20 min' +%Y-%m-%dT%H:%M:%SZ)" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$td/tunnel.log"
  printf 'fail_count=0\nfirst_fail_at=0\nlast_restart_at=0\n' > "$td/tunnel_recover.state"
  : > "$td/pubcalls"
  cat > "$td/bin/curl" <<SH
#!/bin/sh
url=""
for a in "\$@"; do case "\$a" in http*|https*) url=\$a ;; esac; done
case "\$url" in
  *127.0.0.1*) printf %s 200 ;;
  *) echo x >> "$td/pubcalls"
     if [ "\$(wc -l < "$td/pubcalls")" -ge 2 ]; then
       echo "\$(date -u +%Y-%m-%dT%H:%M:%SZ) ERR Register tunnel error from server side error=\"Unauthorized: Tunnel not found\" connIndex=0" >> "$td/tunnel.log"
     fi
     printf %s 000 ;;
esac
exit 0
SH
  chmod +x "$td/bin/curl"
  : > "$td/pkill.log"
  got=$(
    PATH="$td/bin:$PATH" TZ=UTC RECHECK_SEC=1 \
    ASTRO="$td" TUNNEL_ENV="$td/tunnel.env" REPO="$td/repo" SLOG="$td/supervisor.log" ALERTS="$td/alerts.log" \
    TUNNEL_LOG="$td/tunnel.log" TUNNEL_RECOVER_STATE="$td/tunnel_recover.state" \
    URL_FILE="$td/tunnel_url.txt" LOCAL_HEALTH_URL="http://127.0.0.1:8741/api/health" \
    PKILL_LOG="$td/pkill.log" CF_PID_VERIFY=0 DRY_RUN=1 \
    "$OPS/recover-stale-tunnel.sh" run
  )
  case "$got" in
    restart*terminal=1*recheck*) echo "PASS dry_run_incident_replay_recheck_restarts: $got" ;;
    *) echo "FAIL dry_run_incident_replay_recheck_restarts: $got"; fails=$((fails + 1)) ;;
  esac
  # Transient edge drop: public is back (200) on the recheck -> no restart.
  printf '%s INF Lost connection with the edge connIndex=0\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$td/tunnel.log"
  printf 'fail_count=0\nfirst_fail_at=0\nlast_restart_at=0\n' > "$td/tunnel_recover.state"
  : > "$td/pubcalls"
  cat > "$td/bin/curl" <<SH
#!/bin/sh
url=""
for a in "\$@"; do case "\$a" in http*|https*) url=\$a ;; esac; done
case "\$url" in
  *127.0.0.1*) printf %s 200 ;;
  *) echo x >> "$td/pubcalls"; [ "\$(wc -l < "$td/pubcalls")" -ge 2 ] && printf %s 200 || printf %s 000 ;;
esac
exit 0
SH
  chmod +x "$td/bin/curl"
  got=$(
    PATH="$td/bin:$PATH" TZ=UTC RECHECK_SEC=1 \
    ASTRO="$td" TUNNEL_ENV="$td/tunnel.env" REPO="$td/repo" SLOG="$td/supervisor.log" ALERTS="$td/alerts.log" \
    TUNNEL_LOG="$td/tunnel.log" TUNNEL_RECOVER_STATE="$td/tunnel_recover.state" \
    URL_FILE="$td/tunnel_url.txt" LOCAL_HEALTH_URL="http://127.0.0.1:8741/api/health" \
    PKILL_LOG="$td/pkill.log" CF_PID_VERIFY=0 DRY_RUN=1 \
    "$OPS/recover-stale-tunnel.sh" run
  )
  case "$got" in
    skip\ public_healthy*recheck*) echo "PASS dry_run_transient_drop_no_restart: $got" ;;
    *) echo "FAIL dry_run_transient_drop_no_restart: $got"; fails=$((fails + 1)) ;;
  esac
  [ -s "$td/pkill.log" ] && { echo "FAIL replay_pkill_not_called"; fails=$((fails + 1)); } || echo "PASS replay_pkill_not_called"

  rm -rf "$td"
  if [ "$fails" -ne 0 ]; then
    echo "selftest: $fails failure(s)"
    return 1
  fi
  echo "selftest: all passed"
  return 0
}

case "${1:-run}" in
  start) start_tunnel ;;
  restart-ready) shift; restart_ready "$@" ;;
  mode) echo "mode=$(tunnel_mode) pattern='$CF_PATTERN' url=$(current_url)" ;;
  edge-flags) edge_flags ;;
  restart-gate) load_state; named_restart_gate ;;
  named-edge-flags) if [ -n "$NAMED_CF_EDGE_PORTS" ]; then CF_EDGE_PORTS="$NAMED_CF_EDGE_PORTS" EDGE_FLAGS_STRICT=1 edge_flags; fi ;;
  selftest) selftest ;;
  decide) shift; decide "$@" ;;
  run) run ;;
  *) echo "usage: $0 [run|start|restart-ready|mode|edge-flags|selftest|decide]" >&2; exit 2 ;;
esac
