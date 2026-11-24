#!/usr/bin/env bash
# Tunnel watchdog for the Star Party backend. Read-only: it never starts, stops or restarts anything.
# Reads the public URL (quick mode: newest trycloudflare URL in the cloudflared log; named mode: the fixed
# TUNNEL_PUBLIC_URL from $ASTRO/tunnel.env, see tunnel-mode.sh), health-checks /api/health through it,
# compares with the last known URL, and records changes or failures.
set -u
ASTRO=${ASTRO:-/workspace/astro}
LOG=${TUNNEL_LOG:-$ASTRO/tunnel.log}
URL_FILE=$ASTRO/tunnel_url.txt
ALERTS=$ASTRO/tunnel_alerts.log
STATUS=$ASTRO/tunnel_status.json
now=$(date -Iseconds)
# shellcheck source=tunnel-mode.sh
. "$(dirname "$0")/tunnel-mode.sh"

url=$(TUNNEL_LOG="$LOG" tunnel_public_url)
known=$(cat "$URL_FILE" 2>/dev/null | tr -d '[:space:]')
prev_changed=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("changed_at") or "")' "$STATUS" 2>/dev/null)

healthy=false
code=000
if [ -n "$url" ]; then
  code=$(curl -s -o /dev/null -m 15 -w '%{http_code}' "$url/api/health" || true)
  [ "$code" = "200" ] && healthy=true
fi

changed_at=$prev_changed
if [ -z "$known" ] && [ -n "$url" ]; then
  echo "$url" > "$URL_FILE"; known=$url; changed_at=${changed_at:-$now}
elif [ -n "$url" ] && [ "$url" != "$known" ]; then
  echo "$now URL_CHANGED old=$known new=$url (installed app builds still point at the old URL)" >> "$ALERTS"
  echo "$url" > "$URL_FILE"; changed_at=$now
fi
[ -z "$url" ] && echo "$now NO_URL no tunnel URL (mode=$(tunnel_mode)) found in $LOG / $TUNNEL_ENV" >> "$ALERTS"
if [ -n "$url" ] && [ "$healthy" != true ]; then
  echo "$now HEALTH_FAIL url=$url http=$code" >> "$ALERTS"
fi

tmp=$(mktemp "$ASTRO/.tunnel_status.XXXX")
python3 - "$tmp" "$url" "$healthy" "$changed_at" "$now" "$(tunnel_mode)" <<'PY'
import json, sys
path, url, healthy, changed, checked, mode = sys.argv[1:]
json.dump({"url": url or None, "healthy": healthy == "true", "changed_at": changed or None, "checked_at": checked,
           "mode": mode}, open(path, "w"))
PY
mv "$tmp" "$STATUS"

# Keep the app's stable config file pointing at the live tunnel (validated; no-op when unchanged).
"$(dirname "$0")/publish-server-config.sh" || true
