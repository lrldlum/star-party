#!/usr/bin/env bash
# Run after a box restart (nothing on this box runs boot scripts: PID 1 is tini). Safe to run any time:
# it installs docker/cloudflared if they were wiped, and does nothing if the supervisor is already running.
ASTRO=${ASTRO:-/workspace/astro}
# logs, backup file names and the tunnel watchdog all assume UTC (the box's /etc/localtime can change under us)
export TZ=UTC
OPS="$(cd "$(dirname "$0")" && pwd)"
"$OPS/ensure-packages.sh" || echo "ensure-packages failed; supervisor will retry"
if [ -f "$ASTRO/supervisor.pid" ] && kill -0 "$(cat "$ASTRO/supervisor.pid")" 2>/dev/null; then
  echo "supervisor already running (pid $(cat "$ASTRO/supervisor.pid"))"; exit 0
fi
setsid nohup "$OPS/supervisor.sh" loop >/dev/null 2>&1 < /dev/null &
sleep 1; echo "supervisor started (pid $(cat "$ASTRO/supervisor.pid" 2>/dev/null))"
