# Star Party test cleanup, bash side. Usage in any test script:
#   source /workspace/astro/repo/deploy/testclean/tc.sh
#   tc_begin my-label [DIR...]     # registry + trap EXIT/INT/TERM -> cleanup runs on pass, fail, Ctrl-C, kill;
#                                  # dead runs' registries claiming DIRs are finished first
#   tc_account upx@example.com [api]  # api defaults to the live box-local api; use http://127.0.0.1:8751 for sptest
#   tc_compose sptest /workspace/astro/qa/compose.testapi.yml [more -f files]   (env TC_COMPOSE_ENV="TEST_SHA=x")
#   tc_container NAME   tc_pid PID [cmdline-substring]   tc_path PATH   tc_contents DIR   d=$(tc_mktemp)
# A SIGKILLed run is cleaned by the supervisor-start sweep (or: testclean.py sweep).
TC_PY=${TC_PY:-/workspace/astro/repo/deploy/testclean/testclean.py}
tc__finish() {
  local rc=$?
  trap - EXIT INT TERM
  if [ "${TC_KEEP:-0}" = 1 ] && [ -f "${TC_REG:-}" ]; then
    echo "testclean: TC_KEEP=1, kept for inspection; clean with: $TC_PY finish $TC_REG (the next sweep also cleans it)" >&2
  elif [ -n "${TC_REG:-}" ] && [ -f "$TC_REG" ]; then
    python3 "$TC_PY" finish "$TC_REG" --quiet && echo "testclean: OK, nothing left behind ($(basename "$TC_REG" .jsonl); refusals, if any, are in testruns/done)" >&2 \
      || echo "testclean: LEFTOVERS, see /workspace/astro/testruns/done/$(basename "$TC_REG" .jsonl).json" >&2
  fi
  exit $rc
}
tc_begin() {
  export TC_REG
  # tc_begin LABEL [DIR...]: DIRs are the dirs this run will use; a DEAD run's registry claiming any of them is
  # finished first, so it can never later wipe this run's data
  local label=${1:-run}; shift || true
  # TC_ALLOW_ROOTS="dir ..." (optional): extra allowlist roots for this run's own temp files (restricted, see CLEANUP.md)
  local ar=() r; for r in ${TC_ALLOW_ROOTS:-}; do ar+=(--allow-root "$r"); done
  TC_REG=$(python3 "$TC_PY" new --label "$label" --owner $$ "${ar[@]}" ${1:+--dirs "$@"}) || { echo "testclean: cannot create registry" >&2; exit 2; }
  trap tc__finish EXIT
  # every child's tempfile/mkdtemp/Playwright profile lands in one registered dir that the cleanup removes
  export TC_TMP; TC_TMP=$(tc_mktemp) && export TMPDIR="$TC_TMP"
  trap 'exit 130' INT
  trap 'exit 143' TERM
}
tc_add() { python3 "$TC_PY" add "$TC_REG" "$@"; }
tc_account() { tc_add account email="$1" api="${2:-http://127.0.0.1:8741}"; }
tc_compose() {
  local p=$1; shift
  local files="[" f env="{" kv
  for f in "$@"; do files="$files\"$(readlink -f "$f")\","; done; files="${files%,}]"
  for kv in ${TC_COMPOSE_ENV:-}; do env="$env\"${kv%%=*}\":\"${kv#*=}\","; done; env="${env%,}}"
  tc_add compose --json "{\"project\":\"$p\",\"files\":$files,\"env\":$env}"
}
tc_container() { tc_add container name="$1"; }
tc_pid() { tc_add pid pid="$1" ${2:+match="$2"}; }   # identity = pid + its start time (recorded now)
tc_path() { tc_add path path="$(readlink -m "$1")"; }
tc_contents() { tc_add path path="$(readlink -m "$1")" contents_only=true; }
tc_mktemp() { local d; d=$(mktemp -d "/tmp/sp-test.XXXXXX") && tc_path "$d" && echo "$d"; }
# Run a command as a child (so INT/TERM reach the trap at once) and register its process tree.
tc_run_child() { "$@" & local c=$!; tc_pid "$c"; wait "$c"; }
