#!/usr/bin/env bash
# Add the XISF reader to the existing Windows CPython 3.12 runtime overlay.
set -euo pipefail
target="$1/python/Lib/site-packages"
python3 -m pip install --target "$target" --no-deps --no-compile 'xisf==0.9.7'
python3 -m pip install --target "$target" --no-deps --no-compile \
  --platform win_amd64 --python-version 312 --implementation cp --only-binary=:all: \
  'lz4==4.4.5' 'zstandard==0.26.0'
