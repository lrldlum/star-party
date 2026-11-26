#!/usr/bin/env bash
# Read-only: run the keep-list dry-run inside the live api container. Deletes nothing.
set -eu
exec sudo -n docker exec -i repo-api-1 python - < /workspace/astro/deploy-tools-retention-keep/dry-run-keep.py
