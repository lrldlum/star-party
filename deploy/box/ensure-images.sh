#!/usr/bin/env bash
# Persist or restore the Star Party docker images.
# /var/lib/docker is on the ephemeral root disk and is wiped on a box replace;
# the tarball lives on the persistent workspace disk next to the docker/cloudflared debs.
# Never rebuilds from $ASTRO/repo (that checkout may be a newer main).
#
# Usage:
#   ensure-images.sh            # load tarball if any required tag is missing
#   ensure-images.sh save [sha] # docker save | gzip atomically to stack-images.tar.gz
#   ensure-images.sh selftest   # no-op path + missing-tag path (does not delete live images)
#
# Env (tests / overrides):
#   ENSURE_IMAGES_TAGS      space-separated tags to require (default: the live set)
#   ENSURE_IMAGES_SKIP_LOAD=1  do not docker load (for the missing-tag selftest)
#   ENSURE_IMAGES_STATE     state file for once-per-state-change logging
#   STACK_IMAGES_TAR / STACK_IMAGES_SHA  override paths
set -u
# logs assume UTC (the box /etc/localtime can change under us)
export TZ=UTC
ASTRO=${ASTRO:-/workspace/astro}
PKG=${ASTRO}/deploy/packages
TAR=${STACK_IMAGES_TAR:-$PKG/stack-images.tar.gz}
SHAFILE=${STACK_IMAGES_SHA:-$PKG/stack-images.sha}
STATE=${ENSURE_IMAGES_STATE:-$ASTRO/ensure-images.state}
DEFAULT_TAGS="repo-api:latest repo-worker:latest repo-asiair:latest postgres:16-alpine cgr.dev/chainguard/minio:latest"
# shellcheck disable=SC2206
TAGS=( ${ENSURE_IMAGES_TAGS:-$DEFAULT_TAGS} )
MISSING_MSG="images missing; will not rebuild from main; load stack-images.tar.gz or build from deploy-src-<live sha>"

log() { echo "$(date -Iseconds) $*"; }

missing_tags() {
  local t
  for t in "${TAGS[@]}"; do
    sudo -n docker image inspect "$t" >/dev/null 2>&1 || printf '%s\n' "$t"
  done
}

all_present() {
  [ -z "$(missing_tags)" ]
}

live_sha() {
  if [ -s "$SHAFILE" ]; then
    awk 'NF {print $1; exit}' "$SHAFILE"
  elif [ -s "$ASTRO/live_commit.txt" ]; then
    awk 'NF {print $1; exit}' "$ASTRO/live_commit.txt"
  fi
}

note_state() {
  # Log the missing/present line only when the state changes, so supervisor's
  # 5-minute loop does not spam. A new missing set is also a state change.
  local now prev
  now=$1
  prev=$(cat "$STATE" 2>/dev/null || true)
  if [ "$prev" = "$now" ]; then
    return 0
  fi
  mkdir -p "$(dirname "$STATE")" 2>/dev/null || true
  printf '%s\n' "$now" > "$STATE"
  return 1
}

save_images() {
  local sha=${1:-$(live_sha)}
  local tmp dir
  if ! all_present; then
    log "refusing save: missing $(missing_tags | tr '\n' ' ')"
    return 1
  fi
  dir=$(dirname "$TAR")
  mkdir -p "$dir"
  tmp=$(mktemp "$dir/stack-images.tar.gz.tmp.XXXXXX")
  # same filesystem as $TAR so mv is atomic; nice 19 (this is a heavy job)
  if ! nice -n 19 sudo -n docker save "${TAGS[@]}" | gzip > "$tmp"; then
    log "docker save failed"
    rm -f "$tmp"
    return 1
  fi
  mv -f "$tmp" "$TAR"
  if [ -n "$sha" ]; then
    printf '%s\n' "$sha" > "$SHAFILE"
  fi
  log "saved $TAR ($(wc -c < "$TAR") bytes) sha=${sha:-unknown}"
}

ensure_images() {
  local miss
  if all_present; then
    if ! note_state "ok"; then
      log "images present"
    fi
    return 0
  fi
  miss=$(missing_tags | tr '\n' ' ')
  if [ "${ENSURE_IMAGES_SKIP_LOAD:-0}" != 1 ] && [ -s "$TAR" ]; then
    log "loading images from $TAR (missing: $miss)"
    if ! gunzip -c "$TAR" | sudo -n docker load; then
      log "docker load failed from $TAR"
    fi
  fi
  if all_present; then
    if ! note_state "ok"; then
      log "images loaded from $TAR"
    fi
    return 0
  fi
  miss=$(missing_tags | tr '\n' ' ')
  if ! note_state "missing:$miss"; then
    log "$MISSING_MSG"
    log "missing: $miss"
  fi
  return 1
}

selftest() {
  local td rc out
  td=$(mktemp -d /tmp/ensure-images-selftest.XXXXXX)
  export ENSURE_IMAGES_STATE="$td/state"
  export STACK_IMAGES_TAR="$td/no-such-tarball.tar.gz"
  export STACK_IMAGES_SHA="$td/sha"
  # 1. everything present -> no-op, exit 0
  if ! out=$(ensure_images 2>&1); then
    echo "FAIL: present tags should be a no-op, got: $out" >&2
    rm -rf "$td"; return 1
  fi
  echo "PASS: present tags are a no-op"
  # 2. missing fake tag, skip load (do not docker load, do not delete live images)
  ENSURE_IMAGES_SKIP_LOAD=1
  ENSURE_IMAGES_TAGS="repo-api:latest repo-ensure-images-test:fake"
  # shellcheck disable=SC2206
  TAGS=( $ENSURE_IMAGES_TAGS )
  out=$(ensure_images 2>&1) || rc=$?
  rc=${rc:-0}
  if [ "$rc" -eq 1 ] && printf '%s\n' "$out" | grep -qF "$MISSING_MSG"; then
    echo "PASS: missing fake tag exits 1 with the clear message (no live images deleted)"
  else
    echo "FAIL: missing-tag path rc=$rc out=$out" >&2
    rm -rf "$td"; return 1
  fi
  # second call should not repeat the message (state unchanged)
  out=$(ensure_images 2>&1) || true
  if printf '%s\n' "$out" | grep -qF "$MISSING_MSG"; then
    echo "FAIL: missing message was repeated on an unchanged state: $out" >&2
    rm -rf "$td"; return 1
  fi
  echo "PASS: missing message logged once per state change"
  rm -rf "$td"
  return 0
}

case "${1:-ensure}" in
  save) shift; save_images "${1:-}" ;;
  ensure|load) ensure_images ;;
  selftest) selftest ;;
  *) echo "usage: $0 [ensure|save [sha]|selftest]" >&2; exit 2 ;;
esac
