#!/usr/bin/env bash
# Shared tunnel-mode helpers, sourced by supervisor.sh, recover-stale-tunnel.sh, tunnel-watchdog.sh,
# publish-server-config.sh and restore.sh. Two modes, chosen by $ASTRO/tunnel.env (absent = quick):
#
#   TUNNEL_MODE=quick  (default; today's behaviour, unchanged start command)
#       cloudflared tunnel --url http://127.0.0.1:8741 --edge ... --protocol http2
#       public URL = newest https://<words>.trycloudflare.com in tunnel.log (changes on every restart).
#
#   TUNNEL_MODE=named  (permanent address, e.g. https://app.polaroystarparty.com)
#       cloudflared tunnel --config $NAMED_TUNNEL_CONFIG --edge ... --protocol http2 --no-autoupdate run
#       config.yml holds the tunnel UUID, the credentials-file path and the ingress (-> 127.0.0.1:8741).
#       public URL = $TUNNEL_PUBLIC_URL (fixed). Same cf-edge-forward ports 7844-7847 (the box is outbound-only;
#       a named tunnel uses all 4 HA connections, a quick tunnel only 1).
#
# Never prints credentials. Sourcing this file has no side effects beyond setting variables.
ASTRO=${ASTRO:-/workspace/astro}
TUNNEL_ENV=${TUNNEL_ENV:-$ASTRO/tunnel.env}
# shellcheck disable=SC1090
[ -f "$TUNNEL_ENV" ] && . "$TUNNEL_ENV"
TUNNEL_MODE=${TUNNEL_MODE:-quick}
TUNNEL_PUBLIC_URL=${TUNNEL_PUBLIC_URL:-}
NAMED_TUNNEL_DIR=${NAMED_TUNNEL_DIR:-$ASTRO/named-tunnel}
NAMED_TUNNEL_CONFIG=${NAMED_TUNNEL_CONFIG:-$NAMED_TUNNEL_DIR/config.yml}
QUICK_CF_PATTERN='cloudflared tunnel --url http://127.0.0.1:8741'
NAMED_CF_PATTERN="cloudflared tunnel --config $NAMED_TUNNEL_CONFIG"
TUNNEL_LOG_FILE=${TUNNEL_LOG:-$ASTRO/tunnel.log}
# P2-2 (QA d8683d1): the named cloudflared's pid (rewritten on every start/restart, synced by tunnel-ready-watch.sh)
# and the lock that serialises every named-tunnel start/restart (supervisor, recover-stale-tunnel, ready-watch).
NAMED_TUNNEL_PIDFILE=${NAMED_TUNNEL_PIDFILE:-$NAMED_TUNNEL_DIR/cloudflared-named.pid}
TUNNEL_LOCK=${TUNNEL_LOCK:-$ASTRO/tunnel-restart.lock}

tunnel_mode() { [ "$TUNNEL_MODE" = named ] && echo named || echo quick; }

# pgrep -f pattern for OUR tunnel only (never matches the OTA install-page tunnel, which uses another --url port).
tunnel_cf_pattern() { [ "$(tunnel_mode)" = named ] && echo "$NAMED_CF_PATTERN" || echo "$QUICK_CF_PATTERN"; }

# Newest quick-tunnel URL in a log/text stream. Ignores api.trycloudflare.com, which cloudflared prints in
# 'failed to request quick Tunnel: Post https://api.trycloudflare.com/tunnel' errors (Nov 24 2026 latent bug).
quick_url_from_stream() { grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | grep -v '^https://api\.trycloudflare\.com$' | tail -1; }

# The public URL the app should use right now (empty when unknown).
tunnel_public_url() {
  if [ "$(tunnel_mode)" = named ]; then
    printf '%s' "${TUNNEL_PUBLIC_URL%/}"
  else
    quick_url_from_stream < "$TUNNEL_LOG_FILE" 2>/dev/null
  fi
}

# Allowed-host regex for publish-server-config.sh.
tunnel_allowed_host_re() {
  if [ "$(tunnel_mode)" = named ]; then
    local u=${TUNNEL_PUBLIC_URL%/}
    printf '^%s$' "$(printf '%s' "$u" | sed 's/[.]/\\./g')"
  else
    printf '%s' '^https://[a-z0-9-]+\.trycloudflare\.com$'
  fi
}

# Sanity check before starting a named tunnel: config exists, its credentials file exists (0600), URL is https.
named_tunnel_ready() {
  [ -f "$NAMED_TUNNEL_CONFIG" ] || { echo "missing $NAMED_TUNNEL_CONFIG"; return 1; }
  local cred
  cred=$(sed -n 's/^credentials-file:[[:space:]]*//p' "$NAMED_TUNNEL_CONFIG" | head -1 | tr -d '"'"'"' ')
  [ -n "$cred" ] && [ -f "$cred" ] || { echo "missing credentials-file ($cred)"; return 1; }
  case "$TUNNEL_PUBLIC_URL" in https://*) ;; *) echo "TUNNEL_PUBLIC_URL must be https://..."; return 1 ;; esac
  return 0
}

# host:port of the named cloudflared's metrics server (`metrics:` in config.yml; serves /ready). Empty = not set.
named_metrics_addr() {
  [ -f "$NAMED_TUNNEL_CONFIG" ] || return 0
  sed -n 's/^metrics:[[:space:]]*//p' "$NAMED_TUNNEL_CONFIG" | head -1 | sed 's/[[:space:]]*#.*$//' | tr -d '"'"'"' '
}
