#!/usr/bin/env bash
# P2-2 (QA d8683d1, 2026-11-24): fast health loop for the NAMED tunnel, started and kept alive by supervisor.sh.
# QA saw all 4 edge connections drop at once (cloudflared: "no free edge addresses left to resolve to"); the public
# URL answered 530/1033 for 2 min 14 s until the 5-minute supervisor loop restarted it. This loop instead polls
# cloudflared's own readiness endpoint (http://<metrics>/ready: 200 while >= 1 edge connection is registered,
# 503 otherwise; `metrics:` in config.yml) every READY_INTERVAL s (15) and:
#   - /ready not 200 for READY_FAILS (2) polls in a row  -> recover-stale-tunnel.sh restart-ready
#     (same kill/start/wait/log path as every other restart; at most one per READY_MIN_GAP s, 90);
#   - named cloudflared missing                          -> recover-stale-tunnel.sh start (under the tunnel lock)
#   - pidfile differs from the running pid               -> rewrite it.
# Box freezes: if a poll comes more than READY_FREEZE_SEC (60) after the previous one, the failure count resets and the
# loop gives cloudflared one more interval to reconnect by itself (it does, within ~2-16 s, after a resume).
# Quick mode or no `metrics:` in config.yml: no /ready checks (missing-process restarts and pidfile sync still run in
# named mode). Exits when the supervisor whose pid is in $ASTRO/supervisor.pid is gone, so stopping the supervisor
# also stops this loop (within READY_INTERVAL s). Never touches api/worker/db, the edge forwarder, the quick tunnel,
# the OTA tunnel, tunnel.env or server.json. Never prints secrets.
# P2-2b (QA review_p22b_a610de3.md P1-2; live Nov 24-27): PATH-AWARE restarts. A restart issued while the egress path is
# still dark only drops cloudflared into a fresh process that EOFs, hits "no free edge addresses left" and backs off
# (21:52 and 23:08 on Nov 24, 08:50 and 10:08 on Nov 27). Left alone, cloudflared self-heals ~12 s after a short hole.
# When /ready is not 200 and NAMED_PATH_PROBE=1 (tunnel.env), each poll also runs ONE path probe
# (cf-edge-forward-p22b.py probe: at most one CONNECT per region through the egress proxy + a TLS ClientHello; up = the
# edge answered). Then:
#   path down     -> HOLD, never restart; poll every PATH_DOWN_INTERVAL (5) s (<= ~0.4 CONNECT/s to the proxy).
#   path returned -> give cloudflared PATH_GRACE (3) s to reconnect by itself (/ready re-checked right after the probe),
#                    then restart at once (PATH_MIN_GAP 20 s instead of READY_MIN_GAP): a fresh process skips
#                    cloudflared's grown supervisor backoff. Polls every READY_FAST_INTERVAL (1) s in this state
#                    (/ready only; no probe CONNECTs once the path is known to be back).
#   path up (never seen down) or probe error (exit 2) -> the old rule, old 15 s cadence.
# A path that stays "down" longer than PATH_HOLD_MAX (600; QA N7) s falls back to the old rule (a broken probe can't block
# restarts forever). After a box freeze (poll gap > READY_FREEZE_SEC) the path history is dropped and re-probed.
# Without NAMED_PATH_PROBE=1 behaviour is exactly as before.
# Usage: tunnel-ready-watch.sh loop | once | decide <fails> <code> <gap_s> <since_restart_s> [<path> <path_s>] | selftest
set -u
ASTRO=${ASTRO:-/workspace/astro}
OPS=${OPS:-$(cd "$(dirname "$0")" && pwd)}
SLOG=${SLOG:-$ASTRO/supervisor.log}
READY_INTERVAL=${READY_INTERVAL:-15}
READY_FAILS=${READY_FAILS:-2}
READY_MIN_GAP=${READY_MIN_GAP:-90}
READY_FREEZE_SEC=${READY_FREEZE_SEC:-60}
READY_TIMEOUT=${READY_TIMEOUT:-5}
READY_FAST_INTERVAL=${READY_FAST_INTERVAL:-1}
PATH_DOWN_INTERVAL=${PATH_DOWN_INTERVAL:-5}
PATH_GRACE=${PATH_GRACE:-3}
PATH_MIN_GAP=${PATH_MIN_GAP:-20}
PATH_HOLD_MAX=${PATH_HOLD_MAX:-600}   # QA N7: a probe that is wrong about "down" can block restarts 10 min at most
# QA N7: while /ready is 200 the path is known good, so the probe is checked against it (first 200 poll after start,
# then every PROBE_CHECK_SEC; <= 2 CONNECTs each). QA NEW-2 (89899da): when egress dies, cloudflared's open connections
# can keep /ready at 200 for some seconds, so ONE "down" during a 200 proves nothing. A disagreement is only pending:
#   - /ready drops (any non-200 poll) before the re-check -> the probe was right; still trusted;
#   - the probe says "down" again >= PROBE_DISAGREE_SEC (60) s later and /ready stayed 200 all along -> NOT trusted
#     (every "down" counts as unknown, i.e. the old restart rule);
#   - a probe that is not trusted is re-checked every PROBE_BAD_RECHECK_SEC (300) s on a 200 poll; "up" -> trusted.
PROBE_CHECK_SEC=${PROBE_CHECK_SEC:-900}   # QA S-1 (7504ab5): 15 min, was 1 h (<= 2 CONNECTs per check)
PROBE_DISAGREE_SEC=${PROBE_DISAGREE_SEC:-60}
PROBE_BAD_RECHECK_SEC=${PROBE_BAD_RECHECK_SEC:-300}
NAMED_CF_FWD_SCRIPT=${NAMED_CF_FWD_SCRIPT:-/usr/local/bin/cf-edge-forward-p22b.py}
SUPERVISOR_PIDFILE=${SUPERVISOR_PIDFILE:-$ASTRO/supervisor.pid}
WATCH_PIDFILE=${WATCH_PIDFILE:-$ASTRO/tunnel-ready-watch.pid}
RECOVER=${RECOVER:-$OPS/recover-stale-tunnel.sh}
# shellcheck source=tunnel-mode.sh
. "$OPS/tunnel-mode.sh"
log() { echo "$(date -Iseconds) READY_WATCH $*" >> "$SLOG"; }

# QA N6 (497f230): range-check the P2-2b tunables; a bad value falls back to its default with one log line.
CONFIG_NOTES=""
int_in() {  # int_in NAME LO HI DEFAULT
  local n=$1 lo=$2 hi=$3 def=$4 v
  v=${!n:-}
  case "$v" in
    ''|*[!0-9]*) CONFIG_NOTES+="$n='$v' not a number, using $def. "; printf -v "$n" '%s' "$def"; return ;;
  esac
  if [ "$((10#$v))" -lt "$lo" ] || [ "$((10#$v))" -gt "$hi" ]; then
    CONFIG_NOTES+="$n=$v not in $lo..$hi, using $def. "; printf -v "$n" '%s' "$def"
  else
    printf -v "$n" '%s' "$((10#$v))"
  fi
}
int_in READY_FAST_INTERVAL 1 15 1
int_in PATH_DOWN_INTERVAL 1 60 5
int_in PATH_GRACE 0 60 3
int_in PATH_MIN_GAP 0 600 20
int_in PATH_HOLD_MAX 60 3600 600
int_in PROBE_CHECK_SEC 300 86400 900
int_in PROBE_DISAGREE_SEC 2 600 60
int_in PROBE_BAD_RECHECK_SEC 30 3600 300

# Pure decision. Args: consecutive_fails_before_this_poll code gap_since_last_poll_s since_last_restart_s [path path_s]
#   path: na (not probed) | up (never seen down in this episode) | down | returned (seen down, up again); path_s: seconds
#   in that path state.
# Prints "<fails_after> <action>"; action: ok | wait | freeze_grace | restart | gap_hold | path_down | path_wait
decide() {
  local fails=$1 code=$2 gap=$3 since=$4 path=${5:-na} path_s=${6:-0}
  if [ "$code" = 200 ]; then echo "0 ok"; return; fi
  if [ "$gap" -gt "$READY_FREEZE_SEC" ]; then echo "1 freeze_grace"; return; fi
  fails=$((fails + 1))
  case "$path" in
    down)
      # never restart mid-hole; the probe can't block restarts for more than PATH_HOLD_MAX
      if [ "$path_s" -lt "$PATH_HOLD_MAX" ]; then echo "$fails path_down"; return; fi ;;
    returned)
      if [ "$path_s" -lt "$PATH_GRACE" ]; then echo "$fails path_wait"; return; fi
      if [ "$since" -lt "$PATH_MIN_GAP" ]; then echo "$fails gap_hold"; return; fi
      echo "0 restart"; return ;;
  esac
  if [ "$fails" -lt "$READY_FAILS" ]; then echo "$fails wait"; return; fi
  if [ "$since" -lt "$READY_MIN_GAP" ]; then echo "$fails gap_hold"; return; fi
  echo "0 restart"
}

ready_code() {
  local addr=$1 code
  code=$(curl -s -o /dev/null -m "$READY_TIMEOUT" -w '%{http_code}' "http://$addr/ready" 2>/dev/null || true)
  echo "${code:-000}"
}

sync_pidfile() {
  local pid=$1 have tmp
  have=$(cat "$NAMED_TUNNEL_PIDFILE" 2>/dev/null | tr -d '[:space:]')
  [ "$have" = "$pid" ] && return 0
  mkdir -p "$(dirname "$NAMED_TUNNEL_PIDFILE")"
  tmp=$(mktemp "$(dirname "$NAMED_TUNNEL_PIDFILE")/.cloudflared-named.pid.XXXX")
  echo "$pid" > "$tmp" && mv "$tmp" "$NAMED_TUNNEL_PIDFILE"
  log "pidfile ${have:-empty} -> $pid"
}

# P2-2b path probe: exit 0 = egress path to the edge is up, 1 = down, anything else = unknown (probe broken/missing).
# PATH_PROBE_CMD overrides (selftest / rig).
path_probe() {
  if [ -n "${PATH_PROBE_CMD:-}" ]; then
    bash -c "$PATH_PROBE_CMD" >/dev/null 2>&1 9>&-
  elif [ -f "$NAMED_CF_FWD_SCRIPT" ]; then
    timeout 15 nice -n 10 python3 "$NAMED_CF_FWD_SCRIPT" probe >/dev/null 2>&1 9>&-
  else
    return 2
  fi
}

# path state machine across polls: none (ready) -> up | down -> returned
update_path() {
  local now=$1 rc=0
  path_probe || rc=$?
  if [ "$rc" != 0 ] && [ "$rc" != 1 ]; then
    [ "$path_state" = unknown ] || log "path probe error (rc=$rc); old restart rule applies"
    path_state=unknown; path_since=$now
    return 0
  fi
  if [ "$rc" = 0 ]; then
    case "$path_state" in
      down) path_state=returned; path_since=$now; log "egress path back (probe ok) after $((now - down_since))s down" ;;
      returned) ;;
      *) [ "$path_state" = up ] || { path_state=up; path_since=$now; } ;;   # none | unknown -> up
    esac
  else
    if [ "$probe_trust" = bad ]; then
      # QA N7: this probe said "down" while cloudflared had a working path: its "down" can't block restarts
      [ "$path_state" = unknown ] || log "probe says down but is not trusted (it said down while /ready was 200); old restart rule applies"
      path_state=unknown; path_since=$now
      return 0
    fi
    if [ "$path_state" != down ]; then
      down_since=$now
      path_state=down; path_since=$now
      log "egress path down (probe failed); holding restarts until it returns"
    fi
  fi
}

# State across polls (globals): fails last_poll last_restart path_state path_since down_since
fails=0; last_poll=0; last_restart=0; path_state=none; path_since=0; down_since=0; probe_trust=unchecked; trust_checked=0; disagree_at=0

# QA N7 + NEW-2: on a /ready 200 poll, check that the probe agrees ("up"). See PROBE_DISAGREE_SEC above.
check_probe_trust() {
  local now=$1 rc=0 due=0
  if [ "$disagree_at" -gt 0 ]; then due=$((disagree_at + PROBE_DISAGREE_SEC))
  elif [ "$probe_trust" = bad ]; then due=$((trust_checked + PROBE_BAD_RECHECK_SEC))
  elif [ "$trust_checked" -gt 0 ]; then due=$((trust_checked + PROBE_CHECK_SEC)); fi
  [ "$now" -lt "$due" ] && return 0
  trust_checked=$now
  path_probe || rc=$?
  case "$rc" in
    0) [ "$probe_trust" = bad ] && log "probe agrees with /ready 200 again; trusted"
       [ "$disagree_at" -gt 0 ] && log "probe says up now; its earlier 'down' while /ready was 200 is dropped"
       probe_trust=ok; disagree_at=0 ;;
    1) if [ "$probe_trust" = bad ]; then :
       elif [ "$disagree_at" = 0 ]; then
         disagree_at=$now
         log "probe says down while /ready is 200 (1st time): still trusted; re-checking in ${PROBE_DISAGREE_SEC}s (if /ready drops first, the probe was right)"
       else
         log "WARNING probe said DOWN twice $((now - disagree_at))s apart while /ready stayed 200: probe not trusted, old restart rule applies (re-checked every ${PROBE_BAD_RECHECK_SEC}s)"
         probe_trust=bad; disagree_at=0
       fi ;;
    *) ;;
  esac
}
poll() {
  poll_inner
  # P2-4: recorded on every named-mode poll, including "cloudflared missing" and "no metrics" (no early return skips
  # it). QA N1 (497f230): only when NAMED_PUBLIC_ALERT=1 is in tunnel.env; unset = 0ad4ead (no public GET here).
  [ "$(tunnel_mode)" = named ] && [ "${NAMED_PUBLIC_ALERT:-0}" = 1 ] && public_alert
  return 0
}

poll_inner() {
  local now pid addr code gap since out action parg ps
  now=$(date +%s)
  gap=0; [ "$last_poll" -gt 0 ] && gap=$((now - last_poll))
  last_poll=$now
  # tunnel.env is re-read every poll (cutover / rollback need no restart of this loop)
  TUNNEL_MODE=; TUNNEL_PUBLIC_URL=; NAMED_PATH_PROBE=; NAMED_PUBLIC_ALERT=
  # shellcheck disable=SC1090
  [ -f "$TUNNEL_ENV" ] && . "$TUNNEL_ENV"
  TUNNEL_MODE=${TUNNEL_MODE:-quick}
  [ "$(tunnel_mode)" = named ] || { fails=0; path_state=none; return 0; }
  pid=$(cf_verified_pids "$NAMED_CF_PATTERN" "$NAMED_TUNNEL_PIDFILE" | head -1)
  if [ -z "$pid" ]; then
    fails=0
    log "named cloudflared not running; starting it"
    "$RECOVER" start >/dev/null 2>&1 9>&- || log "start exited $?"
    last_restart=$(date +%s)
    return 0
  fi
  sync_pidfile "$pid"
  addr=$(named_metrics_addr)
  [ -n "$addr" ] || return 0
  code=$(ready_code "$addr")
  since=$((now - last_restart))
  parg=na; ps=0
  if [ "$code" = 200 ]; then
    path_state=none
    [ "${NAMED_PATH_PROBE:-0}" = 1 ] && check_probe_trust "$now"
  elif [ "${NAMED_PATH_PROBE:-0}" = 1 ]; then
    if [ "$disagree_at" -gt 0 ]; then   # QA NEW-2: /ready dropped after the probe said down -> the probe was right
      log "/ready=$code $((now - disagree_at))s after the probe said down: the probe was right; still trusted"
      disagree_at=0; trust_checked=0   # QA S-1 (7504ab5): re-check on the next 200 poll, not in PROBE_CHECK_SEC
    fi
    [ "$gap" -gt "$READY_FREEZE_SEC" ] && path_state=none   # box freeze: forget pre-freeze path history
    # once the path is known to be back, don't probe again: just wait out the grace on /ready (1 s polls)
    [ "$path_state" = returned ] || update_path "$(date +%s)"
    if [ "$path_state" = returned ]; then
      code=$(ready_code "$addr")     # the probe took a while: did cloudflared reconnect by itself meanwhile?
      [ "$code" = 200 ] && path_state=none
    fi
    parg=$path_state; ps=$(( $(date +%s) - path_since ))
    [ "$parg" = unknown ] && parg=na
  fi
  out=$(decide "$fails" "$code" "$gap" "$since" "$parg" "$ps")
  fails=${out%% *}; action=${out#* }
  case "$action" in
    ok) ;;
    wait) log "/ready=$code pid=$pid fail $fails/$READY_FAILS" ;;
    freeze_grace) log "/ready=$code pid=$pid after a ${gap}s gap (box freeze?); grace one more poll" ;;
    gap_hold) log "/ready=$code pid=$pid fail $fails; last restart ${since}s ago, holding" ;;
    path_down) [ $((fails % 10)) = 1 ] && log "/ready=$code pid=$pid fail $fails; egress path down ${ps}s, no restart mid-hole" ;;
    path_wait) log "/ready=$code pid=$pid; path back ${ps}s ago, giving cloudflared ${PATH_GRACE}s to reconnect itself" ;;
    restart)
      local why="ready_fail(/ready=$code)"
      [ "$parg" = returned ] && why="path_returned(/ready=$code)"
      if [ "$parg" = returned ]; then log "/ready=$code pid=$pid path_returned; restarting the named tunnel"
      else log "/ready=$code pid=$pid failed >= $READY_FAILS polls in a row; restarting the named tunnel"; fi   # 0ad4ead text
      "$RECOVER" restart-ready "$why" >/dev/null 2>&1 9>&- || log "restart-ready exited $?"
      last_restart=$(date +%s); path_state=none
      log "restarted: pid $(cf_verified_pids "$NAMED_CF_PATTERN" | head -1) /ready=$(ready_code "$addr")"
      ;;
  esac
}

# P2-2b: record TUNNEL_PUBLIC_DOWN when the public URL is non-200 for >30 s.
# Never restarts anything. Disabled in selftest (PUBLIC_ALERT=0) so we don't
# probe the live URL from a unit test.
public_alert() {
  [ "${PUBLIC_ALERT:-1}" = 0 ] && return 0
  [ -x "$OPS/tunnel-public-alert.sh" ] || return 0
  "$OPS/tunnel-public-alert.sh" once >/dev/null 2>&1 9>&- || true
}

supervisor_alive() {
  local sp
  sp=$(cat "$SUPERVISOR_PIDFILE" 2>/dev/null | tr -d '[:space:]')
  [ -n "$sp" ] && kill -0 "$sp" 2>/dev/null
}

loop() {
  # QA NEW-4 / R3-1 (7504ab5): p22b-deploy.sh starts the watch itself right after a supervisor restart, racing the
  # supervisor's ensure_ready_watch. Atomic singleton: hold an flock for the loop's life; a second copy leaves.
  # Every child gets fd 9 closed (9>&-) so cloudflared never inherits the lock.
  exec 9>>"$WATCH_PIDFILE.lock"
  flock -n 9 || { log "another watch holds $WATCH_PIDFILE.lock; exiting pid $$"; exit 0; }
  echo $$ > "$WATCH_PIDFILE"
  log "started pid $$ (interval ${READY_INTERVAL}s, fails ${READY_FAILS}, min gap ${READY_MIN_GAP}s, metrics $(named_metrics_addr || true))"
  [ -n "$CONFIG_NOTES" ] && log "config: $CONFIG_NOTES"
  while supervisor_alive; do
    poll
    case "$path_state" in
      down) sleep "$PATH_DOWN_INTERVAL" 9>&- ;;   # 9>&-: a sleep orphaned by a TERM must not hold the lock (R3-1)
      returned) sleep "$READY_FAST_INTERVAL" 9>&- ;;
      *) sleep "$READY_INTERVAL" 9>&- ;;   # none / up / unknown: the pre-P2-2b cadence
    esac
  done
  log "supervisor gone; exiting pid $$"
  [ "$(cat "$WATCH_PIDFILE" 2>/dev/null)" = "$$" ] && rm -f "$WATCH_PIDFILE"
}

# ---------------------------------------------------------------- selftest (never touches the live tunnel)
selftest() {
  local td f=0 me
  me="$OPS/tunnel-ready-watch.sh"
  td=$(mktemp -d /tmp/ready-watch-test.XXXX)
  pass() { echo "PASS $1"; }
  fail() { echo "FAIL $1"; f=$((f + 1)); }
  # 1. decision table
  local a b c d e g want got
  while read -r a b c d e g want; do
    [ -z "$a" ] && continue
    if [ -n "$want" ]; then
      got=$(READY_FAILS=2 READY_MIN_GAP=90 READY_FREEZE_SEC=60 PATH_GRACE=5 PATH_MIN_GAP=20 PATH_HOLD_MAX=3600 decide "$a" "$b" "$c" "$d" "$e" "$g")
    else
      want=$e; e=; g=
      got=$(READY_FAILS=2 READY_MIN_GAP=90 READY_FREEZE_SEC=60 decide "$a" "$b" "$c" "$d")
    fi
    want=${want/_/ }
    [ "$got" = "$want" ] && pass "decide $a $b $c $d $e $g -> $got" || fail "decide $a $b $c $d $e $g -> $got (want $want)"
  done <<'T'
0 200 15 999 0_ok
1 200 15 999 0_ok
0 503 15 999 1_wait
1 503 15 999 0_restart
1 000 15 999 0_restart
1 503 15 30 2_gap_hold
1 503 300 999 1_freeze_grace
0 503 3600 999 1_freeze_grace
1 503 15 999 na 0 0_restart
5 503 3 999 down 30 6_path_down
1 000 3 999 down 3599 2_path_down
1 503 3 999 down 3600 0_restart
0 503 3 999 returned 2 1_path_wait
0 503 3 999 returned 5 0_restart
0 503 3 10 returned 9 1_gap_hold
0 503 3 20 returned 9 0_restart
0 503 3 999 up 0 1_wait
1 503 3 30 up 0 2_gap_hold
1 503 300 999 down 30 1_freeze_grace
0 200 3 0 down 30 0_ok
T
  # ^ table uses _ for the space in the expected output
  # 2. integration with a fake cloudflared (python; serves /ready from a control file; matches only $td's config path)
  local port
  port=$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')
  mkdir -p "$td/bin" "$td/nt" "$td/repo"
  printf '{"AccountTag":"x","TunnelSecret":"eA==","TunnelID":"00000000-0000-0000-0000-000000000000"}\n' > "$td/nt/credentials.json"
  chmod 600 "$td/nt/credentials.json"
  cat > "$td/nt/config.yml" <<Y
tunnel: 00000000-0000-0000-0000-000000000000
credentials-file: $td/nt/credentials.json
metrics: 127.0.0.1:$port   # selftest
ingress:
  - service: http_status:404
Y
  printf 'TUNNEL_MODE=named\nTUNNEL_PUBLIC_URL=https://ready-watch-selftest.invalid\n' > "$td/tunnel.env"
  echo 200 > "$td/ready_code"
  cat > "$td/bin/cloudflared" <<PY
#!/usr/bin/env python3
import http.server, os, sys, time, datetime
def ready():
    try:
        if open("$td/bad_pid").read().strip() == str(os.getpid()): return 503
    except OSError: pass
    return int(open("$td/ready_code").read().strip() or 503)
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        code = ready() if self.path == "/ready" else 404
        self.send_response(code); self.end_headers(); self.wfile.write(b"{}")
    def log_message(self, *a): pass
print(datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ") + " INF Registered tunnel connection (fake)", flush=True)
http.server.HTTPServer(("127.0.0.1", $port), H).serve_forever()
PY
  chmod +x "$td/bin/cloudflared"
  # curl stub: the fake public URL answers 200; everything else goes to the real curl
  local realcurl; realcurl=$(command -v curl)
  cat > "$td/bin/curl" <<SH
#!/bin/sh
for a in "\$@"; do case "\$a" in *ready-watch-selftest.invalid*) printf 200; exit 0 ;; esac; done
exec $realcurl "\$@"
SH
  chmod +x "$td/bin/curl"
  sleep 300 & local fake_sup=$!
  echo "$fake_sup" > "$td/supervisor.pid"
  local envs=(PATH="$td/bin:$PATH" ASTRO="$td" REPO="$td/repo" OPS="$OPS" TUNNEL_ENV="$td/tunnel.env"
    NAMED_TUNNEL_DIR="$td/nt" NAMED_TUNNEL_CONFIG="$td/nt/config.yml" TUNNEL_LOCK="$td/lock"
    SLOG="$td/supervisor.log" ALERTS="$td/alerts.log" TUNNEL_LOG="$td/tunnel.log" TUNNEL_RECOVER_STATE="$td/state"
    URL_FILE="$td/url" CF_EDGE_PORTS=1 CF_EDGE_FORCE_ALL=1 WAIT_URL_SEC=15 LOCAL_HEALTH_URL=https://ready-watch-selftest.invalid/
    TUNNEL_WATCHDOG_CMD=true TUNNEL_PUBLISH_CMD=true SUPERVISOR_PIDFILE="$td/supervisor.pid" WATCH_PIDFILE="$td/watch.pid"
    READY_INTERVAL=2 READY_FAILS=2 READY_MIN_GAP=3 READY_FREEZE_SEC=60 PUBLIC_ALERT=0)
  local pat="cloudflared tunnel --config $td/nt/config.yml"
  count() { pgrep -f "$pat" | wc -l; }
  pidf() { cat "$td/nt/cloudflared-named.pid" 2>/dev/null; }
  # 2a. missing process -> started under the lock, pidfile written; a stale pidfile is replaced
  echo 1 > "$td/nt/cloudflared-named.pid"
  env "${envs[@]}" "$me" loop & local w=$!
  local i; for i in $(seq 1 20); do [ "$(count)" = 1 ] && [ "$(pidf)" = "$(pgrep -f "$pat" | head -1)" ] && break; sleep 0.5; done
  local p1; p1=$(pgrep -f "$pat" | head -1)
  [ "$(count)" = 1 ] && [ "$(pidf)" = "$p1" ] && pass "missing -> started once, pidfile=$p1" || fail "missing start (count=$(count) pidfile=$(pidf) pid=$p1)"
  # 2b. healthy for 4 polls -> no restart
  sleep 6
  [ "$(pgrep -f "$pat" | head -1)" = "$p1" ] && pass "healthy /ready: no restart" || fail "healthy /ready restarted"
  # 2c. one 503 blip -> no restart
  echo 503 > "$td/ready_code"; sleep 1; echo 200 > "$td/ready_code"; sleep 5
  [ "$(pgrep -f "$pat" | head -1)" = "$p1" ] && pass "single /ready blip: no restart" || fail "single blip restarted"
  # 2d. /ready 503 sustained -> restart after 2 polls; new pid in the pidfile; exactly one process; same-URL alert line
  echo "$p1" > "$td/bad_pid"; local t0; t0=$(date +%s)   # only this process's /ready fails (its replacement is fine)
  for i in $(seq 1 120); do p2=$(pgrep -f "$pat" | head -1); [ -n "$p2" ] && [ "$p2" != "$p1" ] && break; sleep 0.25; done
  for i in $(seq 1 30); do [ "$(pidf)" = "$p2" ] && grep -q TUNNEL_RESTART "$td/alerts.log" 2>/dev/null && break; sleep 0.5; done
  local dt=$(( $(date +%s) - t0 ))
  [ -n "$p2" ] && [ "$p2" != "$p1" ] && [ "$(count)" = 1 ] && [ "$(pidf)" = "$p2" ] \
    && pass "sustained /ready 503 -> restarted in ${dt}s ($p1 -> $p2), 1 process, pidfile=$p2" \
    || fail "sustained 503 (p1=$p1 p2=${p2:-} count=$(count) pidfile=$(pidf))"
  grep -q "TUNNEL_RESTART old=https://ready-watch-selftest.invalid new=https://ready-watch-selftest.invalid reason=ready_fail" "$td/alerts.log" \
    && pass "alert: same URL, reason=ready_fail" || fail "alert line: $(cat "$td/alerts.log" 2>/dev/null)"
  # 2e. kill -> restarted by the watch within a few polls; pidfile follows
  sleep 3; kill "$p2"; t0=$(date +%s)
  for i in $(seq 1 120); do p3=$(pgrep -f "$pat" | head -1); [ -n "$p3" ] && [ "$p3" != "$p2" ] && [ "$(pidf)" = "$p3" ] && break; sleep 0.25; done
  dt=$(( $(date +%s) - t0 ))
  [ -n "$p3" ] && [ "$p3" != "$p2" ] && [ "$(count)" = 1 ] && [ "$(pidf)" = "$p3" ] \
    && pass "killed -> restarted in ${dt}s ($p2 -> $p3), pidfile=$p3" || fail "kill restart (p3=${p3:-} count=$(count) pidfile=$(pidf))"
  # 2f. a concurrent supervisor-style start while the watch runs never makes a second process
  env "${envs[@]}" "$RECOVER" start; env "${envs[@]}" "$RECOVER" start
  [ "$(count)" = 1 ] && pass "concurrent start: still 1 process" || fail "concurrent start made $(count)"
  # 2g. lock held by someone else -> the watch's start waits instead of racing (kill + hold lock 3 s)
  p3=$(pgrep -f "$pat" | head -1)
  ( exec 9>>"$td/lock"; flock 9; kill "$p3"; sleep 3; env "${envs[@]}" HAVE_TUNNEL_LOCK=1 "$RECOVER" start ) &
  local holder=$!
  wait "$holder"; sleep 3
  [ "$(count)" = 1 ] && pass "start under someone else's lock: 1 process" || fail "lock race made $(count)"
  # 2h. supervisor gone -> watch exits
  kill "$fake_sup" 2>/dev/null; wait "$fake_sup" 2>/dev/null
  for i in $(seq 1 10); do kill -0 "$w" 2>/dev/null || break; sleep 0.5; done
  kill -0 "$w" 2>/dev/null && { fail "watch still running after supervisor exit"; kill "$w"; } || pass "watch exits when the supervisor is gone"
  # 2i. no metrics line -> no /ready restarts (only missing-process starts)
  sed -i '/^metrics:/d' "$td/nt/config.yml"
  local p4; p4=$(pgrep -f "$pat" | head -1)
  sleep 300 & fake_sup=$!; echo "$fake_sup" > "$td/supervisor.pid"
  echo 503 > "$td/ready_code"
  env "${envs[@]}" "$me" loop & w=$!
  sleep 5
  [ "$(pgrep -f "$pat" | head -1)" = "$p4" ] && pass "no metrics configured: /ready not used, no restart" || fail "restarted without metrics"
  kill "$fake_sup"; kill "$w" 2>/dev/null; wait "$w" 2>/dev/null
  # 2j. quick mode -> nothing at all
  printf 'TUNNEL_MODE=quick\n' > "$td/tunnel.env"; cf_kill_verified "$pat"
  sleep 300 & fake_sup=$!; echo "$fake_sup" > "$td/supervisor.pid"
  env "${envs[@]}" "$me" loop & w=$!
  sleep 3
  [ "$(count)" = 0 ] && pass "quick mode: named tunnel not started" || fail "quick mode started $(count)"
  kill "$fake_sup"; kill "$w" 2>/dev/null; wait "$w" 2>/dev/null
  # 2k. P2-2b path-aware: /ready 503 while the egress path is down -> NO restart (old rule would restart in ~4 s);
  #     path back -> restart within PATH_GRACE + a poll, logged as path_returned.
  printf 'TUNNEL_MODE=named\nTUNNEL_PUBLIC_URL=https://ready-watch-selftest.invalid\nNAMED_PATH_PROBE=1\n' > "$td/tunnel.env"
  printf 'metrics: 127.0.0.1:%s\n' "$port" >> "$td/nt/config.yml"
  echo 200 > "$td/ready_code"; rm -f "$td/bad_pid"; touch "$td/path_up"   # path up while /ready 200 (trust check)
  sleep 300 & fake_sup=$!; echo "$fake_sup" > "$td/supervisor.pid"
  env "${envs[@]}" "$RECOVER" start
  local p5; for i in $(seq 1 20); do p5=$(pgrep -f "$pat" | head -1); [ -n "$p5" ] && break; sleep 0.5; done
  env "${envs[@]}" READY_FAST_INTERVAL=1 PATH_DOWN_INTERVAL=1 PATH_GRACE=2 PATH_MIN_GAP=3 PATH_PROBE_CMD="test -f $td/path_up" "$me" loop & w=$!
  sleep 2; rm -f "$td/path_up"; echo "$p5" > "$td/bad_pid"
  sleep 10
  [ "$(pgrep -f "$pat" | head -1)" = "$p5" ] && grep -q "egress path down" "$td/supervisor.log" \
    && pass "path down: /ready 503 for 10 s, no restart mid-hole" || fail "restarted mid-hole or no path-down log"
  touch "$td/path_up"; t0=$(date +%s); local p6=""
  for i in $(seq 1 60); do p6=$(pgrep -f "$pat" | head -1); [ -n "$p6" ] && [ "$p6" != "$p5" ] && break; sleep 0.25; done
  dt=$(( $(date +%s) - t0 ))
  [ -n "$p6" ] && [ "$p6" != "$p5" ] && [ "$dt" -le 8 ] && grep -q "path_returned" "$td/supervisor.log" \
    && pass "path back -> restarted in ${dt}s (path_returned)" || fail "path back: p6=${p6:-} dt=${dt}s"
  kill "$w" 2>/dev/null; wait "$w" 2>/dev/null
  # 2l. probe broken (exit 3) -> "unknown": the old rule still restarts (a broken probe never blocks recovery)
  local p7; p7=$(pgrep -f "$pat" | head -1); echo "$p7" > "$td/bad_pid"; sleep 3   # let the restart min-gap pass
  env "${envs[@]}" PATH_PROBE_CMD="exit 3" "$me" loop & w=$!
  local p8=""; for i in $(seq 1 60); do p8=$(pgrep -f "$pat" | head -1); [ -n "$p8" ] && [ "$p8" != "$p7" ] && break; sleep 0.25; done
  [ -n "$p8" ] && [ "$p8" != "$p7" ] && grep -q "path probe error" "$td/supervisor.log" \
    && pass "probe error -> old rule restarted ($p7 -> $p8)" || fail "probe error blocked the restart (p8=${p8:-})"
  kill "$w" 2>/dev/null; wait "$w" 2>/dev/null
  # 2m. QA N7 + NEW-2: the probe says "down" twice >= PROBE_DISAGREE_SEC apart while /ready stays 200 -> not trusted,
  #     the old rule restarts
  local p9 p10=""; p9=$(pgrep -f "$pat" | head -1); rm -f "$td/bad_pid"; echo 200 > "$td/ready_code"; sleep 4
  env "${envs[@]}" PROBE_DISAGREE_SEC=3 PATH_PROBE_CMD="exit 1" "$me" loop & w=$!
  sleep 8; echo "$p9" > "$td/bad_pid"
  for i in $(seq 1 60); do p10=$(pgrep -f "$pat" | head -1); [ -n "$p10" ] && [ "$p10" != "$p9" ] && break; sleep 0.25; done
  [ -n "$p10" ] && [ "$p10" != "$p9" ] && grep -q "probe said DOWN twice" "$td/supervisor.log" \
    && pass "N7: a probe that says down twice while /ready stays 200 is not trusted -> old rule restarted" || fail "N7: p10=${p10:-}"
  kill "$w" 2>/dev/null; wait "$w" 2>/dev/null
  # 2o. QA NEW-2 (watchloop/scenario.sh PRE=0 LAG=12): the path is already dark at watch start and /ready only drops a
  #     few s later. The one "down" during that 200 must NOT distrust the probe: no restart mid-hole, path_returned after.
  local q1 q2=""; sleep 3; q1=$(pgrep -f "$pat" | head -1); rm -f "$td/bad_pid" "$td/path_up"; echo 200 > "$td/ready_code"
  : > "$td/supervisor.log"
  env "${envs[@]}" PROBE_DISAGREE_SEC=10 READY_FAST_INTERVAL=1 PATH_DOWN_INTERVAL=1 PATH_GRACE=2 PATH_MIN_GAP=3 \
    PATH_PROBE_CMD="test -f $td/path_up" "$me" loop & w=$!
  sleep 4; echo "$q1" > "$td/bad_pid"   # /ready drops 4 s after the probe first said down (inside the 10 s window)
  sleep 14
  [ "$(pgrep -f "$pat" | head -1)" = "$q1" ] && grep -q "the probe was right" "$td/supervisor.log" \
    && ! grep -q "not trusted" "$td/supervisor.log" \
    && pass "NEW-2: one early 'down' while /ready still 200 keeps the probe trusted; no restart mid-hole" \
    || fail "NEW-2: restarted mid-hole or probe distrusted: $(grep -c 'not trusted' "$td/supervisor.log") untrusted lines"
  touch "$td/path_up"; t0=$(date +%s)
  for i in $(seq 1 60); do q2=$(pgrep -f "$pat" | head -1); [ -n "$q2" ] && [ "$q2" != "$q1" ] && break; sleep 0.25; done
  dt=$(( $(date +%s) - t0 ))
  [ -n "$q2" ] && [ "$q2" != "$q1" ] && [ "$dt" -le 8 ] && grep -q "path_returned" "$td/supervisor.log" \
    && pass "NEW-2: path back -> restarted in ${dt}s (path_returned)" || fail "NEW-2 path back: q2=${q2:-} dt=${dt}s"
  kill "$w" 2>/dev/null; wait "$w" 2>/dev/null
  # 2p. QA NEW-4: a second loop started while one runs (deploy's direct start vs ensure_ready_watch) exits at once
  env "${envs[@]}" PATH_PROBE_CMD="exit 2" "$me" loop & w=$!
  for i in $(seq 1 20); do [ "$(cat "$td/watch.pid" 2>/dev/null)" = "$w" ] && break; sleep 0.25; done
  env "${envs[@]}" PATH_PROBE_CMD="exit 2" "$me" loop & local w2=$!
  for i in $(seq 1 20); do kill -0 "$w2" 2>/dev/null || break; sleep 0.25; done
  ! kill -0 "$w2" 2>/dev/null && [ "$(cat "$td/watch.pid" 2>/dev/null)" = "$w" ] && grep -q "another watch holds" "$td/supervisor.log" \
    && pass "NEW-4/R3-1: a second watch exits (lock held by the first); pidfile kept" \
    || { fail "NEW-4: second watch still running or pidfile changed"; kill "$w2" 2>/dev/null; }
  local cfp lk=no; cfp=$(pgrep -f "$pat" | head -1)   # started by the 2o watch's restart-ready
  ls -l "/proc/$cfp/fd" 2>/dev/null | grep -q "watch.pid.lock" && lk=yes
  [ -n "$cfp" ] && [ "$lk" = no ] && pass "R3-1: cloudflared $cfp (started by a watch) does not hold the watch lock" || fail "R3-1: cloudflared ${cfp:-none} holds the lock ($lk)"
  kill "$w" 2>/dev/null; wait "$w" "$w2" 2>/dev/null
  : > "$td/supervisor.log"; env "${envs[@]}" PATH_PROBE_CMD="exit 2" "$me" loop & w=$!
  for i in $(seq 1 20); do grep -q "started pid $w" "$td/supervisor.log" && break; sleep 0.25; done
  grep -q "started pid $w" "$td/supervisor.log" && pass "R3-1: a watch started right after a TERM gets the lock (no orphan holds it)" || fail "R3-1: lock still held after TERM: $(cat "$td/supervisor.log")"
  kill "$w" 2>/dev/null; wait "$w" 2>/dev/null
  # 2n. QA N6: out-of-range tunables fall back to defaults with one config log line
  local cfg; cfg=$(env "${envs[@]}" PATH_HOLD_MAX=99999 PATH_GRACE=abc "$me" config 2>/dev/null)
  case "$cfg" in "600 3 "*PATH_GRACE*PATH_HOLD_MAX*|"600 3 "*PATH_HOLD_MAX*PATH_GRACE*) pass "N6: PATH_HOLD_MAX=99999 / PATH_GRACE=abc -> defaults 600 / 3, noted" ;; *) fail "N6 config: $cfg" ;; esac
  kill "$fake_sup"
  cf_kill_verified "$pat"
  grep -c READY_WATCH "$td/supervisor.log" | sed 's/^/info: READY_WATCH log lines: /'
  [ -n "${SELFTEST_KEEP_LOG:-}" ] && cp "$td/supervisor.log" "$SELFTEST_KEEP_LOG"
  local busy q   # a restart-ready child of a killed loop may still be writing into $td: let it finish first
  for i in $(seq 1 360); do   # up to 180 s: it may be waiting on the tunnel lock (flock -w 120)
    busy=0; for q in $(pgrep -f "recover-stale-tunnel.sh|$td/"); do grep -qa "$td" "/proc/$q/environ" "/proc/$q/cmdline" 2>/dev/null && busy=1; done
    [ "$busy" = 0 ] && break; sleep 0.5
  done
  rm -rf "$td"
  [ "$f" = 0 ] && { echo "selftest: all passed"; return 0; } || { echo "selftest: $f failure(s)"; return 1; }
}

case "${1:-loop}" in
  loop) loop ;;
  once) poll ;;
  decide) shift; decide "$@" ;;
  config) echo "$PATH_HOLD_MAX $PATH_GRACE $CONFIG_NOTES" ;;   # effective P2-2b tunables (selftest / manual check)
  selftest) selftest ;;
  *) echo "usage: $0 loop|once|decide <fails> <code> <gap_s> <since_restart_s>|selftest" >&2; exit 2 ;;
esac
