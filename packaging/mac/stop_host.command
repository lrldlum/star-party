#!/bin/bash
# Stop Star Party Host by the pidfile under STARPARTY_HOME. Sends SIGTERM only.
set +x
set -euo pipefail
ROOT="${STARPARTY_HOME:-$HOME/Library/Application Support/StarPartyHost}"
PIDFILE="$ROOT/host.pid"
if [ ! -f "$PIDFILE" ]; then
  echo "Star Party Host does not seem to be running."
  exit 1
fi
PID=$(tr -cd '0-9' < "$PIDFILE")
if [ -z "$PID" ]; then
  echo "The pidfile does not contain a process id."
  exit 1
fi
if ! kill -0 "$PID" 2>/dev/null; then
  echo "Star Party Host is not running."
  rm -f "$PIDFILE"
  exit 0
fi
cmd=$(ps -p "$PID" -o command= || true)
case "$cmd" in
  *StarPartyHost*|*host.core.run*|*host.uploader.run*|*ci_smoke_server*)
    ;;
  *)
    echo "The pidfile does not point at Star Party Host. Not sending a signal."
    exit 1
    ;;
esac
kill -TERM "$PID"
echo "Stop signal sent."
