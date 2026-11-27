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

# QA D6 (497f230): no `pkill -f` / `pkill -9 -f`. A pattern kill also hits any shell, tail, watch or editor whose
# command line happens to contain the pattern. These helpers only ever signal a process that
#   (a) is cloudflared: argv[0] basename is "cloudflared" (or argv[1], for an interpreter-run test fake), and
#   (b) whose command line, from that word on, STARTS WITH the pattern (e.g. "cloudflared tunnel --config <cfg>").
# The named pidfile is tried first; every pid is re-checked right before each signal.
cf_pid_is_ours() {  # cf_pid_is_ours PID PATTERN
  local pid=$1 pat=$2 a0 a1 args
  [ -n "$pid" ] && [ -r "/proc/$pid/cmdline" ] || return 1
  mapfile -d '' -t args < "/proc/$pid/cmdline" 2>/dev/null || return 1
  [ "${#args[@]}" -gt 0 ] || return 1
  # a process that rewrote its argv into one string (exec -a / setproctitle) reports it as argv[0]: split it
  case "${args[0]}" in *" "*) read -ra args <<< "${args[*]}" ;; esac
  a0=${args[0]##*/}; a1=${args[1]:-}; a1=${a1##*/}
  if [ "$a0" = cloudflared ]; then args=(cloudflared "${args[@]:1}")
  elif [ "$a1" = cloudflared ]; then args=(cloudflared "${args[@]:2}")
  else return 1; fi
  local line="${args[*]}"
  [ "$line" = "$pat" ] || [ "${line#"$pat "}" != "$line" ]
}

cf_verified_pids() {  # cf_verified_pids PATTERN [PIDFILE]: our cloudflared pids, one per line (pidfile first)
  local pat=$1 pidf=${2:-} p seen=" "
  # CF_PID_VERIFY=0 is for recover-stale-tunnel.sh's DRY_RUN selftest only (its pgrep stub returns a dead shell pid;
  # DRY_RUN never signals anything)
  if [ "${CF_PID_VERIFY:-1}" = 0 ]; then pgrep -f -- "$pat" 2>/dev/null; return 0; fi
  if [ -n "$pidf" ] && [ -f "$pidf" ]; then
    p=$(head -c 32 "$pidf" 2>/dev/null | tr -cd '0-9')
    if [ -n "$p" ] && cf_pid_is_ours "$p" "$pat"; then echo "$p"; seen=" $p "; fi
  fi
  for p in $(pgrep -f -- "$pat" 2>/dev/null); do
    [ "$p" = "$$" ] && continue
    case "$seen" in *" $p "*) continue ;; esac
    cf_pid_is_ours "$p" "$pat" && { echo "$p"; seen="$seen$p "; }
  done
  return 0
}

cf_kill_verified() {  # cf_kill_verified PATTERN [PIDFILE]: SIGTERM, wait <=10 s, re-verify, SIGKILL leftovers
  local pat=$1 pidf=${2:-} p i left
  for p in $(cf_verified_pids "$pat" "$pidf"); do cf_pid_is_ours "$p" "$pat" && kill "$p" 2>/dev/null; done
  for i in $(seq 1 20); do
    [ -z "$(cf_verified_pids "$pat" "$pidf")" ] && return 0
    sleep 0.5
  done
  for p in $(cf_verified_pids "$pat" "$pidf"); do cf_pid_is_ours "$p" "$pat" && kill -9 "$p" 2>/dev/null; done
  sleep 1
  left=$(cf_verified_pids "$pat" "$pidf")
  [ -z "$left" ]
}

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
