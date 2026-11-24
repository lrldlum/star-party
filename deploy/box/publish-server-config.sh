#!/usr/bin/env bash
# Stable server URL for the app (Nov 22 2026). Old builds were stranded every time the quick-tunnel URL changed.
# The app reads a small JSON file, {"api": "https://..."}, from a stable public URL (EXPO_PUBLIC_CONFIG_URL, a raw
# GitHub file) and switches server when its own one stops answering. This script keeps that file current:
#   1. take the public URL from tunnel-mode.sh (quick: newest trycloudflare URL in the cloudflared log;
#      named: the fixed TUNNEL_PUBLIC_URL in $ASTRO/tunnel.env), same as tunnel-watchdog.sh;
#   2. validate it: https only, *.trycloudflare.com in quick mode / exactly TUNNEL_PUBLIC_URL in named mode
#      (or CONFIG_ALLOWED_HOST_RE), and /api/health through it must
#      answer our signature {"ok": true, "service": "stacktogether"};
#   3. write $CONFIG_DIR/server.json atomically, only when the URL changed;
#   4. publish: if $CONFIG_DIR is a git checkout of the config repo (with its own push access), commit + push.
# Never starts, stops or restarts anything. Never prints credentials.
set -u
ASTRO=${ASTRO:-/workspace/astro}
LOG=${TUNNEL_LOG:-$ASTRO/tunnel.log}
CONFIG_DIR=${CONFIG_DIR:-$ASTRO/server-config}
# shellcheck source=tunnel-mode.sh
. "$(dirname "$0")/tunnel-mode.sh"
HOST_RE=${CONFIG_ALLOWED_HOST_RE:-$(tunnel_allowed_host_re)}
CLOG=$ASTRO/server-config.log
now=$(date -Iseconds)
log() { echo "$now $*" >> "$CLOG"; }

# Cutover QA hold: tunnel.env TUNNEL_PUBLISH_HOLD=1 keeps server.json on its current URL while the new tunnel is tested.
if [ "${TUNNEL_PUBLISH_HOLD:-0}" = 1 ]; then log "publish hold (TUNNEL_PUBLISH_HOLD=1 in $TUNNEL_ENV); server.json unchanged"; exit 0; fi
url=$(TUNNEL_LOG="$LOG" tunnel_public_url)
[ -n "$url" ] || { log "no tunnel URL (mode=$(tunnel_mode)) in $LOG / $TUNNEL_ENV"; exit 0; }
if ! echo "$url" | grep -Eq "$HOST_RE"; then log "refusing $url: not an allowed https host"; exit 1; fi
body=$(curl -s -m 15 "$url/api/health" || true)
if ! python3 -c 'import json,sys; d=json.loads(sys.argv[1]); sys.exit(0 if d.get("ok") is True and d.get("service")=="stacktogether" else 1)' "$body" 2>/dev/null; then
  log "not publishing $url: /api/health did not answer our signature"
  exit 0
fi
mkdir -p "$CONFIG_DIR"
# Start from what is published (someone may have edited it); a failed pull just means we compare with the local copy.
[ -d "$CONFIG_DIR/.git" ] && (cd "$CONFIG_DIR" && git pull -q --ff-only origin main) >> "$CLOG" 2>&1
current=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("api",""))' "$CONFIG_DIR/server.json" 2>/dev/null || true)
[ "$current" = "$url" ] && exit 0
tmp=$(mktemp "$CONFIG_DIR/.server.json.XXXX")
python3 - "$tmp" "$url" "$now" <<'PY'
import json, sys
path, api, at = sys.argv[1:]
json.dump({"api": api, "updated_at": at}, open(path, "w"), indent=1)
open(path, "a").write("\n")
PY
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d["api"].startswith("https://")' "$tmp" || { rm -f "$tmp"; log "bad JSON, not written"; exit 1; }
mv "$tmp" "$CONFIG_DIR/server.json"
log "server.json now points at $url (was ${current:-none})"
if [ -d "$CONFIG_DIR/.git" ]; then
  # Only server.json ever goes into the config repo: pathspec-limited add/commit, nothing else staged or pushed.
  # DRY_RUN=1: commit locally and run `git push --dry-run` (checks auth + fast-forward, changes nothing remote).
  push_args=(-q); [ "${DRY_RUN:-0}" = 1 ] && push_args=(--dry-run)
  if (cd "$CONFIG_DIR" && git add -- server.json \
        && git -c user.name="Star Party box" -c user.email="box@starparty.invalid" commit -q -m "server: $url" -- server.json \
        && git push "${push_args[@]}" origin HEAD:main) >> "$CLOG" 2>&1; then
    log "published $url${DRY_RUN:+ (dry run: nothing pushed)}"
  else
    log "PUBLISH FAILED for $url (the app keeps its baked-in and last known URLs)"
  fi
else
  log "not published: $CONFIG_DIR is not a checkout of the config repo yet (see deploy/box/README.md)"
fi
