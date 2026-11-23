#!/usr/bin/env bash
# Publish an ad hoc iOS IPA over a SEPARATE Cloudflare quick tunnel for a
# free itms-services (over-the-air) install link.
#
# Usage: ota-publish.sh <ipa> [commit-sha]
#   The IPA is copied to /workspace/astro/ota-site/ under a name that contains
#   the commit sha. Sha comes from the second argument, $OTA_SHA, or the
#   filename (e.g. StackTogether-4e49d0f.ipa).
#
# Isolation (do not break these):
#   - Live API cloudflared is `cloudflared tunnel --url http://127.0.0.1:8741`
#     (supervisor, recover-stale-tunnel.sh, tunnel-watchdog.sh). This script
#     starts a different process: `--url http://127.0.0.1:${OTA_PORT}` (default
#     8780). Port 8790 is the box egress tunnel and is never used.
#   - Logs go only to $ASTRO/ota-site/cloudflared.log, never $ASTRO/tunnel.log,
#     so publish-server-config.sh / tunnel-watchdog.sh cannot pick up this URL
#     or write it to server.json.
#   - ota-stop.sh kills only this server and tunnel, by pidfile.
set -euo pipefail

ASTRO=${ASTRO:-/workspace/astro}
OPS=$(cd "$(dirname "$0")" && pwd)
SITE=${OTA_SITE:-$ASTRO/ota-site}
# 8780: not 8741 (live API), 7844 (edge forwarder), 8790 (box egress), or 8791 (egress proxy).
PORT=${OTA_PORT:-8780}
BIND=127.0.0.1
EDGE=${OTA_EDGE:-127.0.0.1:7844}

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*"; }
die() { log "ERROR: $*"; exit 1; }

ok=0
started=0
on_exit() {
  if [ "$ok" != 1 ] && [ "$started" = 1 ]; then
    log "publish failed; stopping OTA server and tunnel only"
    "$OPS/ota-stop.sh" || true
  fi
}
trap on_exit EXIT

[ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ] && {
  sed -n '2,18p' "$0"
  exit 0
}

IPA=${1:-}
[ -n "$IPA" ] || die "usage: ota-publish.sh <ipa> [commit-sha]"
[ -f "$IPA" ] || die "IPA not found: $IPA"
IPA=$(readlink -f "$IPA")

SHA=${2:-${OTA_SHA:-}}
base=$(basename "$IPA")
if [ -z "$SHA" ]; then
  if [[ "$base" =~ ^.+-([0-9a-fA-F]{7,40})\.ipa$ ]]; then
    SHA=${BASH_REMATCH[1]}
  else
    die "cannot find a commit sha in '$base'; pass it as the second argument or OTA_SHA"
  fi
fi
PUB_NAME="StackTogether-${SHA}.ipa"

# Refuse ports that would collide with live or box services.
case "$PORT" in
  8741|7844|8790|8791)
    die "OTA_PORT=$PORT is reserved (live API, edge forwarder, or box egress)" ;;
esac

if [ -d "$SITE" ]; then
  log "stopping any previous OTA publisher"
  "$OPS/ota-stop.sh" || true
fi
mkdir -p "$SITE"
# Drop leftover IPAs so the site serves only this build.
find "$SITE" -maxdepth 1 -type f -name '*.ipa' -delete 2>/dev/null || true

tmpdir=$(mktemp -d)
trap 'rm -rf "$tmpdir"; on_exit' EXIT

# Unzip Info.plist (may be binary); python plistlib reads both forms.
if ! unzip -p "$IPA" 'Payload/*.app/Info.plist' > "$tmpdir/Info.plist" 2>"$tmpdir/unzip.err"; then
  die "failed to read Payload/*.app/Info.plist from the IPA$( [ -s "$tmpdir/unzip.err" ] && printf ': %s' "$(cat "$tmpdir/unzip.err")")"
fi
[ -s "$tmpdir/Info.plist" ] || die "Info.plist extracted empty"

eval "$(python3 - "$tmpdir/Info.plist" <<'PY'
import plistlib, sys, shlex
d = plistlib.load(open(sys.argv[1], "rb"))
def out(k, v):
    print(f"{k}={shlex.quote('' if v is None else str(v))}")
out("BUNDLE_ID", d.get("CFBundleIdentifier"))
out("SHORT_VER", d.get("CFBundleShortVersionString"))
out("BUNDLE_VER", d.get("CFBundleVersion"))
out("DISPLAY_NAME", d.get("CFBundleDisplayName") or d.get("CFBundleName") or "StackTogether")
PY
)"
[ -n "${BUNDLE_ID:-}" ] || die "CFBundleIdentifier missing from Info.plist"
[ -n "${SHORT_VER:-}" ] || die "CFBundleShortVersionString missing from Info.plist"
[ -n "${BUNDLE_VER:-}" ] || die "CFBundleVersion missing from Info.plist"
[ -n "${DISPLAY_NAME:-}" ] || DISPLAY_NAME=StackTogether

cp -f "$IPA" "$SITE/$PUB_NAME"
IPA_SIZE=$(stat -c%s "$SITE/$PUB_NAME")
echo "$PORT" > "$SITE/port"
log "copied $PUB_NAME (${IPA_SIZE} bytes) id=$BUNDLE_ID version=$SHORT_VER build=$BUNDLE_VER"

# Bind check: fail early rather than collide.
if python3 - "$BIND" "$PORT" <<'PY'
import socket, sys
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    s.bind((sys.argv[1], int(sys.argv[2])))
except OSError as e:
    print(e, file=sys.stderr)
    sys.exit(1)
finally:
    s.close()
PY
then
  :
else
  die "cannot bind ${BIND}:${PORT}"
fi

started=1
: > "$SITE/http.log"
setsid nohup python3 "$OPS/ota-http.py" --bind "$BIND" --port "$PORT" --dir "$SITE" \
  >> "$SITE/http.log" 2>&1 < /dev/null &
echo $! > "$SITE/http.pid"
http_pid=$(cat "$SITE/http.pid")

for _ in $(seq 1 50); do
  if python3 - "$BIND" "$PORT" <<'PY'
import socket, sys
s = socket.socket()
s.settimeout(0.2)
try:
    s.connect((sys.argv[1], int(sys.argv[2])))
except OSError:
    sys.exit(1)
finally:
    s.close()
PY
  then
    break
  fi
  sleep 0.1
done
kill -0 "$http_pid" 2>/dev/null || die "OTA http server pid $http_pid exited (see $SITE/http.log)"
python3 - "$BIND" "$PORT" <<'PY' || die "OTA http server did not listen on ${BIND}:${PORT}"
import socket, sys
s = socket.socket(); s.settimeout(0.5)
s.connect((sys.argv[1], int(sys.argv[2])))
s.close()
PY
log "OTA http server pid $http_pid on ${BIND}:${PORT}"

: > "$SITE/cloudflared.log"
# Same edge forwarder as the live tunnel (required on this box); different --url.
setsid nohup env TUNNEL_TRANSPORT_PROTOCOL=http2 \
  cloudflared tunnel --url "http://${BIND}:${PORT}" --edge "$EDGE" --protocol http2 \
  --no-autoupdate --no-prechecks >> "$SITE/cloudflared.log" 2>&1 < /dev/null &
echo $! > "$SITE/cloudflared.pid"
cf_pid=$(cat "$SITE/cloudflared.pid")

url=""
for _ in $(seq 1 60); do
  if [ ! -d "/proc/$cf_pid" ]; then
    die "OTA cloudflared pid $cf_pid exited (see $SITE/cloudflared.log)"
  fi
  url=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$SITE/cloudflared.log" 2>/dev/null | tail -1 || true)
  if [ -n "$url" ]; then
    break
  fi
  sleep 1
done
[ -n "$url" ] || die "no trycloudflare URL in $SITE/cloudflared.log after 60s"
# The URL is printed before the edge connection is up ("it may take some time
# to be reachable"). Wait for registration, then poll until HTTPS answers.
for _ in $(seq 1 30); do
  if [ ! -d "/proc/$cf_pid" ]; then
    die "OTA cloudflared pid $cf_pid exited while waiting to register (see $SITE/cloudflared.log)"
  fi
  grep -q "Registered tunnel connection" "$SITE/cloudflared.log" 2>/dev/null && break
  sleep 1
done
grep -q "Registered tunnel connection" "$SITE/cloudflared.log" 2>/dev/null   || die "OTA tunnel did not register a connection (see $SITE/cloudflared.log)"
echo "$url" > "$SITE/url.txt"
log "OTA tunnel pid $cf_pid url=$url"

# Write manifest.plist and index.html with the public HTTPS URLs.
python3 - "$SITE" "$url" "$PUB_NAME" "$BUNDLE_ID" "$BUNDLE_VER" "$DISPLAY_NAME" "$SHORT_VER" <<'PY'
import html, plistlib, sys
from pathlib import Path
from urllib.parse import quote

site, base, ipa, bundle_id, bundle_ver, title, short_ver = sys.argv[1:]
ipa_url = f"{base}/{ipa}"
manifest_url = f"{base}/manifest.plist"
install_href = "itms-services://?action=download-manifest&url=" + quote(manifest_url, safe="")

manifest = {
    "items": [
        {
            "assets": [
                {"kind": "software-package", "url": ipa_url},
            ],
            "metadata": {
                "bundle-identifier": bundle_id,
                "bundle-version": bundle_ver,
                "kind": "software",
                "title": title,
            },
        }
    ]
}
(Path(site) / "manifest.plist").write_bytes(plistlib.dumps(manifest, fmt=plistlib.FMT_XML))

safe_title = html.escape(title)
safe_ver = html.escape(short_ver)
safe_build = html.escape(bundle_ver)
safe_id = html.escape(bundle_id)
safe_href = html.escape(install_href, quote=True)
page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Install {safe_title} {safe_ver}</title>
  <style>
    body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
           background: #0b1020; color: #e8ecf7; }}
    main {{ max-width: 28rem; margin: 0 auto; padding: 2.5rem 1.25rem 3rem; text-align: center; }}
    h1 {{ font-size: 1.4rem; font-weight: 650; margin: 0 0 0.4rem; }}
    p {{ line-height: 1.45; color: #b7c0d6; }}
    .note {{ font-size: 0.95rem; margin: 1.25rem 0 1.75rem; }}
    a.install {{ display: block; width: 100%; box-sizing: border-box; padding: 1.05rem 1rem;
                 border-radius: 14px; background: #3b82f6; color: #fff; text-decoration: none;
                 font-size: 1.15rem; font-weight: 650; }}
    a.install:active {{ background: #2563eb; }}
    .meta {{ font-size: 0.8rem; color: #8b95ab; margin-top: 1.75rem; word-break: break-all; }}
  </style>
</head>
<body>
  <main>
    <h1>{safe_title}</h1>
    <p>Version {safe_ver} ({safe_build})</p>
    <p class="note">Open this page in <strong>Safari</strong> on the iPhone, then tap the button.
    Other browsers cannot install the app.</p>
    <a class="install" href="{safe_href}">Install {safe_title} {safe_ver}</a>
    <p class="meta">{safe_id}</p>
  </main>
</body>
</html>
"""
(Path(site) / "index.html").write_text(page, encoding="utf-8")
print(f"wrote manifest.plist and index.html")
PY

# Local sanity check before hitting the public URL.
local_base="http://${BIND}:${PORT}"
for path in /index.html /manifest.plist "/$PUB_NAME"; do
  code=$(curl -sS -o /dev/null -m 10 -w '%{http_code}' "$local_base$path" || true)
  [ "$code" = 200 ] || die "local $path returned $code"
done
local_ipa=$(curl -sS -o /dev/null -m 30 -w '%{size_download}' "$local_base/$PUB_NAME")
[ "$local_ipa" = "$IPA_SIZE" ] || die "local IPA size $local_ipa != $IPA_SIZE"

# Public checks: html + plist GET; IPA streamed to /dev/null so a real-size file is not kept in memory.
# Quick tunnels often need a few seconds after registration before TLS works.
log "verifying public URLs"
pub_ready=""
for i in $(seq 1 30); do
  code=$(curl -sS -o /dev/null -m 15 -w '%{http_code}' "$url/index.html" 2>/dev/null || true)
  if [ "$code" = 200 ]; then
    pub_ready=1
    break
  fi
  log "public index.html not ready yet (http=$code, try $i)"
  sleep 2
done
[ "$pub_ready" = 1 ] || die "public $url/index.html did not return 200"

fail_pub=""
for path in /index.html /manifest.plist; do
  code=$(curl -sS -o "$tmpdir/pub-body" -m 30 -w '%{http_code}' "$url$path" || true)
  if [ "$code" != 200 ]; then
    fail_pub="${fail_pub} $path=$code"
  fi
done
ipa_meta=$(curl -sS -o /dev/null -m 180 -w '%{http_code} %{size_download}' "$url/$PUB_NAME" || true)
ipa_code=${ipa_meta%% *}
ipa_dl=${ipa_meta##* }
if [ "$ipa_code" != 200 ]; then
  fail_pub="${fail_pub} /$PUB_NAME=$ipa_code"
fi
if [ "$ipa_dl" != "$IPA_SIZE" ]; then
  fail_pub="${fail_pub} ipa_size=${ipa_dl}-expected-${IPA_SIZE}"
fi
[ -z "$fail_pub" ] || die "public URL check failed:$fail_pub"

rm -f "$tmpdir/pub-body"
ok=1
log "OTA page ready"
echo
echo "$url/"
