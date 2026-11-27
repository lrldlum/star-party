#!/usr/bin/env bash
# P2-2b selftest (QA review_p22b_a610de3.md P1-3, P1-4, P3-1, P3-5; review_p22b_497f230.md N1, N6, D2, D6).
# Temp dirs and OS-assigned free loopback ports only; fake cloudflared. Kills only pids it started: forwarders by their
# own pidfiles, fake cloudflareds via cf_kill_verified (cloudflared argv + exact config path), never pkill.
# Never touches /usr/local/bin, 7844-7857, 8791, $ASTRO live files, or a live process.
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
# curl stub: the fake public URL's /api/health answers $td/public_code (default 200); other fake URLs 200
printf '#!/bin/sh\nfor a in "$@"; do case "$a" in *p22b-selftest.invalid/api/health*) cat %s/public_code 2>/dev/null || printf 200; exit 0 ;; *p22b-selftest.invalid*) printf 200; exit 0 ;; esac; done\nexec %s "$@"\n' "$td" "$realcurl" > "$td/bin/curl"
chmod +x "$td/bin/curl"
envs=(PATH="$td/bin:$PATH" ASTRO="$td" REPO="$td/repo" OPS="$OPS" TUNNEL_ENV="$td/tunnel.env" NAMED_TUNNEL_DIR="$td/nt"
  NAMED_TUNNEL_CONFIG="$td/nt/config.yml" TUNNEL_LOCK="$td/lock" SLOG="$td/supervisor.log" ALERTS="$td/alerts.log"
  TUNNEL_LOG="$td/tunnel.log" TUNNEL_RECOVER_STATE="$td/state" URL_FILE="$td/url" WAIT_URL_SEC=10
  LOCAL_HEALTH_URL=https://p22b-selftest.invalid/ TUNNEL_WATCHDOG_CMD=true TUNNEL_PUBLISH_CMD=true
  FWD_BIN_DIR="$td/fwdbin" OLD_FWD_PORTS="$OLDP" CF_EDGE_PORTS="$OLDP" SAND_EGRESS_TUNNEL_PROXY_ADDR="127.0.0.1:$PROXYP"
  TUNNEL_PUBLIC_STATE="$td/public.state")
pat="cloudflared tunnel --config $td/nt/config.yml"
killcf() { (TUNNEL_ENV=/dev/null; . "$OPS/tunnel-mode.sh"; cf_kill_verified "$pat"); }
cfpid() { (TUNNEL_ENV=/dev/null; . "$OPS/tunnel-mode.sh"; cf_verified_pids "$pat" | head -1); }
cleanup() {
  for p in "$td/cf-edge-forward.pid" "$td/cf-edge-forward-p22b.pid"; do
    [ -f "$p" ] && grep -q cf-edge-forward "/proc/$(cat "$p")/cmdline" 2>/dev/null && kill "$(cat "$p")" 2>/dev/null; done
  [ -n "${oldfwd_unset:-}" ] && grep -q cf-edge-forward "/proc/$oldfwd_unset/cmdline" 2>/dev/null && kill "$oldfwd_unset"
  [ -n "${decoy:-}" ] && kill "$decoy" 2>/dev/null
  [ -n "${rp:-}" ] && kill "$rp" 2>/dev/null
  killcf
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
  pid=$(cfpid); [ -n "$pid" ] || return 1
  cmd=$(tr '\0' ' ' < /proc/"$pid"/cmdline)
  for p in $NEWP; do case "$cmd" in *"--edge 127.0.0.1:$p"*) ;; *) return 1 ;; esac; done
  for p in $OLDP; do case "$cmd" in *"127.0.0.1:$p"*) return 1 ;; esac; done
  case "$cmd" in *"--retries 2"*) ;; *) return 1 ;; esac
  case "$cmd" in *no-prechecks*) return 1 ;; esac
  return 0
}
env "${envs[@]}" "$OPS/recover-stale-tunnel.sh" start
args_ok && pass "named start: --edge p22b ports, --retries 2, prechecks on" || fail "named start args: $(pgrep -af "$pat")"
killcf
env "${envs[@]}" "$OPS/recover-stale-tunnel.sh" start    # what the watch / supervisor do when it is missing
args_ok && pass "restart after a kill keeps the p22b ports" || fail "restart reverted: $(pgrep -af "$pat")"
# D6: a decoy whose command line CONTAINS the pattern (like a tail/watch/editor would) must survive restart-ready
python3 -c 'import time; time.sleep(600)' "$pat" & decoy=$!
before=$(cfpid)
env "${envs[@]}" "$OPS/recover-stale-tunnel.sh" restart-ready selftest >/dev/null 2>&1
args_ok && pass "restart-ready (watch path) keeps the p22b ports" || fail "restart-ready reverted: $(pgrep -af "$pat")"
kill -0 "$decoy" 2>/dev/null && [ -n "$(cfpid)" ] && [ "$(cfpid)" != "$before" ] \
  && pass "D6: restart-ready replaced cloudflared ($before -> $(cfpid)) and left a pattern-matching non-cloudflared process alone" \
  || fail "D6: decoy killed or cloudflared not replaced"
! grep -nE '^[^#"]*pkill +-' "$OPS/recover-stale-tunnel.sh" "$OPS/named-tunnel/p22b-deploy.sh" "$OPS/named-tunnel/qa/p22b-selftest.sh" "$OPS/tunnel-ready-watch.sh" \
  && pass "D6: no pkill in recover-stale-tunnel.sh, p22b-deploy.sh or this selftest" || fail "D6: pkill still used"
kill "$decoy" 2>/dev/null; decoy=""
# p22b forwarder down -> named start falls back to the old ports (never dials refused ports), and logs it
kill "$(cat "$td/cf-edge-forward-p22b.pid")"; sleep 1; killcf
env "${envs[@]}" "$OPS/recover-stale-tunnel.sh" start
cmd=$(tr '\0' ' ' < /proc/"$(cfpid)"/cmdline)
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
# QA NEW-1: "recent" is the named cloudflared's own process age (ps etimes), not the state file
cfage() { ps -o etimes= -p "$(cfpid)" 2>/dev/null | tr -d ' '; }
cfage_ge() { local i; for i in $(seq 1 60); do [ "$(cfage)" -ge "$1" ] 2>/dev/null && return 0; sleep 0.5; done; return 1; }
printf 'fail_count=1\nfirst_fail_at=1\nlast_restart_at=%s\n' "$(( $(date +%s) - 7200 ))" > "$td/state"
g=$(env "${envs[@]}" PATH_PROBE_CMD="exit 0" "$OPS/recover-stale-tunnel.sh" restart-gate)
case "$g" in ready_200_after_recent_restart*) pass "run() gate: /ready 200, cloudflared $(cfage) s old (state says 7200 s) -> skip (no double restart)" ;; *) fail "gate /ready 200 recent: '$g'" ;; esac
cfage_ge 11
printf 'fail_count=1\nfirst_fail_at=1\nlast_restart_at=%s\n' "$(( $(date +%s) - 2 ))" > "$td/state"
g=$(env "${envs[@]}" NAMED_GATE_RECENT_SEC=10 PATH_PROBE_CMD="exit 1" "$OPS/recover-stale-tunnel.sh" restart-gate)
[ -z "$g" ] && pass "N1/NEW-1: /ready 200, cloudflared $(cfage) s old > NAMED_GATE_RECENT_SEC=10 -> restart allowed (zombie still recovered; probe ignored)" || fail "gate /ready 200 old process: '$g'"
# N1: keys unset -> no gate at all, even with /ready 200 right after a restart
grep -v '^NAMED_PATH_PROBE=' "$td/tunnel.env" > "$td/tunnel.env.n1"
printf 'fail_count=1\nfirst_fail_at=1\nlast_restart_at=%s\n' "$(( $(date +%s) - 30 ))" > "$td/state"
g=$(env "${envs[@]}" TUNNEL_ENV="$td/tunnel.env.n1" PATH_PROBE_CMD="exit 1" "$OPS/recover-stale-tunnel.sh" restart-gate)
[ -z "$g" ] && pass "N1: NAMED_PATH_PROBE unset -> gate off (0ad4ead behaviour)" || fail "N1 gate with keys unset: '$g'"
# rollback: drop the two keys -> plain old command line
printf 'TUNNEL_MODE=named\nTUNNEL_PUBLIC_URL=https://p22b-selftest.invalid\n' > "$td/tunnel.env"
killcf
env "${envs[@]}" "$OPS/recover-stale-tunnel.sh" start
cmd=$(tr '\0' ' ' < /proc/"$(cfpid)"/cmdline)
case "$cmd" in *"--retries"*) fail "rollback still has --retries" ;; *"127.0.0.1:${OLDP%% *}"*) pass "rollback (keys removed): old ports, default retries" ;; *) fail "rollback cmd: $cmd" ;; esac

# --- N1 (497f230): keys unset + /ready 200 + public 530 sustained -> the supervisor-loop run() RESTARTS (as 0ad4ead).
# 497f230 skipped this forever ("ready_already_200").
printf 'TUNNEL_MODE=named\nTUNNEL_PUBLIC_URL=https://p22b-selftest.invalid\n' > "$td/tunnel.env"
echo 530 > "$td/public_code"
printf 'fail_count=1\nfirst_fail_at=%s\nlast_restart_at=0\n' "$(( $(date +%s) - 100 ))" > "$td/state"
n1_before=$(cfpid)
env "${envs[@]}" RECHECK_SEC=0 "$OPS/recover-stale-tunnel.sh" run >/dev/null 2>&1
grep -q "TUNNEL_RESTART" "$td/alerts.log" 2>/dev/null && [ -n "$(cfpid)" ] && [ "$(cfpid)" != "$n1_before" ] \
  && pass "N1: keys unset, /ready 200, public 530 sustained -> run() restarted ($n1_before -> $(cfpid))" \
  || fail "N1: run() did not restart: $(grep TUNNEL_RECOVER "$td/supervisor.log" | tail -1)"
# same with NAMED_PATH_PROBE=1 and the last restart long ago -> still restarts
printf 'NAMED_PATH_PROBE=1\n' >> "$td/tunnel.env"; : > "$td/alerts.log"
printf 'fail_count=1\nfirst_fail_at=%s\nlast_restart_at=%s\n' "$(( $(date +%s) - 100 ))" "$(( $(date +%s) - 1000 ))" > "$td/state"
n1_before=$(cfpid)
cfage_ge 11
env "${envs[@]}" RECHECK_SEC=0 NAMED_GATE_RECENT_SEC=10 PATH_PROBE_CMD="exit 0" "$OPS/recover-stale-tunnel.sh" run >/dev/null 2>&1
grep -q "TUNNEL_RESTART" "$td/alerts.log" 2>/dev/null && [ "$(cfpid)" != "$n1_before" ] \
  && pass "N1: probe on, /ready 200, public 530, cloudflared 11+ s old (gate 10 s) -> run() restarted" \
  || fail "N1 probe on: run() did not restart: $(grep TUNNEL_RECOVER "$td/supervisor.log" | tail -1)"
# --- QA NEW-1 (gate/race.sh): the watch restarts the tunnel while run() sleeps in its RECHECK. run() must not restart
# it a second time (89899da did: its last_restart_at was read before the sleep). State says the last restart was 2 h ago.
cfage_ge 11; : > "$td/alerts.log"
printf 'fail_count=0\nfirst_fail_at=0\nlast_restart_at=%s\n' "$(( $(date +%s) - 7200 ))" > "$td/state"
( sleep 1.5; env "${envs[@]}" "$OPS/recover-stale-tunnel.sh" restart-ready qa_race_watch >/dev/null 2>&1 ) & racer=$!
env "${envs[@]}" RECHECK_SEC=6 PATH_PROBE_CMD="exit 0" "$OPS/recover-stale-tunnel.sh" run >/dev/null 2>&1
wait "$racer"
nr=$(grep -c TUNNEL_RESTART "$td/alerts.log" 2>/dev/null)
[ "$nr" = 1 ] && grep -q "skip ready_200_after_recent_restart" "$td/supervisor.log" \
  && pass "NEW-1: watch restart during run()'s recheck -> run() skips (1 restart, not 2)" \
  || fail "NEW-1 race: $nr restarts; $(grep TUNNEL_RECOVER "$td/supervisor.log" | tail -1)"
lr=$(sed -n 's/^last_restart_at=//p' "$td/state")
[ $(( $(date +%s) - lr )) -lt 60 ] && pass "NEW-1: run() kept the watch's newer last_restart_at in the state file" \
  || fail "NEW-1: state last_restart_at clobbered ($lr)"
kill "$rp" 2>/dev/null; rp=""; rm -f "$td/public_code"

# --- N1: the watch runs tunnel-public-alert.sh only when NAMED_PUBLIC_ALERT=1 (stub OPS dir with a marker alert)
wops="$td/wops"; mkdir -p "$wops"
cp "$OPS/tunnel-ready-watch.sh" "$OPS/tunnel-mode.sh" "$OPS/recover-stale-tunnel.sh" "$wops/"
printf '#!/bin/sh\necho ran >> %s/alert_ran\n' "$td" > "$wops/tunnel-public-alert.sh"; chmod +x "$wops/tunnel-public-alert.sh"
printf 'TUNNEL_MODE=named\nTUNNEL_PUBLIC_URL=https://p22b-selftest.invalid\n' > "$td/tunnel.env"
env "${envs[@]}" OPS="$wops" "$wops/tunnel-ready-watch.sh" once >/dev/null 2>&1
[ ! -f "$td/alert_ran" ] && pass "N1: NAMED_PUBLIC_ALERT unset -> watch does not run the alert script" || fail "N1: alert ran with the key unset"
printf 'NAMED_PUBLIC_ALERT=1\n' >> "$td/tunnel.env"
env "${envs[@]}" OPS="$wops" "$wops/tunnel-ready-watch.sh" once >/dev/null 2>&1
[ -f "$td/alert_ran" ] && pass "N1: NAMED_PUBLIC_ALERT=1 -> watch runs the alert script" || fail "N1: alert not run with the key set"

# --- N1: keys unset -> ensure_forwarder is the 0ad4ead pgrep check (no pidfile). pgrep is stubbed to "no old
# forwarder" so the check fires, and the old forwarder is started on this test's ports (never 7844-7847).
for p in "$td/cf-edge-forward.pid" "$td/cf-edge-forward-p22b.pid"; do
  [ -f "$p" ] && grep -q cf-edge-forward "/proc/$(cat "$p")/cmdline" 2>/dev/null && kill "$(cat "$p")"; rm -f "$p"; done
sleep 1
mkdir -p "$td/pg"; realpgrep=$(command -v pgrep)
printf '#!/bin/sh\nfor a in "$@"; do [ "$a" = cf-edge-forward.py ] && exit 1; done\nexec %s "$@"\n' "$realpgrep" > "$td/pg/pgrep"; chmod +x "$td/pg/pgrep"
printf 'TUNNEL_MODE=named\nTUNNEL_PUBLIC_URL=https://p22b-selftest.invalid\n' > "$td/tunnel.env"
env "${envs[@]}" PATH="$td/pg:$td/bin:$PATH" CF_FWD_PORTS="${OLDP// /,}" "$OPS/supervisor.sh" forwarders
wait_listen $OLDP; oldfwd_unset=$(pgrep -f "$td/fwdbin/cf-edge-forward.py" | head -1)
[ -n "$oldfwd_unset" ] && [ ! -f "$td/cf-edge-forward.pid" ] && ! listening $NEWP && grep -q "edge forwarder not running; starting it" "$td/supervisor.log" \
  && pass "N1: keys unset -> 0ad4ead forwarder check (pgrep, old log line, no pidfile, no p22b forwarder)" || fail "N1: keys-unset forwarder path"
grep -q cf-edge-forward "/proc/$oldfwd_unset/cmdline" 2>/dev/null && kill "$oldfwd_unset"; oldfwd_unset=""; sleep 1

# --- D2: two concurrent ensure runs -> one p22b forwarder, and the pidfile names the one that owns the ports
printf 'TUNNEL_MODE=named\nTUNNEL_PUBLIC_URL=https://p22b-selftest.invalid\nNAMED_CF_EDGE_PORTS=%s\n' "${NEWP// /,}" > "$td/tunnel.env"
env "${envs[@]}" "$OPS/supervisor.sh" forwarders & j1=$!
env "${envs[@]}" "$OPS/supervisor.sh" forwarders & j2=$!
wait "$j1" "$j2"
wait_listen $NEWP
pp=$(cat "$td/cf-edge-forward-p22b.pid" 2>/dev/null)
python3 - "$pp" $NEWP <<'PY' && pass "D2: concurrent starts -> pidfile ($pp) owns all p22b ports" || fail "D2: pidfile $pp does not own $NEWP"
import os, sys
pid, want = sys.argv[1], {int(p) for p in sys.argv[2:]}
ino = {l.split()[9]: int(l.split()[1].split(":")[1], 16) for l in open("/proc/net/tcp").readlines()[1:] if l.split()[3] == "0A"}
own = {ino.get(os.readlink(f"/proc/{pid}/fd/{fd}")[8:-1]) for fd in os.listdir(f"/proc/{pid}/fd") if os.readlink(f"/proc/{pid}/fd/{fd}").startswith("socket:[")}
sys.exit(0 if want <= own else 1)
PY
# a rerun while it is up changes nothing
env "${envs[@]}" "$OPS/supervisor.sh" forwarders
[ "$(cat "$td/cf-edge-forward-p22b.pid")" = "$pp" ] && pass "D2: rerun while up -> no new forwarder, pidfile unchanged" || fail "D2: rerun changed the pidfile"

# --- N6: out-of-range keys are ignored with a log line (no --retries 64; garbled ports -> old ports)
killcf
printf 'TUNNEL_MODE=named\nTUNNEL_PUBLIC_URL=https://p22b-selftest.invalid\nNAMED_CF_EDGE_PORTS=78x4,\nNAMED_CF_RETRIES=64\n' > "$td/tunnel.env"
env "${envs[@]}" "$OPS/recover-stale-tunnel.sh" start
cmd=$(tr '\0' ' ' < /proc/"$(cfpid)"/cmdline)
case "$cmd" in *--retries*) fail "N6: --retries 64 accepted: $cmd" ;; *"127.0.0.1:${OLDP%% *}"*)
  grep -q "NAMED_CF_RETRIES='64' not in 1..5" "$td/supervisor.log" && grep -q "NAMED_CF_EDGE_PORTS='78x4,'" "$td/supervisor.log" \
  && pass "N6: NAMED_CF_RETRIES=64 and NAMED_CF_EDGE_PORTS=78x4, ignored with log lines (old ports, default retries)" \
  || fail "N6: not logged" ;; *) fail "N6: cmd $cmd" ;; esac
killcf

[ "$f" = 0 ] || { echo "--- supervisor.log"; cat "$td/supervisor.log"; }
[ "$f" = 0 ] && { echo "p22b selftest: all passed"; exit 0; } || { echo "p22b selftest: $f failure(s)"; exit 1; }
