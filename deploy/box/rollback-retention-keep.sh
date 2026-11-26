#!/usr/bin/env bash
# One-step rollback of the Star Party live server from retention-keep to 5f0ef89
# (api + worker; asiair never changed). 5f0ef89 ignores RAW_KEEP_*; the 1-day rule
# returns for every party, including party 50. Restore party 50 raws from
# /workspace/astro/backups/keep-party50-ic342/ if the sweep already ran.
# Does not touch the named tunnel, cloudflared, the supervisor, or port 8791.
#
# Exact command:
#   bash /workspace/astro/deploy-tools-retention-keep/rollback.sh
set -eu
cd /workspace/astro/repo
sudo -n docker tag repo-api:5f0ef89 repo-api:latest
sudo -n docker tag repo-worker:5f0ef89 repo-worker:latest
sudo -n docker compose up -d --no-deps --no-build api worker
echo 5f0ef89eab8cc18ed48c960caa5fcd1173609c90 > /workspace/astro/live_commit.txt
echo "rolled back to 5f0ef89eab8cc18ed48c960caa5fcd1173609c90"
