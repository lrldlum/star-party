#!/usr/bin/env bash
# Idempotent: install docker (engine + compose plugin) and cloudflared if they are missing.
# Prefers persisted .deb files under $ASTRO/deploy/packages (survives a box replace that wipes /usr).
# If those are absent, installs from Debian apt + Cloudflare's free GitHub .deb and saves a copy
# into the packages dir for the next wipe. Never prints secrets. Safe to run from supervisor
# every loop: it is a no-op when the binaries are already present.
set -u
ASTRO=${ASTRO:-/workspace/astro}
PKG=${ASTRO_PACKAGES:-$ASTRO/deploy/packages}
mkdir -p "$PKG"
log() { echo "[ensure-packages $(date -u +%H:%M:%SZ)] $*"; }

need_docker=0
need_cf=0
if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1 || [ ! -x /usr/sbin/dockerd ]; then
  need_docker=1
fi
command -v cloudflared >/dev/null 2>&1 || need_cf=1
[ "$need_docker" = 0 ] && [ "$need_cf" = 0 ] && exit 0

# The set docker.io + docker-compose pulled in on Debian trixie (2026-11-23).
DOCKER_PKGS="apparmor containerd criu docker-buildx docker-cli docker-compose docker.io gettext-base iptables libcompel1 libintl-perl libintl-xs-perl libip4tc2 libip6tc2 libmodule-find-perl libnet1 libnetfilter-conntrack3 libnfnetlink0 libnl-3-200 libproc-processtable-perl libprotobuf-c1 libprotobuf32t64 libsort-naturally-perl libterm-readkey-perl needrestart python3-protobuf python3-pycriu runc tini"

persist_docker_debs() {
  (cd "$PKG" && apt-get download $DOCKER_PKGS) >/dev/null 2>&1 || true
}

if [ "$need_docker" = 1 ]; then
  if ls "$PKG"/docker.io_*.deb >/dev/null 2>&1 && ls "$PKG"/docker-compose_*.deb >/dev/null 2>&1; then
    log "installing docker from $PKG"
    # shellcheck disable=SC2086
    if ! sudo -n dpkg -i "$PKG"/*.deb >/dev/null 2>&1; then
      sudo -n apt-get install -y -f >/dev/null 2>&1 || true
    fi
  else
    log "installing docker.io + docker-compose (apt); persisting debs to $PKG"
    sudo -n apt-get update -qq && sudo -n DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker.io docker-compose >/dev/null
    persist_docker_debs
  fi
  if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1 || [ ! -x /usr/sbin/dockerd ]; then
    log "docker still missing after install"
    exit 1
  fi
fi

if [ "$need_cf" = 1 ]; then
  deb="$PKG/cloudflared-linux-amd64.deb"
  if [ ! -s "$deb" ]; then
    log "downloading cloudflared (github.com/cloudflare/cloudflared release .deb) to $PKG"
    curl -fsSL -o "$deb" https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb || {
      log "cloudflared download failed"; exit 1
    }
  else
    log "installing cloudflared from $PKG"
  fi
  sudo -n dpkg -i "$deb" >/dev/null
  command -v cloudflared >/dev/null 2>&1 || { log "cloudflared still missing after install"; exit 1; }
fi
exit 0
