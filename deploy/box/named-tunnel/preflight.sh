#!/usr/bin/env bash
# Read-only named-tunnel preflight. Starts, stops and writes NOTHING (safe while the quick tunnel is live).
# Usage: preflight.sh [hostname=starparty.polaroytech.com]
set -u
ASTRO=${ASTRO:-/workspace/astro}
HOST=${1:-starparty.polaroytech.com}
DIR=${NAMED_TUNNEL_DIR:-$ASTRO/named-tunnel}
CFG=$DIR/config.yml
ok=0; bad=0
pass() { echo "PASS $*"; ok=$((ok+1)); }
fail() { echo "FAIL $*"; bad=$((bad+1)); }
info() { echo "INFO $*"; }
doh() { curl -s -m 10 -H 'accept: application/dns-json' "https://cloudflare-dns.com/dns-query?name=$1&type=$2" | jq -r '[.Answer[]?.data]|join(" ")'; }

v=$(cloudflared --version 2>/dev/null | awk '{print $3}'); [ -n "$v" ] && pass "cloudflared $v" || fail "cloudflared missing"
[ -f "$CFG" ] && pass "config $CFG" || fail "no $CFG (copy named-tunnel/config.yml.example)"
if [ -f "$CFG" ]; then
  cloudflared tunnel --config "$CFG" ingress validate >/dev/null 2>&1 && pass "ingress validates" || fail "ingress invalid"
  r=$(cloudflared tunnel --config "$CFG" ingress rule "https://$HOST/api/health" 2>/dev/null | grep -o 'service: .*')
  [ "$r" = "service: http://127.0.0.1:8741" ] && pass "ingress $HOST -> 127.0.0.1:8741" || fail "ingress for $HOST is '$r'"
  grep -q '^protocol: http2' "$CFG" && pass "protocol http2 (TCP via cf-edge-forward)" || fail "config.yml must say protocol: http2"
  cred=$(sed -n 's/^credentials-file:[[:space:]]*//p' "$CFG" | head -1 | tr -d "\"' ")
  uuid=$(sed -n 's/^tunnel:[[:space:]]*//p' "$CFG" | awk '{print $1}')
  if [ -f "$cred" ]; then
    [ "$(stat -c %a "$cred")" = 600 ] && pass "credentials 0600" || fail "credentials-file must be chmod 600"
    [ "$(jq -r .TunnelID "$cred" 2>/dev/null)" = "$uuid" ] && pass "credentials TunnelID matches config ($uuid)" || fail "credentials TunnelID != config tunnel"
  else fail "credentials-file missing ($cred)"; fi
  case "$cred" in */dist/*|*/build/*|*/out/*|*/coverage/*|*/target/*|*/.cache/*) fail "credentials in an ephemeral folder" ;; esac
fi
ns=$(doh polaroytech.com NS); info "polaroytech.com NS: $ns"
c=$(doh "$HOST" CNAME); a=$(doh "$HOST" A); info "$HOST CNAME: ${c:-none}  A: ${a:-none}"
if [ -n "$a" ] && curl -s -m 10 -o /dev/null -w '%{http_code}' "https://$HOST/cdn-cgi/trace" | grep -q 200; then
  pass "$HOST is served by Cloudflare (cdn-cgi/trace 200)"
else
  fail "$HOST does not resolve to Cloudflare yet (DNS step not done)"
fi
code=$(curl -s -m 10 -o /dev/null -w '%{http_code}' "https://$HOST/api/health"); info "https://$HOST/api/health -> $code (530/1033 = DNS ok, tunnel not running yet)"
for p in 7844 7845 7846 7847; do ss -ltn 2>/dev/null | grep -q "127.0.0.1:$p " && pass "forwarder listening :$p" || fail "forwarder not on :$p"; done
q=$(pgrep -f 'cloudflared tunnel --url http://127.0.0.1:8741' | tr '\n' ' '); info "live quick tunnel pid(s): ${q:-none} (untouched)"
info "other cloudflared (e.g. OTA install page; never touched): $(pgrep -af cloudflared | grep -v 'url http://127.0.0.1:8741' | grep -v preflight | awk '{print $1}' | tr '\n' ' ')"
[ -f "$ASTRO/tunnel.env" ] && info "tunnel.env present: $(grep -E '^TUNNEL_(MODE|PUBLIC_URL)=' "$ASTRO/tunnel.env" | tr '\n' ' ')" || info "tunnel.env absent (mode=quick)"
echo "preflight: $ok pass, $bad fail"
[ "$bad" -eq 0 ]
