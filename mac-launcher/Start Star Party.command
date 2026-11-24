#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"

# Locate Node.js across standard macOS Apple Silicon / Intel / nvm / volta paths
NODE_BIN=""
for cand in \
  "$(command -v node 2>/dev/null || true)" \
  "/opt/homebrew/bin/node" \
  "/usr/local/bin/node" \
  "$HOME/.volta/bin/node" \
  "$HOME/.nvm/versions/node/"*/bin/node; do
  if [ -n "$cand" ] && [ -x "$cand" ]; then
    NODE_BIN="$cand"
    break
  fi
done

if [ -z "$NODE_BIN" ]; then
  echo ""
  echo "Node.js 18+ is required to run Star Party Mac Launcher."
  echo "Install it in one line with Homebrew:  brew install node"
  echo "Or download from https://nodejs.org/"
  echo ""
  read -r -p "Press Enter to close..." _
  exit 1
fi

exec "$NODE_BIN" ./server.mjs "$@"
