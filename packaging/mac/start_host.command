#!/bin/bash
# Start the host from the portable venv. No admin. No system changes.
set +x
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x venv/bin/python ]; then
  echo "Run setup.command first."
  exit 1
fi
export PYTHONPATH="$PWD/app:$PWD/app/backend${PYTHONPATH:+:$PYTHONPATH}"
export STARPARTY_HOME="${STARPARTY_HOME:-$HOME/Library/Application Support/StarPartyHost}"
export STACK_BACKEND="${STACK_BACKEND:-auto}"
exec ./venv/bin/python -m host.core.run
