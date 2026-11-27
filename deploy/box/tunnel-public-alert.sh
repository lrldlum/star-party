#!/usr/bin/env bash
# P2-2b: RECORD (not notify) when the public named-tunnel URL has been down for more than
# PUBLIC_ALERT_SEC (30) seconds. Does not restart anything and does NOT notify anyone by itself: it writes
# $ASTRO/tunnel_public_down.state and a TUNNEL_PUBLIC_DOWN / TUNNEL_PUBLIC_UP line to supervisor.log and
# tunnel_alerts.log. Something outside the box (e.g. the star-party-tunnel-watch routine) must read those to notify.
# (QA review_p22b_a610de3.md P2-4: the earlier header claimed an alert; nothing read it.)
# Box freeze / dead watch: a persisted status=down whose checked_at is older than PUBLIC_STALE_SEC (150; QA N8: longer than a 90 s restart-ready + a poll) is not trusted;
# the outage clock restarts at this poll (no instant bogus alert with a frozen duration).
# Certificate errors count as down (no curl -k).
#
# Usage:
#   tunnel-public-alert.sh decide <down_s> <local_code> <public_code> <already_alerted>
#       prints: <action>   action is ok | wait | alert | still_down | ignore
#   tunnel-public-alert.sh once    one poll (used by tunnel-ready-watch.sh)
#   tunnel-public-alert.sh loop    standalone 15 s loop (optional, supervisor can start it)
#   tunnel-public-alert.sh selftest
set -u
ASTRO=${ASTRO:-/workspace/astro}
SLOG=${SLOG:-$ASTRO/supervisor.log}
ALERTS=${ALERTS:-$ASTRO/tunnel_alerts.log}
STATE=${TUNNEL_PUBLIC_STATE:-$ASTRO/tunnel_public_down.state}
PUBLIC_STALE_SEC=${PUBLIC_STALE_SEC:-150}   # QA N8: >= WAIT_URL_SEC (90) + a poll, so a long restart-ready does not reset the clock
PUBLIC_ALERT_SEC=${PUBLIC_ALERT_SEC:-30}
PUBLIC_TIMEOUT=${PUBLIC_TIMEOUT:-5}
LOCAL_HEALTH_URL=${LOCAL_HEALTH_URL:-http://127.0.0.1:8741/api/health}

# shellcheck source=tunnel-mode.sh
OPS=${OPS:-$(cd "$(dirname "$0")" && pwd)}
# tunnel-mode.sh is optional for decide/selftest
if [ -f "$OPS/tunnel-mode.sh" ]; then
  # shellcheck disable=SC1091
  . "$OPS/tunnel-mode.sh"
fi

log() { echo "$(date -Iseconds) $*" >> "$SLOG"; }

# Pure decision. down_s is how long public has been non-200 (0 if this poll is 200).
# already_alerted: 1 if a DOWN line was already written for this outage.
# ignore = public failed but so did local origin (not a tunnel-path issue to alert on alone).
decide() {
  local down_s=$1 local_code=$2 public_code=$3 already=$4
  if [ "$public_code" = 200 ]; then
    echo "ok"
    return
  fi
  if [ "$local_code" != 200 ]; then
    echo "ignore"
    return
  fi
  if [ "$down_s" -lt "$PUBLIC_ALERT_SEC" ]; then
    echo "wait"
    return
  fi
  if [ "$already" = 1 ]; then
    echo "still_down"
    return
  fi
  echo "alert"
}

http_code() {
  local url=$1
  curl -s -o /dev/null -m "$PUBLIC_TIMEOUT" -w '%{http_code}' "$url" 2>/dev/null || true
}

write_state() {
  local status=$1 since=$2 now=$3 local_code=$4 public_code=$5 url=$6
  local dur=0
  if [ -n "$since" ] && [ "$since" -gt 0 ]; then
    dur=$((now - since))
  fi
  mkdir -p "$(dirname "$STATE")"
  local tmp
  tmp=$(mktemp "${STATE}.XXXX")
  cat > "$tmp" <<EOF
status=$status
since=${since:-}
checked_at=$now
duration_s=$dur
local=$local_code
public=$public_code
url=$url
alert_sec=$PUBLIC_ALERT_SEC
EOF
  mv "$tmp" "$STATE"
}

clear_state_up() {
  local now=$1 local_code=$2 public_code=$3 url=$4 duration=$5
  mkdir -p "$(dirname "$STATE")"
  local tmp
  tmp=$(mktemp "${STATE}.XXXX")
  cat > "$tmp" <<EOF
status=up
since=
checked_at=$now
duration_s=0
last_down_duration_s=$duration
local=$local_code
public=$public_code
url=$url
alert_sec=$PUBLIC_ALERT_SEC
EOF
  mv "$tmp" "$STATE"
}

# Load previous outage bookkeeping from the state file (best-effort).
# Sets: prev_status prev_since already_alerted
load_state() {
  prev_status=up
  prev_since=0
  already_alerted=0
  stale=0
  status=; since=; checked_at=; duration_s=
  [ -f "$STATE" ] || return 0
  # shellcheck disable=SC1090
  . "$STATE" 2>/dev/null || return 0
  prev_status=${status:-up}
  prev_since=${since:-0}
  stale=0
  if [ "$prev_status" = down ] && [ -n "${checked_at:-}" ] && [ $(( $(date +%s) - checked_at )) -gt "$PUBLIC_STALE_SEC" ]; then
    stale=1   # box freeze or dead watch: don't trust the old outage start
    prev_status=up; prev_since=0; already_alerted=0
    return 0
  fi
  if [ "${prev_status}" = down ] && [ -n "${prev_since}" ] && [ "${prev_since}" -gt 0 ]; then
    already_alerted=1
    # already_alerted only if we have actually crossed the threshold once.
    # 'wait' writes status=down but duration may still be < alert_sec.
    if [ "${duration_s:-0}" -lt "$PUBLIC_ALERT_SEC" ]; then
      already_alerted=0
    fi
  else
    prev_since=0
    already_alerted=0
  fi
}

once() {
  local url now local_code public_code down_s action
  now=$(date +%s)
  url=${TUNNEL_PUBLIC_URL:-}
  if [ -z "$url" ] && [ -f "${TUNNEL_ENV:-$ASTRO/tunnel.env}" ]; then
    # shellcheck disable=SC1090
    . "${TUNNEL_ENV:-$ASTRO/tunnel.env}"
    url=${TUNNEL_PUBLIC_URL:-}
  fi
  url=${url:-https://app.polaroystarparty.com}
  local_code=$(http_code "$LOCAL_HEALTH_URL")
  local_code=${local_code:-000}
  public_code=$(http_code "$url/api/health")
  public_code=${public_code:-000}

  load_state
  [ "$stale" = 1 ] && log "TUNNEL_PUBLIC state was stale (box freeze or watch stopped); outage clock restarts now"
  if [ "$public_code" = 200 ]; then
    down_s=0
  elif [ "$prev_since" -gt 0 ]; then
    down_s=$((now - prev_since))
  else
    down_s=0
    prev_since=$now
  fi
  action=$(decide "$down_s" "$local_code" "$public_code" "$already_alerted")
  case "$action" in
    ok)
      if [ "${prev_status}" = down ]; then
        local dur=0
        [ "$prev_since" -gt 0 ] && dur=$((now - prev_since))
        echo "$(date -Iseconds) TUNNEL_PUBLIC_UP duration=${dur}s local=$local_code public=$public_code url=$url" | tee -a "$SLOG" >> "$ALERTS"
      fi
      clear_state_up "$now" "$local_code" "$public_code" "$url" "${dur:-0}"
      ;;
    wait|still_down|alert|ignore)
      if [ "$public_code" != 200 ] && [ "$prev_since" -le 0 ]; then
        prev_since=$now
        down_s=0
      fi
      write_state down "$prev_since" "$now" "$local_code" "$public_code" "$url"
      if [ "$action" = alert ]; then
        echo "$(date -Iseconds) TUNNEL_PUBLIC_DOWN duration=${down_s}s local=$local_code public=$public_code url=$url" | tee -a "$SLOG" >> "$ALERTS"
      fi
      ;;
  esac
  echo "$action"
}

loop() {
  while true; do
    once >/dev/null || true
    sleep 15
  done
}

selftest() {
  local f=0
  pass() { echo "PASS $1"; }
  fail() { echo "FAIL $1"; f=$((f + 1)); }
  check() {
    local got expected label
    expected=$1; shift
    label=$1; shift
    got=$(PUBLIC_ALERT_SEC=30 decide "$@")
    [ "$got" = "$expected" ] && pass "$label ($got)" || fail "$label: got $got want $expected"
  }
  # public 200 always ok, even if we were down
  check ok "public 200" 99 200 200 1
  # public down, local 200, under 30 s: wait
  check wait "20s down, not yet" 20 200 530 0
  check wait "29s down, not yet" 29 200 000 0
  # crossed 30 s: alert once
  check alert "30s down, first alert" 30 200 530 0
  check alert "45s down, first alert" 45 200 502 0
  # already alerted: still_down (update state, no second line)
  check still_down "already alerted" 60 200 530 1
  # local origin also down: ignore (not a tunnel-only path issue)
  check ignore "local also down" 60 000 530 0
  check ignore "local 502" 60 502 530 0

  # File-level once() with stubbed curl via PATH
  local td
  td=$(mktemp -d)
  mkdir -p "$td/bin"
  cat > "$td/bin/curl" <<'EOS'
#!/usr/bin/env bash
# last arg is the URL
url=${@: -1}
if [[ "$url" == *"/api/health" && "$url" != http://127.0.0.1* ]]; then
  printf '%s' "${STUB_PUBLIC:-530}"
else
  printf '%s' "${STUB_LOCAL:-200}"
fi
EOS
  chmod +x "$td/bin/curl"
  export PATH="$td/bin:$PATH"
  # P2-3: STATE/SLOG/ALERTS were fixed when this script loaded; exporting TUNNEL_PUBLIC_STATE here had no effect and
  # step 2 overwrote the LIVE state file. Assign the globals directly and prove the real ones are untouched.
  local live_state=$STATE live_slog=$SLOG live_alerts=$ALERTS before_live
  # (supervisor.log is written by the live loop all the time, so only the state file and alerts log are compared)
  before_live=$(stat -c '%Y %s' "$live_state" "$live_alerts" 2>/dev/null; ls "$live_state" 2>&1)
  export ASTRO="$td" TUNNEL_PUBLIC_URL="https://example.test"
  STATE="$td/state" SLOG="$td/supervisor.log" ALERTS="$td/alerts.log"
  PUBLIC_ALERT_SEC=30 PUBLIC_TIMEOUT=1 PUBLIC_STALE_SEC=60
  case "$STATE" in "$td"/*) ;; *) echo "selftest: refusing to run, STATE=$STATE is not under $td"; return 1 ;; esac
  : > "$SLOG"; : > "$ALERTS"

  # 1. two early polls (down_s < 30): wait, no alert line
  STUB_PUBLIC=530 STUB_LOCAL=200 once >/dev/null
  STUB_PUBLIC=530 STUB_LOCAL=200 once >/dev/null
  if grep -q TUNNEL_PUBLIC_DOWN "$ALERTS"; then
    fail "no alert before 30s (alerts: $(cat "$ALERTS"))"
  else
    pass "no alert before 30s"
  fi

  # 2. force since= now-31 and poll -> alert
  now=$(date +%s); since=$((now - 31))
  cat > "$STATE" <<EOF
status=down
since=$since
checked_at=$now
duration_s=20
local=200
public=530
url=https://example.test
alert_sec=30
EOF
  out=$(STUB_PUBLIC=530 STUB_LOCAL=200 once)
  [ "$out" = alert ] && grep -q TUNNEL_PUBLIC_DOWN "$ALERTS" \
    && pass "alert after 31s (line: $(tail -1 "$ALERTS"))" \
    || fail "alert after 31s: action=$out alerts=$(cat "$ALERTS")"

  # 3. still down: no second DOWN line
  before=$(grep -c TUNNEL_PUBLIC_DOWN "$ALERTS" || true)
  out=$(STUB_PUBLIC=530 STUB_LOCAL=200 once)
  after=$(grep -c TUNNEL_PUBLIC_DOWN "$ALERTS" || true)
  [ "$out" = still_down ] && [ "$after" = "$before" ] \
    && pass "no duplicate DOWN line" \
    || fail "duplicate: action=$out count $before->$after"

  # 4. recovery
  out=$(STUB_PUBLIC=200 STUB_LOCAL=200 once)
  [ "$out" = ok ] && grep -q TUNNEL_PUBLIC_UP "$ALERTS" \
    && pass "UP line on recovery" \
    || fail "recovery: action=$out alerts=$(cat "$ALERTS")"

  # 5. box freeze: status=down with checked_at 2 h ago must NOT alert at once with a 2 h duration
  now=$(date +%s)
  printf 'status=down\nsince=%s\nchecked_at=%s\nduration_s=40\n' $((now - 7200)) $((now - 7100)) > "$STATE"
  : > "$ALERTS"
  out=$(STUB_PUBLIC=530 STUB_LOCAL=200 once)
  [ "$out" = wait ] && ! grep -q TUNNEL_PUBLIC_DOWN "$ALERTS" && grep -q "state was stale" "$SLOG" \
    && pass "stale state after a freeze: clock restarts, no bogus alert" || fail "freeze: action=$out alerts=$(cat "$ALERTS")"
  # 6. curl is called without -k (cert errors count as down)
  declare -f http_code | grep -q -- ' -sk' && fail "curl -k still used" || pass "no curl -k"
  # 7. the live files are untouched
  after_live=$(stat -c '%Y %s' "$live_state" "$live_alerts" 2>/dev/null; ls "$live_state" 2>&1)
  grep -q "example.test" "$live_slog" 2>/dev/null && fail "selftest line found in live $live_slog"
  [ "$before_live" = "$after_live" ] && pass "live state/log files untouched ($live_state)" || fail "LIVE FILES CHANGED"
  rm -rf "$td"
  [ "$f" = 0 ] && { echo "selftest: all passed"; return 0; } || { echo "selftest: $f failure(s)"; return 1; }
}

case "${1:-}" in
  decide) shift; decide "$@" ;;
  once) once ;;
  loop) loop ;;
  selftest) selftest ;;
  *) echo "usage: $0 decide <down_s> <local_code> <public_code> <already_alerted> | once | loop | selftest" >&2; exit 2 ;;
esac
