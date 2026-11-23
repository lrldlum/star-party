#!/usr/bin/env bash
# sp-pytest.sh <backend dir> [pytest args]   Backend tests in the api image: no network, never the live containers,
# named container registered for cleanup (a killed `docker run --rm` client otherwise leaves the container running).
# env: MEM (docker memory cap, default 6g), CPUS (default 6), IMAGE (default repo-api:latest)
set -u
B=$(readlink -f "${1:?backend dir}"); shift
source /workspace/astro/repo/deploy/testclean/tc.sh
tc_begin "pytest-$(basename "$(dirname "$B")")"
NAME=sp-pytest-$(date +%s)-$$
tc_container "$NAME"
tc_run_child sudo -n docker run --rm --name "$NAME" --network none --cpus "${CPUS:-6}" --memory "${MEM:-6g}" --memory-swap "${MEM:-6g}" \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 ${SP_FORCE_FAIL:+-e SP_FORCE_FAIL=1} -v "$B:/srv" -w /srv "${IMAGE:-repo-api:latest}" \
  python -m pytest -q -p no:cacheprovider "$@"
