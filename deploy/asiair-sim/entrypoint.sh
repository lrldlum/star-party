#!/bin/sh
set -eu
mkdir -p \
  "/share/Autorun/Light/M42" \
  "/share/Autorun/Dark" \
  "/share/Autorun/Flat" \
  "/share/Autorun/Bias" \
  "/share/Plan/Light/M42"
chmod -R a+rX /share || true
exec smbd -F --no-process-group --debug-stdout
