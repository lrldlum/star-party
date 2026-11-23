#!/usr/bin/env bash
# sp-mobile-test.sh <mobile dir> [test files...]   Mobile unit tests (tsx --test) with automatic cleanup:
# TMPDIR points at a registered temp dir, so the rr-*/smbres-*/... dirs the tests mkdtemp go when the run ends.
set -u
M=$(readlink -f "${1:?mobile dir}"); shift
source /workspace/astro/repo/deploy/testclean/tc.sh
tc_begin "mobile-$(basename "$(dirname "$M")")"
cd "$M"
[ $# -gt 0 ] || set -- test/*.unit.test.ts
tc_run_child ./node_modules/.bin/tsx --test "$@"
