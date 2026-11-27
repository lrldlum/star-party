#!/usr/bin/env bash
# Selftest for named-tunnel/p22b-deploy.sh (QA review_p22b_497f230.md D1-D6, N7): runs every deploy and rollback step
# against a temp ASTRO whose "live" scripts are the 0ad4ead files, with a fake egress proxy/edge, fake cloudflared,
# fake supervisor + watch, and OS-assigned loopback ports. pkill is stubbed to record any call (there must be none).
# Never touches /usr/local/bin, 7844-7857, 8791, the live $ASTRO, or a live process.
set -u
OPS=$(cd "$(dirname "$0")/../.." && pwd)
D=$OPS/named-tunnel/p22b-deploy.sh
td=$(mktemp -d /tmp/p22b-deploy-selftest.XXXX)
f=0; pids=()
pass() { echo "PASS $1"; }
fail() { echo "FAIL $1"; f=$((f + 1)); }
free_ports() { python3 -c 'import socket,sys
ss=[socket.socket() for _ in range(int(sys.argv[1]))]
[s.bind(("127.0.0.1",0)) for s in ss]; print(" ".join(str(s.getsockname()[1]) for s in ss))' "$1"; }
A=$td/astro; L=$A/repo/deploy/box; BIN=$td/usrlocalbin
mkdir -p "$L/named-tunnel/qa" "$BIN" "$td/path" "$td/fake" "$A/named-tunnel"
for x in supervisor.sh tunnel-ready-watch.sh recover-stale-tunnel.sh tunnel-mode.sh cf-edge-forward.py; do
  git -C "$OPS" show "0ad4ead:deploy/box/$x" > "$L/$x"; chmod +x "$L/$x"; done
cp "$L/cf-edge-forward.py" "$BIN/cf-edge-forward.py"
OLDP=$(free_ports 4); NEWP=$(free_ports 4); PROXYP=$(free_ports 1); MPORT=$(free_ports 1)
printf '{"AccountTag":"x","TunnelSecret":"eA==","TunnelID":"00000000-0000-0000-0000-000000000000"}\n' > "$A/named-tunnel/credentials.json"
chmod 600 "$A/named-tunnel/credentials.json"
printf 'tunnel: 00000000-0000-0000-0000-000000000000\ncredentials-file: %s\nmetrics: 127.0.0.1:%s\ningress:\n  - service: http_status:404\n' \
  "$A/named-tunnel/credentials.json" "$MPORT" > "$A/named-tunnel/config.yml"
printf 'TUNNEL_MODE=named\nTUNNEL_PUBLIC_URL=https://p22b-deploy-selftest.invalid\n' > "$A/tunnel.env"
echo ok > "$td/proxy_mode"
# fake egress proxy + edge: CONNECT -> 200; mode ok: answer the first bytes with a TLS-like record (0x16 ...);
# eof: 200 then close; plain: answer 'SERVERHELLO' (not TLS: the probe gate must refuse it)
python3 - "$PROXYP" "$td/proxy_mode" <<'PY' & pids+=($!)
import socket, sys, threading
port, modef = int(sys.argv[1]), sys.argv[2]
def h(c):
    try:
        b = b""
        while b"\r\n\r\n" not in b:
            x = c.recv(4096)
            if not x: return
            b += x
        c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        mode = open(modef).read().strip()
        if mode == "eof": return
        c.recv(65536)
        c.sendall(b"\x16\x03\x03\x00\x01x" if mode == "ok" else b"SERVERHELLO\n")
        while c.recv(65536): pass
    except OSError: pass
    finally: c.close()
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("127.0.0.1", port)); s.listen(64)
while True:
    c, _ = s.accept(); threading.Thread(target=h, args=(c,), daemon=True).start()
PY
# stand-in for the live old forwarder on the old ports (the deploy must never start or touch it)
python3 - $OLDP <<'PY' & pids+=($!)
import socket, sys, time
ss = []
for p in sys.argv[1:]:
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("127.0.0.1", int(p))); s.listen(8); ss.append(s)
time.sleep(3600)
PY
cat > "$td/path/cloudflared" <<PY
#!/usr/bin/env python3
import http.server, socketserver
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/ready" else 404); self.end_headers(); self.wfile.write(b"{}")
    def log_message(self, *a): pass
socketserver.TCPServer.allow_reuse_address = True
print("INF Registered tunnel connection (fake)", flush=True)
http.server.HTTPServer(("127.0.0.1", $MPORT), H).serve_forever()
PY
realcurl=$(command -v curl)
printf '#!/bin/sh\nfor a in "$@"; do case "$a" in *.invalid*) printf 200; exit 0 ;; esac; done\nexec %s "$@"\n' "$realcurl" > "$td/path/curl"
printf '#!/bin/sh\necho "pkill $*" >> %s/pkill_calls\nexit 1\n' "$td" > "$td/path/pkill"
# fake supervisor + watch (command lines contain "supervisor.sh loop" / "tunnel-ready-watch.sh loop")
cat > "$td/fake/tunnel-ready-watch.sh" <<SH
#!/bin/bash
echo \$\$ > $A/tunnel-ready-watch.pid
echo "\$(date -Iseconds) READY_WATCH started pid \$\$ (fake)" >> $A/supervisor.log
trap 'kill \$! 2>/dev/null; exit 0' TERM
sleep 600 & wait
SH
cat > "$td/fake/supervisor.sh" <<SH
#!/bin/bash
echo \$\$ > $A/supervisor.pid
trap 'kill \$! 2>/dev/null; exit 0' TERM
sleep \${FAKE_SWEEP:-3} & wait   # the real supervisor runs the test-leftover sweep before ensure_ready_watch
setsid $td/fake/tunnel-ready-watch.sh loop >/dev/null 2>&1 < /dev/null &
trap 'kill \$! 2>/dev/null; exit 0' TERM
sleep 600 & wait
SH
printf '#!/bin/bash\nsetsid %s/fake/supervisor.sh loop >/dev/null 2>&1 < /dev/null &\n' "$td" > "$td/fake/start-supervisor.sh"
chmod +x "$td/path/"* "$td/fake/"*
export PATH="$td/path:$PATH" ASTRO="$A" LIVE_OPS="$L" SRC_OPS="$OPS" FWD_BIN_DIR="$BIN" P22B_PORTS="${NEWP// /,}"
export START_SUPERVISOR_CMD="$td/fake/start-supervisor.sh" READY_WATCH_WAIT=30 OLD_FWD_PORTS="$OLDP" CF_EDGE_PORTS="$OLDP"
export SAND_EGRESS_TUNNEL_PROXY_ADDR="127.0.0.1:$PROXYP" CF_FWD_TARGETS="edge-a.test:7844" CF_PROBE_TIMEOUT=4
export LOCAL_HEALTH_URL=https://p22b-deploy-selftest.invalid/ TUNNEL_WATCHDOG_CMD=true TUNNEL_PUBLISH_CMD=true WAIT_URL_SEC=10
pat="cloudflared tunnel --config $A/named-tunnel/config.yml"
cfpid() { (TUNNEL_ENV=/dev/null; . "$OPS/tunnel-mode.sh"; cf_verified_pids "$pat" | head -1); }
cfcmd() { tr '\0' ' ' < "/proc/$(cfpid)/cmdline" 2>/dev/null; }
has() { [ -n "$1" ] && tr '\0' ' ' 2>/dev/null < "/proc/$1/cmdline" | grep -qF -- "$2"; }
cleanup() {
  local p
  for p in supervisor.pid tunnel-ready-watch.pid cf-edge-forward-p22b.pid; do
    p=$(cat "$A/$p" 2>/dev/null); [ -n "$p" ] && grep -qE "supervisor.sh|tunnel-ready-watch|cf-edge-forward-p22b" "/proc/$p/cmdline" 2>/dev/null && kill "$p"; done
  for p in $(pgrep -f "$td/fake/"); do grep -q "$td/fake/" "/proc/$p/cmdline" 2>/dev/null && kill "$p"; done
  (TUNNEL_ENV=/dev/null; . "$OPS/tunnel-mode.sh"; cf_kill_verified "$pat")
  kill "${pids[@]}" 2>/dev/null
  rm -rf "$td"
}
trap cleanup EXIT
sleep 0.5
# the pre-deploy box: old supervisor + watch running, named cloudflared on the old ports
FAKE_SWEEP=0 "$td/fake/start-supervisor.sh"; sleep 1
"$L/recover-stale-tunnel.sh" start
sleep 1
[ -n "$(cfpid)" ] && pass "setup: fake named cloudflared on old ports" || fail "setup: no fake cloudflared"
sha0=$(cd "$L" && sha256sum supervisor.sh tunnel-ready-watch.sh recover-stale-tunnel.sh tunnel-mode.sh)

# 0. backup (idempotent: a second run keeps the first, pre-deploy backup)
"$D" backup >/dev/null; b=$(cat "$A/named-tunnel/p22b-backup.path")
grep -q '^absent tunnel-public-alert.sh$' "$b/manifest" && grep -q '^present supervisor.sh ' "$b/manifest" && [ -f "$b/tunnel.env" ] \
  && pass "backup: manifest records present + absent files, tunnel.env saved" || fail "backup manifest: $(cat "$b/manifest")"
"$D" backup >/dev/null; [ "$(cat "$A/named-tunnel/p22b-backup.path")" = "$b" ] && pass "backup rerun keeps the first backup" || fail "backup rerun replaced it"
# 1. install (D1): staged + mv; no staging dir left; every file equals the branch; forwarder installed
"$D" install >/dev/null 2>&1
ok=1; for x in supervisor.sh tunnel-ready-watch.sh recover-stale-tunnel.sh tunnel-mode.sh tunnel-public-alert.sh cf-edge-forward-p22b.py; do cmp -s "$OPS/$x" "$L/$x" || ok=0; done
[ "$ok" = 1 ] && [ ! -e "$L/.p22b-new" ] && cmp -s "$OPS/cf-edge-forward-p22b.py" "$BIN/cf-edge-forward-p22b.py" \
  && pass "install (D1): 6 files staged and renamed into place, forwarder installed" || fail "install"
cmp -s "$L/cf-edge-forward.py" "$BIN/cf-edge-forward.py" && pass "install: old forwarder untouched" || fail "old forwarder changed"
# 2a. probe gate (N7): hard gate
echo eof > "$td/proxy_mode";   "$D" probe-gate >/dev/null 2>&1 && fail "probe gate passed on 200-then-EOF" || pass "probe gate (N7): 200-then-EOF -> STOP"
echo plain > "$td/proxy_mode"; "$D" probe-gate >/dev/null 2>&1 && fail "probe gate passed a non-TLS answer" || pass "probe gate (N7): non-TLS first byte -> STOP"
echo ok > "$td/proxy_mode";    "$D" probe-gate >/dev/null 2>&1 && pass "probe gate (N7): TLS record (0x16) -> OK" || fail "probe gate refused a good path"
# 2b. forwarder start (D2): pidfile only after bind; rerun is a no-op
"$D" fwd-start >/dev/null 2>&1; fp=$(cat "$A/cf-edge-forward-p22b.pid" 2>/dev/null)
has "$fp" cf-edge-forward-p22b && pass "fwd-start (D2): forwarder up, pidfile=$fp owns $NEWP" || fail "fwd-start"
"$D" fwd-start 2>&1 | grep -q "already up" && [ "$(cat "$A/cf-edge-forward-p22b.pid")" = "$fp" ] \
  && pass "fwd-start rerun: already up, pidfile unchanged" || fail "fwd-start rerun"
grep -q '^NAMED_' "$A/tunnel.env" && fail "fwd-start touched tunnel.env" || pass "fwd-start: tunnel.env not touched"
# 3. env-on (D3): idempotent
"$D" env-on >/dev/null; "$D" env-on >/dev/null
n=$(grep -cE '^NAMED_(CF_EDGE_PORTS|CF_RETRIES|PATH_PROBE|PUBLIC_ALERT)=' "$A/tunnel.env")
[ "$n" = 4 ] && grep -q '^TUNNEL_MODE=named$' "$A/tunnel.env" && pass "env-on (D3) twice: 4 keys once each, other lines kept" || fail "env-on: $n keys"
# 4. restart-supervisor (D4): checked kills, waits for the NEW watch; stale pidfile never kills a stranger
sp0=$(cat "$A/supervisor.pid"); wp0=$(cat "$A/tunnel-ready-watch.pid")
sleep 600 & stranger=$!; pids+=($stranger)
echo "$stranger" > "$A/tunnel-ready-watch.pid"     # stale pidfile pointing at an unrelated process
FAKE_SWEEP=4 "$D" restart-supervisor > "$td/rs.out" 2>&1; rc=$?
kill -0 "$stranger" 2>/dev/null && pass "D4: stale watch pidfile -> unrelated pid $stranger NOT killed" || fail "D4: killed an unrelated process"
has "$sp0" "supervisor.sh loop" && fail "old supervisor still running" || pass "D4: old supervisor $sp0 stopped (cmdline checked)"
[ "$rc" = 0 ] && grep -q "new watch up after" "$td/rs.out" && [ "$(cat "$A/tunnel-ready-watch.pid")" != "$stranger" ] \
  && pass "D4: waited for a NEW 'READY_WATCH started' ($(grep -o 'after [0-9]*s' "$td/rs.out"), behind a 4 s fake sweep)" || fail "D4 restart-supervisor: $(cat "$td/rs.out")"
has "$wp0" "tunnel-ready-watch.sh loop" && kill "$wp0"   # the fake old watch (real one exits with its supervisor)
READY_WATCH_WAIT=3 FAKE_SWEEP=20 "$D" restart-supervisor >/dev/null 2>&1 && fail "D4: did not time out" || pass "D4: no new watch within READY_WATCH_WAIT -> STOP (non-zero)"
FAKE_SWEEP=0 "$D" restart-supervisor >/dev/null 2>&1
# 5. cutover: one restart onto the p22b ports with --retries 2
c0=$(cfpid)
"$D" cutover > "$td/cut.out" 2>&1; rc=$?
cmd=$(cfcmd); ok=1; for p in $NEWP; do case "$cmd" in *"--edge 127.0.0.1:$p"*) ;; *) ok=0 ;; esac; done
[ "$rc" = 0 ] && [ "$ok" = 1 ] && [ "$(cfpid)" != "$c0" ] && case "$cmd" in *"--retries 2"*) true ;; *) false ;; esac \
  && grep -q "smoke: OK" "$td/cut.out" && pass "cutover: cloudflared $c0 -> $(cfpid) on p22b ports, --retries 2, smoke OK" || fail "cutover: rc=$rc $cmd $(tail -3 "$td/cut.out")"
# rollback-fast: keys out, back on old ports, forwarder stopped (checked kill), ports free
"$D" rollback-fast > "$td/rbf.out" 2>&1; rc=$?
cmd=$(cfcmd)
[ "$rc" = 0 ] && ! grep -q '^NAMED_' "$A/tunnel.env" && cmp -s "$b/tunnel.env" "$A/tunnel.env" \
  && case "$cmd" in *"127.0.0.1:${OLDP%% *}"*) true ;; *) false ;; esac && case "$cmd" in *--retries*) false ;; *) true ;; esac \
  && ! has "$fp" cf-edge-forward-p22b && [ ! -f "$A/cf-edge-forward-p22b.pid" ] \
  && pass "rollback-fast (D5): tunnel.env == backup, cloudflared on old ports, default retries, forwarder $fp stopped" || fail "rollback-fast: rc=$rc $cmd $(cat "$td/rbf.out")"
# rollback-full: exact restore
touch "$A/tunnel_public_down.state" "$A/cf-edge-forward-p22b.log.1"
FAKE_SWEEP=0 "$D" rollback-full > "$td/rbl.out" 2>&1; rc=$?
sha1=$(cd "$L" && sha256sum supervisor.sh tunnel-ready-watch.sh recover-stale-tunnel.sh tunnel-mode.sh)
[ "$rc" = 0 ] && [ "$sha1" = "$sha0" ] && [ ! -e "$L/tunnel-public-alert.sh" ] && [ ! -e "$L/cf-edge-forward-p22b.py" ] \
  && [ ! -e "$BIN/cf-edge-forward-p22b.py" ] && [ ! -e "$A/tunnel_public_down.state" ] && ! ls "$A"/cf-edge-forward-p22b* >/dev/null 2>&1 \
  && [ ! -e "$L/.p22b-old" ] && cmp -s "$L/cf-edge-forward.py" "$BIN/cf-edge-forward.py" \
  && pass "rollback-full (D5): scripts sha256 == 0ad4ead, alert script + p22b forwarder + logs + pid + state removed" \
  || fail "rollback-full: rc=$rc $(tail -5 "$td/rbl.out")"
has "$(cat "$A/supervisor.pid")" "supervisor.sh loop" && pass "rollback-full: supervisor restarted" || fail "rollback-full: no supervisor: pid=$(cat "$A/supervisor.pid") $(ps -eo pid,ppid,args | grep -E 'fake/|sleep' | grep -v grep)"
# D6: nothing called pkill
[ ! -s "$td/pkill_calls" ] && pass "D6: no pkill call in any step" || fail "D6: pkill called: $(cat "$td/pkill_calls")"
[ "$f" = 0 ] && { echo "p22b deploy selftest: all passed"; exit 0; } || { echo "p22b deploy selftest: $f failure(s)"; exit 1; }
