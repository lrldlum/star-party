#!/usr/bin/env bash
# P2-2b selftest (QA review_p22b_a610de3.md P1-3, P1-4, P3-1, P3-5). Temp dirs and OS-assigned free loopback ports only;
# fake cloudflared; kills only pids it started (from its own pidfiles). Never touches /usr/local/bin, 7844-7857, 8791,
# $ASTRO live files, or a live process.
set -u
OPS=$(cd "$(dirname "$0")/../.." && pwd)
td=$(mktemp -d /tmp/p22b-selftest.XXXX)
f=0
pass() { echo "PASS $1"; }
fail() { echo "FAIL $1"; f=$((f + 1)); }
free_ports() { python3 -c 'import socket,sys
ss=[socket.socket() for _ in range(int(sys.argv[1]))]
[s.bind(("127.0.0.1",0)) for s in ss]; print(" ".join(str(s.getsockname()[1]) for s in ss))' "$1"; }
listening() { python3 - "$@" <<'PY'
import sys
want={int(p) for p in sys.argv[1:]}; have=set()
for l in open("/proc/net/tcp").readlines()[1:]:
    x=l.split()
    if x[3]=="0A": have.add(int(x[1].split(":")[1],16))
sys.exit(0 if want<=have else 1)
PY
}
wait_listen() { local i; for i in $(seq 1 40); do listening "$@" && return 0; sleep 0.25; done; return 1; }
OLDP=$(free_ports 4); NEWP=$(free_ports 4); PROXYP=$(free_ports 1); MPORT=$(free_ports 1)
mkdir -p "$td/bin" "$td/fwdbin" "$td/nt" "$td/repo"
printf '{"AccountTag":"x","TunnelSecret":"eA==","TunnelID":"00000000-0000-0000-0000-000000000000"}\n' > "$td/nt/credentials.json"
chmod 600 "$td/nt/credentials.json"
printf 'tunnel: 00000000-0000-0000-0000-000000000000\ncredentials-file: %s\nmetrics: 127.0.0.1:%s\ningress:\n  - service: http_status:404\n' "$td/nt/credentials.json" "$MPORT" > "$td/nt/config.yml"
printf 'TUNNEL_MODE=named\nTUNNEL_PUBLIC_URL=https://p22b-selftest.invalid\nNAMED_CF_EDGE_PORTS=%s\nNAMED_CF_RETRIES=2\n' "${NEWP// /,}" > "$td/tunnel.env"
cat > "$td/bin/cloudflared" <<'PY'
#!/usr/bin/env python3
import time; time.sleep(600)
PY
chmod +x "$td/bin/cloudflared"
realcurl=$(command -v curl)
printf '#!/bin/sh\nfor a in "$@"; do case "$a" in *p22b-selftest.invalid*) printf 200; exit 0 ;; esac; done\nexec %s "$@"\n' "$realcurl" > "$td/bin/curl"
chmod +x "$td/bin/curl"
envs=(PATH="$td/bin:$PATH" ASTRO="$td" REPO="$td/repo" OPS="$OPS" TUNNEL_ENV="$td/tunnel.env" NAMED_TUNNEL_DIR="$td/nt"
  NAMED_TUNNEL_CONFIG="$td/nt/config.yml" TUNNEL_LOCK="$td/lock" SLOG="$td/supervisor.log" ALERTS="$td/alerts.log"
  TUNNEL_LOG="$td/tunnel.log" TUNNEL_RECOVER_STATE="$td/state" URL_FILE="$td/url" WAIT_URL_SEC=10
  LOCAL_HEALTH_URL=https://p22b-selftest.invalid/ TUNNEL_WATCHDOG_CMD=true TUNNEL_PUBLISH_CMD=true
  FWD_BIN_DIR="$td/fwdbin" OLD_FWD_PORTS="$OLDP" CF_EDGE_PORTS="$OLDP" SAND_EGRESS_TUNNEL_PROXY_ADDR="127.0.0.1:$PROXYP"
  TUNNEL_PUBLIC_STATE="$td/public.state")
pat="cloudflared tunnel --config $td/nt/config.yml"
cleanup() {
  for p in "$td/cf-edge-forward.pid" "$td/cf-edge-forward-p22b.pid"; do [ -f "$p" ] && kill "$(cat "$p")" 2>/dev/null; done
  pkill -f "$pat" 2>/dev/null
  rm -rf "$td"
}
trap cleanup EXIT

# --- P1-4 / P3-5: supervisor checks each forwarder by its own ports, installs p22b to its own path
env "${envs[@]}" "$OPS/supervisor.sh" forwarders
wait_listen $OLDP && wait_listen $NEWP && pass "supervisor started both forwarders (old $OLDP, p22b $NEWP)" || fail "forwarders not listening"
[ -x "$td/fwdbin/cf-edge-forward-p22b.py" ] && cmp -s "$td/fwdbin/cf-edge-forward.py" "$OPS/cf-edge-forward.py" \
  && cmp -s "$OPS/cf-edge-forward.py" <(git -C "$OPS" show 0ad4ead:deploy/box/cf-edge-forward.py) \
  && pass "p22b installed as its own file; old cf-edge-forward.py unchanged from 0ad4ead (OTA/quick keep old code)" \
  || fail "install paths / old forwarder changed"
oldpid=$(cat "$td/cf-edge-forward.pid"); newpid=$(cat "$td/cf-edge-forward-p22b.pid")
kill "$newpid"; sleep 1
env "${envs[@]}" "$OPS/supervisor.sh" forwarders
wait_listen $NEWP && [ "$(cat "$td/cf-edge-forward-p22b.pid")" != "$newpid" ] && kill -0 "$oldpid" \
  && pass "p22b forwarder died while old one ran -> respawned (old pgrep check would not)" || fail "p22b not respawned"
kill "$oldpid"; sleep 1
env "${envs[@]}" "$OPS/supervisor.sh" forwarders
wait_listen $OLDP && [ "$(cat "$td/cf-edge-forward.pid")" != "$oldpid" ] \
  && pass "old forwarder died while p22b ran -> respawned" || fail "old not respawned"
grep -q "CF_FWD_LOG_FILE" /proc/"$(cat "$td/cf-edge-forward-p22b.pid")"/environ 2>/dev/null \
  && pass "p22b forwarder logs to its own rotating file" || fail "p22b log file env missing"

# --- P1-3 / P3-1: named start uses NAMED_CF_EDGE_PORTS + --retries 2, no --no-prechecks; kept on every restart path
args_ok() {
  local pid cmd p
  pid=$(pgrep -f "$pat" | head -1); [ -n "$pid" ] || return 1
  cmd=$(tr '\0' ' ' < /proc/"$pid"/cmdline)
  for p in $NEWP; do case "$cmd" in *"--edge 127.0.0.1:$p"*) ;; *) return 1 ;; esac; done
  for p in $OLDP; do case "$cmd" in *"127.0.0.1:$p"*) return 1 ;; esac; done
  case "$cmd" in *"--retries 2"*) ;; *) return 1 ;; esac
  case "$cmd" in *no-prechecks*) return 1 ;; esac
  return 0
}
env "${envs[@]}" "$OPS/recover-stale-tunnel.sh" start
args_ok && pass "named start: --edge p22b ports, --retries 2, prechecks on" || fail "named start args: $(pgrep -af "$pat")"
pkill -f "$pat"; sleep 0.5
env "${envs[@]}" "$OPS/recover-stale-tunnel.sh" start    # what the watch / supervisor do when it is missing
args_ok && pass "restart after a kill keeps the p22b ports" || fail "restart reverted: $(pgrep -af "$pat")"
env "${envs[@]}" "$OPS/recover-stale-tunnel.sh" restart-ready selftest >/dev/null 2>&1
args_ok && pass "restart-ready (watch path) keeps the p22b ports" || fail "restart-ready reverted: $(pgrep -af "$pat")"
# p22b forwarder down -> named start falls back to the old ports (never dials refused ports), and logs it
kill "$(cat "$td/cf-edge-forward-p22b.pid")"; sleep 1; pkill -f "$pat"; sleep 0.5
env "${envs[@]}" "$OPS/recover-stale-tunnel.sh" start
cmd=$(tr '\0' ' ' < /proc/"$(pgrep -f "$pat" | head -1)"/cmdline)
case "$cmd" in *"127.0.0.1:${OLDP%% *}"*) grep -q "not listening; falling back" "$td/supervisor.log" \
  && pass "p22b ports down -> fallback to old ports, logged" || fail "fallback not logged" ;; *) fail "no fallback: $cmd" ;; esac
# Nov 27: the supervisor-loop restart (recover-stale-tunnel.sh run) is gated too: never into a dark egress path
printf 'NAMED_PATH_PROBE=1\n' >> "$td/tunnel.env"
g=$(env "${envs[@]}" PATH_PROBE_CMD="exit 1" "$OPS/recover-stale-tunnel.sh" restart-gate)
case "$g" in egress_dark*) pass "run() gate: probe down -> skip ($g)" ;; *) fail "gate with probe down: '$g'" ;; esac
g=$(env "${envs[@]}" PATH_PROBE_CMD="exit 0" "$OPS/recover-stale-tunnel.sh" restart-gate)
[ -z "$g" ] && pass "run() gate: probe up -> restart allowed" || fail "gate with probe up: '$g'"
g=$(env "${envs[@]}" PATH_PROBE_CMD="exit 3" "$OPS/recover-stale-tunnel.sh" restart-gate)
[ -z "$g" ] && pass "run() gate: probe error -> restart allowed (never blocks on a broken probe)" || fail "gate with probe error: '$g'"
python3 -c "
import http.server,sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(s): s.send_response(200); s.end_headers()
    def log_message(s,*a): pass
http.server.HTTPServer(('127.0.0.1',int(sys.argv[1])),H).serve_forever()" "$MPORT" & rp=$!
sleep 0.7
g=$(env "${envs[@]}" PATH_PROBE_CMD="exit 0" "$OPS/recover-stale-tunnel.sh" restart-gate)
kill "$rp" 2>/dev/null
[ "$g" = ready_already_200 ] && pass "run() gate: /ready already 200 -> skip (no double restart)" || fail "gate /ready 200: '$g'"
# rollback: drop the two keys -> plain old command line
printf 'TUNNEL_MODE=named\nTUNNEL_PUBLIC_URL=https://p22b-selftest.invalid\n' > "$td/tunnel.env"
pkill -f "$pat"; sleep 0.5
env "${envs[@]}" "$OPS/recover-stale-tunnel.sh" start
cmd=$(tr '\0' ' ' < /proc/"$(pgrep -f "$pat" | head -1)"/cmdline)
case "$cmd" in *"--retries"*) fail "rollback still has --retries" ;; *"127.0.0.1:${OLDP%% *}"*) pass "rollback (keys removed): old ports, default retries" ;; *) fail "rollback cmd: $cmd" ;; esac

[ "$f" = 0 ] || { echo "--- supervisor.log"; cat "$td/supervisor.log"; }
[ "$f" = 0 ] && { echo "p22b selftest: all passed"; exit 0; } || { echo "p22b selftest: $f failure(s)"; exit 1; }
