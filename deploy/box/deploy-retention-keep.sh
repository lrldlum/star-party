#!/usr/bin/env bash
# Deploy retention-keep (RAW_KEEP_PARTIES=50) to the Star Party live server.
# DO NOT RUN until Justin has approved this deploy (via Chief Of Staff).
# Live must stay on 5f0ef89 until then. This script does not touch the named
# tunnel config, cloudflared, the supervisor, cf-edge-forward, or port 8791.
#
# Exact command (after approval):
#   bash /workspace/astro/deploy-tools-retention-keep/deploy.sh
set -eu
ASTRO=/workspace/astro
SRC=$ASTRO/repo-retention-keep
SHA=$(git -C "$SRC" rev-parse HEAD)
SHORT=$(git -C "$SRC" rev-parse --short=9 HEAD)
KEEP_ENV=$ASTRO/raw-keep.env
OVERRIDE=$ASTRO/docker-compose.raw-keep.yml
BASE=5f0ef89eab8cc18ed48c960caa5fcd1173609c90

echo "deploy $SHORT ($SHA)"
# Safety: this branch is 5f0ef89 plus the keep-list only; 3efdc7e must not be included.
git -C "$SRC" merge-base --is-ancestor "$BASE" HEAD
if git -C "$SRC" merge-base --is-ancestor 3efdc7e HEAD 2>/dev/null; then
  echo "refusing: 3efdc7e is an ancestor of $SHORT" >&2
  exit 1
fi
grep -qx 'RAW_KEEP_PARTIES=50' "$KEEP_ENV"
test -f "$OVERRIDE"

# 1. Backup before changing anything
TS=$(date -u +%Y%m%d_%H%M%SZ)
B=$ASTRO/backups/deploy-$SHORT-$TS
mkdir -p "$B"
cd $ASTRO/repo
nice -n 19 sudo -n docker compose exec -T db pg_dump -U stack -d stacktogether --no-owner | gzip -9 > "$B/stacktogether_pre_${SHORT}.sql.gz"
cp -a $ASTRO/live_commit.txt "$B/live_commit.txt.before"
cp -a "$KEEP_ENV" "$OVERRIDE" "$B/"
(cd "$B" && sha256sum * > SHA256SUMS && sha256sum -c SHA256SUMS)
echo "backup $B"

# 2. Tag current live images so rollback to 5f0ef89 is one command
sudo -n docker tag repo-api:5f0ef89 repo-api:pre-$SHORT
sudo -n docker tag repo-worker:5f0ef89 repo-worker:pre-$SHORT
sudo -n docker tag repo-asiair:5f0ef89 repo-asiair:pre-$SHORT || true

# 3. Build api/worker from a clean archive of this commit (nice 19, one job)
CLEAN=$ASTRO/deploy-src-$SHORT
rm -rf "$CLEAN"
mkdir -p "$CLEAN"
git -C "$SRC" archive "$SHA" | tar -x -C "$CLEAN"
cd "$CLEAN"
nice -n 19 sudo -n docker build --pull=false -t repo-api:$SHORT -t repo-worker:$SHORT .
# asiair is unchanged from 5f0ef89; do not rebuild

# 4. Swap: worker first (no api downtime; the keep list takes effect), then api
cd $ASTRO/repo
sudo -n docker tag repo-api:$SHORT repo-api:latest
sudo -n docker tag repo-worker:$SHORT repo-worker:latest
COMPOSE=(sudo -n docker compose --env-file "$KEEP_ENV" -f docker-compose.yml -f "$OVERRIDE")
"${COMPOSE[@]}" up -d --no-deps --no-build worker
"${COMPOSE[@]}" up -d --no-deps --no-build api

echo "$SHA  # live api+worker $SHORT (RAW_KEEP_PARTIES=50). Rollback: $ASTRO/deploy-tools-retention-keep/rollback.sh" > $ASTRO/live_commit.txt
echo "deployed $SHA"
echo "next: bash $ASTRO/deploy-tools-retention-keep/dry-run-keep.sh"
echo "rollback: bash $ASTRO/deploy-tools-retention-keep/rollback.sh"
