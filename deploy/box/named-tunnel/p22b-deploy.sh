#!/usr/bin/env bash
# P2-2b deploy / rollback, one tested command per step (QA review_p22b_497f230.md D1-D6, N7).
# Every step is idempotent (a rerun of cutover / rollback-fast / rollback-full changes nothing; QA NEW-6) and stops
# (non-zero exit) at the first thing that is not as expected.
# NOTHING here uses pkill: every kill goes through a pidfile whose process command line is checked first.
#
#   p22b-deploy.sh backup             0. save the live files (and which were absent) + tunnel.env + recover state
#   p22b-deploy.sh install            1. stage the new files next to the live ones, then mv each (atomic rename)
#                                        + install cf-edge-forward-p22b.py into $FWD_BIN_DIR
#   p22b-deploy.sh probe-gate         2a. HARD GATE: one probe through the egress proxy must print
#                                        "up ... first_byte=0x16" (TLS handshake) or 0x15 (TLS alert)
#   p22b-deploy.sh fwd-start          2b. start the p22b forwarder via the supervisor's own ensure code (pidfile
#                                        written only after that pid owns all its ports); no-op if already up
#   p22b-deploy.sh restart-supervisor 3. REFUSES while a test-leftover sweep runs (QA NEW-4); checked kill of
#                                        supervisor + watch, start-supervisor.sh with SKIP_SWEEP=1 (no second sweep),
#                                        then start the new watch at once (no wait behind a sweep) and check its
#                                        "READY_WATCH started" line. Keys still off: new code == 0ad4ead behaviour.
#                                        Crashed-test leftovers are then not swept until the next supervisor start.
#   p22b-deploy.sh cutover            4. back to back (QA NEW-3: no window where a restart cuts over ungated):
#                                        gates (probe up, /ready 200, new watch + p22b forwarder up), THEN set the 4
#                                        keys in tunnel.env (replace-or-add, temp file + mv), THEN at once ONE
#                                        restart-ready onto the p22b ports with --retries 2, then smoke.
#                                        No-op ("already cut over") when cloudflared already runs that way. If the
#                                        restart fails, the keys are turned back OFF before it stops (QA R3-2).
#   (env-on is no longer a step of its own: it is part of cutover.)
#   p22b-deploy.sh smoke              6. read-only checks
#   p22b-deploy.sh rollback-fast      keys out of tunnel.env, one restart-ready back to 7844-7847 (skipped if it already
#                                     runs there), checked kill of the p22b forwarder
#   p22b-deploy.sh rollback-full      rollback-fast + restore every script from the backup (absent ones removed),
#                                     remove the installed forwarder, its logs/pidfile, the alert state, then
#                                     restart-supervisor; verifies sha256 of every restored file against the backup,
#                                     (the restored 0ad4ead supervisor has no SKIP_SWEEP: it RUNS the live
#                                     test-leftover sweep, up to ~900 s; never two at once, sweep_guard runs first),
#                                     then RETIRES the backup pointer (p22b-backup.path -> .used-<ts>; QA NEW-5) so a
#                                     later deploy takes a fresh backup. A rerun says "already rolled back".
# Install target (QA NEW-7): LIVE_OPS is the live git checkout ($A/repo/deploy/box), because start-supervisor.sh,
#   supervisor.sh and the watch run from there. Files are staged in a same-filesystem temp dir and renamed in, so a
#   running bash keeps reading its old inode. The checkout shows them as modified/untracked until rollback-full:
#   do NOT git pull / reset / checkout in $A/repo between install and rollback-full (backup records HEAD + status;
#   smoke warns if HEAD moved). Nothing on the box pulls that checkout automatically.
# Env (tests point these at temp dirs): ASTRO LIVE_OPS SRC_OPS FWD_BIN_DIR TUNNEL_ENV P22B_PORTS START_SUPERVISOR_CMD
#   START_WATCH_CMD READY_WATCH_WAIT (s, default 120) PROBE_OK_RE SWEEP_MATCH (default "testclean.py sweep")
#   SWEEP_WAIT (s to wait for a running sweep before refusing, default 0)
set -u
A=${ASTRO:-/workspace/astro}
L=${LIVE_OPS:-$A/repo/deploy/box}
W=${SRC_OPS:-$(cd "$(dirname "$0")/.." && pwd)}
BIN=${FWD_BIN_DIR:-/usr/local/bin}
ENVF=${TUNNEL_ENV:-$A/tunnel.env}
SLOG=${SLOG:-$A/supervisor.log}
PORTS=${P22B_PORTS:-7854,7855,7856,7857}
START_SUPERVISOR=${START_SUPERVISOR_CMD:-$L/start-supervisor.sh}
READY_WATCH_WAIT=${READY_WATCH_WAIT:-120}
START_WATCH_CMD=${START_WATCH_CMD:-$L/tunnel-ready-watch.sh}
SWEEP_MATCH=${SWEEP_MATCH:-testclean.py sweep}
SWEEP_WAIT=${SWEEP_WAIT:-0}
PROBE_OK_RE=${PROBE_OK_RE:-'^up .* first_byte=0x1[56]$'}
PTR=$A/named-tunnel/p22b-backup.path
FILES="supervisor.sh tunnel-ready-watch.sh recover-stale-tunnel.sh tunnel-mode.sh tunnel-public-alert.sh cf-edge-forward-p22b.py"
KEYS="NAMED_CF_EDGE_PORTS NAMED_CF_RETRIES NAMED_PATH_PROBE NAMED_PUBLIC_ALERT"
FWD_PIDF=$A/cf-edge-forward-p22b.pid

say() { echo "p22b-deploy: $*"; }
die() { echo "p22b-deploy: STOP: $*" >&2; exit 1; }
bak() { [ -f "$PTR" ] && [ -d "$(cat "$PTR")" ] || die "no backup (run: backup)"; cat "$PTR"; }
as_root() { if "$@" 2>/dev/null; then return 0; fi; sudo -n "$@"; }

cmdline_has() { [ -n "$1" ] && tr '\0' ' ' 2>/dev/null < "/proc/$1/cmdline" | grep -qF -- "$2"; }
pid_of() { tr -cd '0-9' 2>/dev/null < "$1" | head -c 12; }

# kill_checked PIDFILE CMDLINE_SUBSTR LABEL: signal only if the pid's command line contains the substring;
# TERM, wait <=5 s, re-check, KILL, verify gone.
kill_checked() {
  local pidf=$1 want=$2 label=$3 pid i
  pid=$(pid_of "$pidf")
  [ -n "$pid" ] || { say "$label: no pid in $pidf"; return 0; }
  cmdline_has "$pid" "$want" || { say "$label: pid $pid is not '$want' (stale pidfile); not killing"; return 0; }
  kill "$pid" 2>/dev/null
  for i in $(seq 1 50); do cmdline_has "$pid" "$want" || { say "$label: pid $pid stopped"; return 0; }; sleep 0.1; done
  cmdline_has "$pid" "$want" && kill -9 "$pid" 2>/dev/null
  sleep 0.5
  cmdline_has "$pid" "$want" && die "$label: pid $pid still alive after SIGKILL"
  say "$label: pid $pid needed SIGKILL"
}

ports_owned_by() {  # PID PORT...
  python3 - "$@" <<'PY'
import os, sys
pid, want = sys.argv[1], {int(p) for p in sys.argv[2:]}
ino = {l.split()[9]: int(l.split()[1].split(":")[1], 16) for l in open("/proc/net/tcp").readlines()[1:] if l.split()[3] == "0A"}
own = set()
try:
    for fd in os.listdir(f"/proc/{pid}/fd"):
        try:
            t = os.readlink(f"/proc/{pid}/fd/{fd}")
        except OSError:
            continue
        if t.startswith("socket:[") and t[8:-1] in ino:
            own.add(ino[t[8:-1]])
except OSError:
    sys.exit(1)
sys.exit(0 if want <= own else 1)
PY
}
fwd_up() { local p; p=$(pid_of "$FWD_PIDF"); cmdline_has "$p" cf-edge-forward-p22b.py && ports_owned_by "$p" ${PORTS//,/ }; }

atomic_copy() {  # SRC DST: same-directory temp + mv (readers keep the old inode)
  local tmp; tmp=$(mktemp "$(dirname "$2")/.p22b.XXXXXX") || return 1
  cp -p "$1" "$tmp" && mv -f "$tmp" "$2" || { rm -f "$tmp"; return 1; }
}
install_bin() {  # SRC -> $BIN/name, atomic, sudo only if needed
  local dst=$BIN/$(basename "$1")
  cmp -s "$1" "$dst" && return 0
  if [ -w "$BIN" ]; then install -m 755 "$1" "$dst.p22b-new" && mv -f "$dst.p22b-new" "$dst"
  else sudo -n install -m 755 "$1" "$dst.p22b-new" && sudo -n mv -f "$dst.p22b-new" "$dst"; fi
}

env_set() {  # rewrite tunnel.env with the keys removed (off) or replaced/added (on); temp file + mv; idempotent
  local mode=$1 tmp k
  tmp=$(mktemp "$(dirname "$ENVF")/.tunnel.env.XXXXXX") || die "mktemp"
  local re; re="^($(echo $KEYS | tr ' ' '|'))="
  grep -Ev "$re" "$ENVF" > "$tmp" || true
  if [ "$mode" = on ]; then
    printf 'NAMED_CF_EDGE_PORTS=%s\nNAMED_CF_RETRIES=2\nNAMED_PATH_PROBE=1\nNAMED_PUBLIC_ALERT=1\n' "$PORTS" >> "$tmp"
  fi
  chmod --reference="$ENVF" "$tmp" 2>/dev/null
  mv -f "$tmp" "$ENVF"
}

metrics_addr() { (TUNNEL_ENV=$ENVF; . "$L/tunnel-mode.sh"; named_metrics_addr) 2>/dev/null; }
ready_code() { local a; a=$(metrics_addr); [ -n "$a" ] || { echo 000; return; }; curl -s -o /dev/null -m 5 -w '%{http_code}' "http://$a/ready" 2>/dev/null || echo 000; }
watch_started_count() { local n; n=$(grep -c 'READY_WATCH started pid' "$SLOG" 2>/dev/null); echo "${n:-0}"; }

# QA NEW-5: an existing backup is reused only while every live file is still either the backed-up one or the new one
backup_still_valid() {
  local b=$1 state f want cur
  while read -r state f want; do
    case "$f" in BIN/*|named-tunnel/*) continue ;; esac
    if [ -e "$L/$f" ]; then cur=$(sha256sum < "$L/$f" | cut -c1-64); else cur=absent; fi
    [ "$state" = present ] && [ "$cur" = "$want" ] && continue
    [ "$state" = absent ] && [ "$cur" = absent ] && continue
    [ -e "$W/$f" ] && [ "$cur" = "$(sha256sum < "$W/$f" | cut -c1-64)" ] && continue
    say "live $f matches neither the backup nor the new source"; return 1
  done < "$b/manifest"
}

do_backup() {
  if [ -f "$PTR" ] && [ -d "$(cat "$PTR")" ]; then
    backup_still_valid "$(cat "$PTR")" || die "backup $(cat "$PTR") is stale (live files changed since). Move $PTR aside and rerun backup."
    say "backup exists: $(cat "$PTR") (kept; it is the pre-deploy state)"; return 0
  fi
  local b f; b=$A/named-tunnel/p22b-rollback-$(date -u +%Y%m%dT%H%M%SZ)
  mkdir -p "$b/files" || die "mkdir $b"
  : > "$b/manifest"
  for f in $FILES; do
    if [ -e "$L/$f" ]; then cp -a "$L/$f" "$b/files/$f" && echo "present $f $(sha256sum < "$L/$f" | cut -c1-64)" >> "$b/manifest"
    else echo "absent $f" >> "$b/manifest"; fi
  done
  for f in named-tunnel/qa/p22b-selftest.sh named-tunnel/qa/p22b-rig; do [ -e "$L/$f" ] || echo "absent $f" >> "$b/manifest"; done
  [ -e "$BIN/cf-edge-forward-p22b.py" ] && echo "present BIN/cf-edge-forward-p22b.py" >> "$b/manifest" || echo "absent BIN/cf-edge-forward-p22b.py" >> "$b/manifest"
  cp -a "$ENVF" "$b/tunnel.env" || die "copy tunnel.env"
  [ -f "$A/tunnel_recover.state" ] && cp -a "$A/tunnel_recover.state" "$b/"
  [ -f "$A/tunnel_public_down.state" ] && cp -a "$A/tunnel_public_down.state" "$b/"
  sha256sum "$BIN/cf-edge-forward.py" > "$b/old-forwarder.sha256" 2>/dev/null
  ps -eo pid,lstart,args | grep -E 'cloudflared|cf-edge-forward|supervisor.sh|tunnel-ready-watch' | grep -v grep > "$b/pids.txt"
  git -C "$L" rev-parse HEAD > "$b/git-head" 2>/dev/null; git -C "$L" status --porcelain > "$b/git-status" 2>/dev/null
  mkdir -p "$(dirname "$PTR")"; echo "$b" > "$PTR"
  say "backup: $b"; cat "$b/manifest"
}

do_install() {
  bak >/dev/null
  local st=$L/.p22b-new f
  rm -rf "$st"; mkdir -p "$st" || die "mkdir $st"
  for f in $FILES; do cp -p "$W/$f" "$st/$f" || die "stage $f"; done
  for f in $FILES; do mv -f "$st/$f" "$L/$f" || die "mv $f"; done   # rename within one filesystem: atomic
  rmdir "$st"
  for f in $FILES; do cmp -s "$W/$f" "$L/$f" || die "$f differs after install"; done
  install_bin "$L/cf-edge-forward-p22b.py" || die "install $BIN/cf-edge-forward-p22b.py failed (sudo?)"
  cmp -s "$L/cf-edge-forward-p22b.py" "$BIN/cf-edge-forward-p22b.py" || die "installed forwarder differs"
  say "installed: $FILES (+ $BIN/cf-edge-forward-p22b.py)"
}

do_probe_gate() {
  local out rc=0
  out=$(timeout 20 python3 "$BIN/cf-edge-forward-p22b.py" probe 2>&1) || rc=$?
  say "probe: rc=$rc $out"
  [ "$rc" = 0 ] && printf '%s\n' "$out" | grep -Eq "$PROBE_OK_RE" || die "probe gate failed: the edge did not answer the probe's ClientHello (expected 'up ... first_byte=0x16|0x15'). Do not continue: with NAMED_PATH_PROBE=1 a probe that is wrong about 'down' holds restarts."
  say "probe gate: OK"
}

do_fwd_start() {
  fwd_up && { say "p22b forwarder already up (pid $(pid_of "$FWD_PIDF"), ports $PORTS)"; return 0; }
  local tmp; tmp=$(mktemp) || die mktemp
  # the supervisor's own ensure code, fed tunnel.env + the keys (the live tunnel.env is not touched here)
  { cat "$ENVF"; printf 'NAMED_CF_EDGE_PORTS=%s\n' "$PORTS"; } > "$tmp"
  ASTRO=$A TUNNEL_ENV=$tmp FWD_BIN_DIR=$BIN SLOG=$SLOG "$L/supervisor.sh" forwarders
  rm -f "$tmp"
  fwd_up || die "p22b forwarder not up on $PORTS (see $A/cf-edge-forward-p22b.stdout.log)"
  say "p22b forwarder up: pid $(pid_of "$FWD_PIDF") owns $PORTS"
}

# QA NEW-4: the supervisor runs `timeout 900 python3 testclean.py sweep` in the foreground with no trap. Killing it
# mid-sweep orphans that sweep, and the new supervisor would start a second one (two concurrent sweeps on the live API).
sweep_pids() {
  local d c
  for d in /proc/[0-9]*; do
    [ "${d#/proc/}" = "$$" ] && continue
    c=$(tr '\0' ' ' 2>/dev/null < "$d/cmdline") || continue
    case "$c" in *"$SWEEP_MATCH"*) echo "${d#/proc/}" ;; esac
  done
}
sweep_guard() {
  local sw t0
  sw=$(sweep_pids)
  if [ -n "$sw" ] && [ "$SWEEP_WAIT" -gt 0 ] 2>/dev/null; then
    say "a test-leftover sweep is running (pid $(echo $sw)); waiting up to ${SWEEP_WAIT}s for it to finish"
    t0=$(date +%s)
    while [ -n "$sw" ] && [ $(( $(date +%s) - t0 )) -lt "$SWEEP_WAIT" ]; do sleep 2; sw=$(sweep_pids); done
  fi
  [ -z "$sw" ] || die "a test-leftover sweep is running (pid $(echo $sw)). Restarting the supervisor now would orphan it and start a second one. Nothing was changed; rerun when it has finished (or with SWEEP_WAIT=900)."
}

do_restart_supervisor() {
  local n0 t0 i sp wp
  sweep_guard
  n0=$(watch_started_count)
  kill_checked "$A/supervisor.pid" "supervisor.sh loop" supervisor
  kill_checked "$A/tunnel-ready-watch.pid" "tunnel-ready-watch.sh loop" tunnel-ready-watch
  for i in 1 2; do
    SKIP_SWEEP=1 "$START_SUPERVISOR" || say "start-supervisor exited $?"   # QA NEW-4: no second sweep on a deploy restart
    sleep 2
    sp=$(pid_of "$A/supervisor.pid")
    cmdline_has "$sp" "supervisor.sh loop" && break
    say "supervisor not running after start attempt $i"
    [ "$i" = 2 ] && die "supervisor did not start: NO supervisor and NO watch are running now; run $START_SUPERVISOR by hand"
  done
  # QA NEW-4: start the new watch now instead of waiting for the supervisor's ensure_ready_watch (which runs after the
  # sweep, up to 900 s later). ensure_ready_watch then finds it alive via the pidfile; the watch itself exits if the
  # pidfile already names another live watch, so there is never a second one.
  wp=$(pid_of "$A/tunnel-ready-watch.pid")
  if cmdline_has "$wp" "tunnel-ready-watch.sh loop"; then say "watch already started by the supervisor: pid $wp"
  else TZ=UTC ASTRO=$A setsid nohup "$START_WATCH_CMD" loop >/dev/null 2>&1 < /dev/null &
  fi
  say "supervisor pid $sp; waiting up to ${READY_WATCH_WAIT}s for a new 'READY_WATCH started'"
  t0=$(date +%s)
  while [ "$(watch_started_count)" -le "$n0" ]; do
    [ $(( $(date +%s) - t0 )) -ge "$READY_WATCH_WAIT" ] && die "no new READY_WATCH started line after ${READY_WATCH_WAIT}s"
    cmdline_has "$sp" "supervisor.sh loop" || die "supervisor pid $sp died before the watch started"
    sleep 1
  done
  say "new watch up after $(( $(date +%s) - t0 ))s: $(grep 'READY_WATCH started pid' "$SLOG" | tail -1)"
}

cf_now_pid() { (TUNNEL_ENV=$ENVF; . "$L/tunnel-mode.sh"; cf_verified_pids "$NAMED_CF_PATTERN" "$NAMED_TUNNEL_PIDFILE" | head -1); }
cf_now_cmd() { local p; p=$(cf_now_pid); [ -n "$p" ] && tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null; }
cmd_is_p22b() {  # every p22b port + --retries 2 + no --no-prechecks
  local c=$1 p
  for p in ${PORTS//,/ }; do case "$c" in *"--edge 127.0.0.1:$p "*|*"--edge 127.0.0.1:$p") ;; *) return 1 ;; esac; done
  case "$c" in *"--retries 2"*) ;; *) return 1 ;; esac
  case "$c" in *no-prechecks*) return 1 ;; esac
}
cmd_is_old() {   # none of the p22b ports, no --retries
  local c=$1 p
  for p in ${PORTS//,/ }; do case "$c" in *"127.0.0.1:$p"*) return 1 ;; esac; done
  case "$c" in *"--retries"*) return 1 ;; esac
}
keys_on() { grep -q '^NAMED_PATH_PROBE=1$' "$ENVF" && grep -q "^NAMED_CF_EDGE_PORTS=$PORTS\$" "$ENVF"; }

do_cutover() {
  local cmd; cmd=$(cf_now_cmd)
  if keys_on && [ -n "$cmd" ] && cmd_is_p22b "$cmd"; then   # QA NEW-6: rerun = no restart
    say "already cut over (cloudflared pid $(cf_now_pid) runs on $PORTS with --retries 2); no restart"
    do_smoke; return
  fi
  bak >/dev/null
  # 1. every gate BEFORE the keys go in (QA NEW-3)
  do_probe_gate
  [ "$(ready_code)" = 200 ] || die "/ready is not 200 right now; nothing changed (retry when it is)"
  fwd_up || die "p22b forwarder not up (run: fwd-start); nothing changed"
  local wp; wp=$(pid_of "$A/tunnel-ready-watch.pid")
  cmdline_has "$wp" "tunnel-ready-watch.sh loop" || die "no ready-watch running (run: restart-supervisor); nothing changed"
  # 2. keys on, 3. at once the one restart (back to back: no window for an ungated restart in between)
  env_set on
  say "tunnel.env: $(grep -E '^NAMED_' "$ENVF" | tr '\n' ' ')"
  local rc=0
  "$L/recover-stale-tunnel.sh" restart-ready p22b_deploy || rc=$?
  if [ "$rc" != 0 ]; then   # QA R3-2: never leave the keys on after a failed cutover (a later restart would cut over ungated)
    env_set off
    cmd=$(cf_now_cmd)
    case "$cmd" in *"127.0.0.1:${PORTS%%,*}"*) die "restart-ready exited $rc; keys turned back OFF, but cloudflared now runs on the p22b ports: run rollback-fast" ;; esac
    die "restart-ready exited $rc; keys turned back OFF (tunnel.env as before cutover, cloudflared on the old ports). Check /ready, then rerun cutover"
  fi
  do_smoke
}

do_smoke() {
  local cpid cmd ok=1 p
  cpid=$(cf_now_pid)
  cmd=$(tr '\0' ' ' < "/proc/$cpid/cmdline" 2>/dev/null)
  say "named cloudflared pid ${cpid:-none}: ${cmd:-?}"
  for p in ${PORTS//,/ }; do case "$cmd" in *"--edge 127.0.0.1:$p"*) ;; *) ok=0; say "  missing --edge 127.0.0.1:$p" ;; esac; done
  case "$cmd" in *"--retries 2"*) ;; *) ok=0; say "  missing --retries 2" ;; esac
  case "$cmd" in *no-prechecks*) ok=0; say "  still has --no-prechecks" ;; esac
  fwd_up && say "p22b forwarder pid $(pid_of "$FWD_PIDF") owns $PORTS" || { ok=0; say "  p22b forwarder pidfile/ports mismatch"; }
  say "/ready=$(ready_code)"
  local b; b=$(bak 2>/dev/null) && [ -f "$b/old-forwarder.sha256" ] && { sha256sum -c --quiet "$b/old-forwarder.sha256" && say "old forwarder unchanged" || { ok=0; say "  old forwarder CHANGED"; }; }
  [ -f "$b/git-head" ] && [ "$(git -C "$L" rev-parse HEAD 2>/dev/null)" != "$(cat "$b/git-head")" ] \
    && say "WARNING: $L HEAD moved since the backup (someone pulled/reset the live checkout?)"
  [ "$ok" = 1 ] && say "smoke: OK" || die "smoke: see above"
}

do_rollback_fast() {
  env_set off
  say "tunnel.env keys removed"
  local b; b=$(bak 2>/dev/null) && { cmp -s "$b/tunnel.env" "$ENVF" && say "tunnel.env == backup" || say "note: tunnel.env differs from the backup in non-P2-2b lines (left as is)"; }
  local cmd; cmd=$(cf_now_cmd)
  if [ -z "$cmd" ]; then say "no named cloudflared running (the watch/supervisor start it on the old ports)"
  elif cmd_is_old "$cmd"; then say "already rolled back: cloudflared pid $(cf_now_pid) runs on the old ports; no restart"   # QA NEW-6
  else "$L/recover-stale-tunnel.sh" restart-ready p22b_rollback || say "restart-ready exited $?"
  fi
  kill_checked "$FWD_PIDF" cf-edge-forward-p22b.py p22b-forwarder
  rm -f "$FWD_PIDF"
  python3 -c 'import socket,sys
for p in sys.argv[1].split(","):
    s=socket.socket()
    try:
        s.connect(("127.0.0.1",int(p))); print("port",p,"still listening"); sys.exit(1)
    except OSError: pass
    finally: s.close()' "$PORTS" || die "a p22b port still listens"
  say "rollback-fast: done (named tunnel on the old ports, default retries; p22b forwarder stopped)"
}

do_rollback_full() {
  local b f st=$L/.p22b-old want got used
  if [ ! -f "$PTR" ]; then   # QA NEW-5/NEW-6: rerun after a completed rollback-full
    used=$(ls -d "$PTR".used-* 2>/dev/null | tail -1)
    [ -n "$used" ] && { say "already rolled back (backup retired: $used -> $(cat "$used")); nothing to do"; return 0; }
  fi
  b=$(bak) || exit 1
  sweep_guard   # refuse before touching anything if the final restart-supervisor would have to refuse
  do_rollback_fast
  rm -rf "$st"; mkdir -p "$st"
  while read -r state f _; do
    case "$f" in BIN/*|named-tunnel/*) continue ;; esac
    if [ "$state" = present ]; then cp -p "$b/files/$f" "$st/$f" && mv -f "$st/$f" "$L/$f" || die "restore $f"
    else rm -f "$L/$f"; fi
  done < "$b/manifest"
  rmdir "$st"
  grep -q '^absent named-tunnel/qa/p22b-selftest.sh$' "$b/manifest" && rm -f "$L/named-tunnel/qa/p22b-selftest.sh"
  grep -q '^absent named-tunnel/qa/p22b-rig$' "$b/manifest" && rm -rf "$L/named-tunnel/qa/p22b-rig"
  if grep -q '^absent BIN/cf-edge-forward-p22b.py$' "$b/manifest"; then as_root rm -f "$BIN/cf-edge-forward-p22b.py" || die "rm $BIN/cf-edge-forward-p22b.py"; fi
  rm -f "$A"/cf-edge-forward-p22b.log "$A"/cf-edge-forward-p22b.log.[0-9]* "$A/cf-edge-forward-p22b.stdout.log" "$FWD_PIDF"
  if [ -f "$b/tunnel_public_down.state" ]; then cp -a "$b/tunnel_public_down.state" "$A/"; else rm -f "$A/tunnel_public_down.state"; fi
  while read -r state f want; do   # exact: every restored file must hash to the backup
    case "$f" in BIN/*|named-tunnel/*) continue ;; esac
    if [ "$state" = present ]; then got=$(sha256sum < "$L/$f" | cut -c1-64); [ "$got" = "$want" ] || die "$f sha256 differs from backup"
    else [ ! -e "$L/$f" ] || die "$f should be absent"; fi
  done < "$b/manifest"
  say "scripts restored and verified against $b/manifest"
  do_restart_supervisor
  rm -f "$A/tunnel-ready-watch.pid.lock"   # the new watch's lock file (R3-1); 0ad4ead's watch doesn't use it
  used=$PTR.used-$(date -u +%Y%m%dT%H%M%SZ)
  mv -f "$PTR" "$used" || die "could not retire $PTR"
  say "backup pointer retired: $used (a later deploy takes a fresh backup; QA NEW-5)"
  say "rollback-full: done. Left on purpose: $b (the backup) and supervisor.log lines."
}

case "${1:-}" in
  backup) do_backup ;;
  install) do_install ;;
  probe-gate) do_probe_gate ;;
  fwd-start) do_fwd_start ;;
  env-on) die "env-on is part of cutover now (QA NEW-3: keys on and the restart run back to back, after the gates)" ;;
  restart-supervisor) do_restart_supervisor ;;
  cutover) do_cutover ;;
  smoke) do_smoke ;;
  rollback-fast) do_rollback_fast ;;
  rollback-full) do_rollback_full ;;
  *) sed -n '2,/^set -u/p' "$0"; exit 2 ;;
esac
