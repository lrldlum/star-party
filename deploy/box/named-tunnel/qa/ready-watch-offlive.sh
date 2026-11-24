#!/usr/bin/env bash
# P2-2 off-live test with the REAL cloudflared binary (never the live tunnel): a throwaway config (random tunnel UUID,
# fake credentials, metrics on a spare localhost port, the example's retries/grace-period) and an edge address that
# refuses connections, so cloudflared runs but never registers and /ready really answers 503. Then
# tunnel-ready-watch.sh runs against it (fake supervisor pid, everything under a temp dir) and must:
# restart it after 2 failed polls (but not within READY_MIN_GAP of the previous start), rewrite the pidfile, never
# run two, and keep holding further restarts for READY_MIN_GAP.
# Matches only "cloudflared tunnel --config <tmp>/config.yml": the live named, quick and OTA tunnels can't match.
set -u
OPS=$(cd "$(dirname "$0")/../.." && pwd)
PORT=${PORT:-20299}
RI=${READY_INTERVAL:-15}
GAP=${READY_MIN_GAP:-90}
td=$(mktemp -d /tmp/ready-offlive.XXXX)
mkdir -p "$td/nt" "$td/repo" "$td/bin"
uuid=$(python3 -c 'import uuid;print(uuid.uuid4())')
python3 - "$td/nt/credentials.json" "$uuid" <<'PY'
import base64, json, os, sys
json.dump({"AccountTag": "0" * 32, "TunnelSecret": base64.b64encode(os.urandom(32)).decode(), "TunnelID": sys.argv[2]}, open(sys.argv[1], "w"))
PY
chmod 600 "$td/nt/credentials.json"
sed -e "s#^tunnel:.*#tunnel: $uuid#" -e "s#^credentials-file:.*#credentials-file: $td/nt/credentials.json#" \
    -e "s#^metrics:.*#metrics: 127.0.0.1:$PORT#" -e "s#app.polaroystarparty.com#ready-offlive.invalid#" \
    "$OPS/named-tunnel/config.yml.example" > "$td/nt/config.yml"
grep -E '^(metrics|retries|grace-period|protocol):' "$td/nt/config.yml"
printf 'TUNNEL_MODE=named\nTUNNEL_PUBLIC_URL=https://ready-offlive.invalid\n' > "$td/tunnel.env"
realcurl=$(command -v curl)
printf '#!/bin/sh\nfor a in "$@"; do case "$a" in *ready-offlive.invalid*) printf 000; exit 0 ;; esac; done\nexec %s "$@"\n' "$realcurl" > "$td/bin/curl"
chmod +x "$td/bin/curl"
sleep 900 & sup=$!; echo "$sup" > "$td/supervisor.pid"
pat="cloudflared tunnel --config $td/nt/config.yml"
E=(PATH="$td/bin:$PATH" ASTRO="$td" REPO="$td/repo" OPS="$OPS" TUNNEL_ENV="$td/tunnel.env" NAMED_TUNNEL_DIR="$td/nt"
   NAMED_TUNNEL_CONFIG="$td/nt/config.yml" TUNNEL_LOCK="$td/lock" SLOG="$td/supervisor.log" ALERTS="$td/alerts.log"
   TUNNEL_LOG="$td/tunnel.log" TUNNEL_RECOVER_STATE="$td/state" URL_FILE="$td/url" CF_EDGE_PORTS=1 CF_EDGE_FORCE_ALL=1
   WAIT_URL_SEC=8 TUNNEL_WATCHDOG_CMD=true TUNNEL_PUBLISH_CMD=true SUPERVISOR_PIDFILE="$td/supervisor.pid"
   WATCH_PIDFILE="$td/watch.pid" READY_INTERVAL="$RI" READY_FAILS=2 READY_MIN_GAP="$GAP")
f=0; ok() { echo "PASS $*"; }; bad() { echo "FAIL $*"; f=$((f + 1)); }
t0=$(date +%s)
env "${E[@]}" "$OPS/tunnel-ready-watch.sh" loop & w=$!
p1=""; for _ in $(seq 1 60); do p1=$(pgrep -f "$pat" | head -1); [ -n "$p1" ] && break; sleep 0.5; done
r=""; for _ in $(seq 1 30); do r=$(curl -s -m 3 "http://127.0.0.1:$PORT/ready"); [ -n "$r" ] && break; sleep 1; done
echo "real cloudflared pid=$p1 /ready: $r"
case "$r" in *'"status":503'*'"readyConnections":0'*) ok "real /ready answers 503 with 0 connections";; *) bad "/ready: $r";; esac
sleep 1
[ "$(cat "$td/nt/cloudflared-named.pid" 2>/dev/null)" = "$p1" ] && ok "pidfile=$p1" || bad "pidfile $(cat "$td/nt/cloudflared-named.pid" 2>/dev/null) != $p1"
if grep -qiE 'error parsing|unknown (field|flag)|incorrect usage' "$td/tunnel.log"; then bad "config rejected: $(grep -iE 'error parsing|unknown|incorrect usage' "$td/tunnel.log" | head -2)"; else ok "cloudflared accepted metrics/retries/grace-period (process up)"; fi
# The watch's own start counts as a restart, so a fresh cloudflared gets READY_MIN_GAP to connect before restart #1.
p2=""; for _ in $(seq 1 $(( (GAP + RI * 4) * 2 ))); do p2=$(pgrep -f "$pat" | head -1); [ -n "$p2" ] && [ "$p2" != "$p1" ] && break; sleep 0.5; done
t1=$(date +%s)
[ -n "$p2" ] && [ "$p2" != "$p1" ] && [ $((t1 - t0)) -ge "$GAP" ] && ok "restart #1 $((t1 - t0))s after the watch's start (>= READY_MIN_GAP ${GAP}s; $p1 -> $p2)" || bad "restart #1 timing (p2=${p2:-} after $((t1 - t0))s)"
sleep 3
n=$(pgrep -f "$pat" | wc -l); [ "$n" = 1 ] && ok "1 process" || bad "$n processes"
[ "$(cat "$td/nt/cloudflared-named.pid")" = "$p2" ] && ok "pidfile rewritten to $p2" || bad "pidfile $(cat "$td/nt/cloudflared-named.pid") != $p2"
sleep $((RI * 3))
p3=$(pgrep -f "$pat" | head -1); el=$(( $(date +%s) - t1 ))
if [ "$el" -lt "$GAP" ]; then
  [ "$p3" = "$p2" ] && ok "held: no 2nd restart ${el}s after the 1st (< READY_MIN_GAP ${GAP}s) while /ready stays 503" || bad "restarted again within gap ($p2 -> $p3)"
fi
grep -q 'holding' "$td/supervisor.log" && ok "gap hold logged" || echo "info: no hold line yet"
ts=$(date +%s%N); kill "$sup"; kill "$w" 2>/dev/null; wait "$w" 2>/dev/null
pkill -f "$pat"; for _ in $(seq 1 100); do pgrep -f "$pat" >/dev/null || break; sleep 0.1; done
te=$(date +%s%N)
if pgrep -f "$pat" >/dev/null; then bad "cloudflared still running 10 s after SIGTERM"; pkill -9 -f "$pat"; else ok "SIGTERM exit in $(( (te - ts) / 1000000 )) ms (grace-period 5s cap)"; fi
echo "--- watch log"; grep READY_WATCH "$td/supervisor.log"; grep TUNNEL_RESTART "$td/alerts.log"
rm -rf "$td"
[ "$f" = 0 ] && echo "offlive: all passed" || { echo "offlive: $f failure(s)"; exit 1; }
