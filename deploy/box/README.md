# Box durability (Star Party backend)

This box's PID 1 is `tini` (no systemd, no cron), so the systemd units in `systemd/` are installed and
enabled in /etc/systemd/system for a systemd host but never run here. What actually runs here:

- `supervisor.sh loop` (started by `start-supervisor.sh`, pid in /workspace/astro/supervisor.pid,
  log /workspace/astro/supervisor.log). Every 5 minutes it starts dockerd, the compose stack,
  the edge forwarder (cf-edge-forward.py) and cloudflared only if they are missing, then runs the
  watchdog. It never kills or restarts a running process. A freshly started quick tunnel gets a NEW URL.
- `tunnel-watchdog.sh` (read-only): newest trycloudflare URL in /workspace/astro/tunnel.log plus
  /api/health through it, compared with /workspace/astro/tunnel_url.txt. Changes and failures go to
  /workspace/astro/tunnel_alerts.log; current state in /workspace/astro/tunnel_status.json
  ({url, healthy, changed_at, checked_at}).

After a box restart nothing starts automatically: run `deploy/box/start-supervisor.sh` (idempotent).
Containers also have `restart: unless-stopped`, so they come back whenever dockerd starts.
