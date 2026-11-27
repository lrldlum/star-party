#!/usr/bin/env bash
# Build the Windows benchmark zip: vendors the engine modules the benchmark needs into starparty_engine/.
#   bash backend/tools/cuda_bench/build_zip.sh [out-dir]   -> <out-dir>/starparty-cuda-bench-<short sha>.zip
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../.." && pwd)
OUT=${1:-/workspace/astro/cuda-bench}
SHA=$(git -C "$REPO" rev-parse --short HEAD)
if [ -n "$(git -C "$REPO" status --porcelain -- backend/app/engine backend/tools/cuda_bench)" ]; then
  echo "refusing: uncommitted changes in backend/app/engine or backend/tools/cuda_bench (the zip is named by commit)" >&2
  exit 1
fi
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
PKG="$STAGE/starparty-cuda-bench-$SHA"
mkdir -p "$PKG/starparty_engine"
cp "$HERE"/{benchmark.py,setup.ps1,setup.bat,run_benchmark.bat,README.txt,requirements-win.txt} "$PKG/"
for m in align debayer fitsio gpu integrate preempt stars; do
  cp "$REPO/backend/app/engine/$m.py" "$PKG/starparty_engine/"
done
cat > "$PKG/starparty_engine/__init__.py" <<PY
"""Star Party stacking engine modules vendored from backend/app/engine at $SHA (for the CUDA benchmark only)."""
PY
printf 'Star Party CUDA benchmark\ncommit %s (branch cuda-stacker)\nbuilt %s\n' "$SHA" "$(date -u +%Y-%m-%dT%H:%MZ)" > "$PKG/VERSION.txt"
# Windows line endings for the scripts and text files
for f in setup.bat run_benchmark.bat setup.ps1 README.txt VERSION.txt requirements-win.txt; do
  sed -i 's/\r$//; s/$/\r/' "$PKG/$f"
done
mkdir -p "$OUT"
rm -f "$OUT/starparty-cuda-bench-$SHA.zip"
(cd "$STAGE" && python3 -c "
import os, sys, zipfile
root = 'starparty-cuda-bench-$SHA'
with zipfile.ZipFile(sys.argv[1], 'w', zipfile.ZIP_DEFLATED) as z:
    for d, _, fs in os.walk(root):
        for f in sorted(fs):
            z.write(os.path.join(d, f))
" "$OUT/starparty-cuda-bench-$SHA.zip")
sha256sum "$OUT/starparty-cuda-bench-$SHA.zip"
