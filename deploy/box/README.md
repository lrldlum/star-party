# Box durability (Star Party backend)

This box's PID 1 is `tini` (no systemd, no cron), so the systemd units in `systemd/` are installed and
enabled in /etc/systemd/system for a systemd host but never run here. What actually runs here:

- `supervisor.sh loop` (started by `start-supervisor.sh`, pid in /workspace/astro/supervisor.pid,
  log /workspace/astro/supervisor.log). Every 5 minutes it starts dockerd, the compose stack,
  the edge forwarder (cf-edge-forward.py) and cloudflared only if they are missing, then runs
  `recover-stale-tunnel.sh` and the watchdog. It never kills or restarts the api/worker/db
  containers or the edge forwarder. A running cloudflared is restarted only when local
  `/api/health` is 200, public tunnel health has failed for 2+ consecutive checks or about
  10 minutes, and recent `tunnel.log` lines show `Tunnel not found` or no
  `Registered tunnel connection` has appeared since the last start (at most once per 15
  minutes; logged as `TUNNEL_RESTART old=... new=...`). A freshly started quick tunnel gets a NEW URL.
- `recover-stale-tunnel.sh`: the helper the supervisor calls each loop. `DRY_RUN=1` evaluates
  the decision and changes nothing; `selftest` runs stubbed decision tests and never touches
  the live tunnel; `start` is the shared quick-tunnel start command used by `ensure_cloudflared`.
- `tunnel-watchdog.sh` (read-only): newest trycloudflare URL in /workspace/astro/tunnel.log plus
  /api/health through it, compared with /workspace/astro/tunnel_url.txt. Changes and failures go to
  /workspace/astro/tunnel_alerts.log; current state in /workspace/astro/tunnel_status.json
  ({url, healthy, changed_at, checked_at}). After a tunnel restart the recover helper also
  runs the watchdog and `publish-server-config.sh` (server.json only).

After a box restart nothing starts automatically: run `deploy/box/start-supervisor.sh` (idempotent).
Containers also have `restart: unless-stopped`, so they come back whenever dockerd starts.

## Durability (after the 2026-11-21 box move wiped docker volumes)
- All persistent data is in bind mounts: `/workspace/astro/data/{pg,minio,spool}` (docker-compose.yml, override with `ASTRO_DATA`).
  pg is owned by uid 70 (postgres:16-alpine), minio by uid 65532 (chainguard nonroot), spool by root (api/worker run as root).
- `db-backup.sh` runs every supervisor loop and dumps hourly to `/workspace/astro/backups/auto/` (keeps 48). `db-backup.sh now` forces one.
- `restore.sh` (copy at `/workspace/astro/deploy/restore.sh`): one command, idempotent. Installs docker/compose/cloudflared if missing
  (`ensure-packages.sh`, using persisted debs under `/workspace/astro/deploy/packages` when present),
  brings the stack up from the bind mounts, recreates any missing empty Postgres runtime dirs, restores the newest dump only if the DB has no users, starts forwarder + tunnel + supervisor,
  prints local/tunnel health and the tunnel URL. A new quick-tunnel URL means mobile/eas.json must be updated before the next build
  (installed builds also follow `starparty-config` `server.json`).
  `docker compose up` is run without `--build`. If images were wiped, build them from the live commit (see `/workspace/astro/live_commit.txt`), not from a newer main, then `up -d --no-build`.
- `ensure-packages.sh`: idempotent install of docker.io, the compose plugin, and cloudflared. Prefers `/workspace/astro/deploy/packages/*.deb` (outside the repo, not in dist/build/.cache); otherwise Debian apt + the official Cloudflare GitHub .deb, and saves a copy there. Called by `start-supervisor.sh`, every supervisor loop, and `restore.sh`.
- `cf-edge-forward.py` is committed here and installed to /usr/local/bin by restore.sh / supervisor.sh. It listens on four
  local ports (`7844,7845,7846,7847`, alternating primary upstream across `region1` and `region2.v2.argotunnel.com:7844` with
  fallback and TCP keepalives) and `cloudflared` runs with one `--edge 127.0.0.1:<port>` per listening port plus `--protocol http2`.
  - Quick tunnels (`trycloudflare.com`) force `ha-connections=1`, so four `--edge` endpoints prevent exhausting a single-edge
    pool (`there are no free edge addresses left to resolve to`) and cut drop recovery from 1–6 min backoff to ~1–2 s.
  - A named Cloudflare Tunnel uses the same four ports. cloudflared 2026.11.1 opens four HA connections by default
    (the `--ha-connections` flag is no longer listed; metrics show `cloudflared_tunnel_ha_connections 4`). That
    covers a single-edge drop, but not a shared egress-proxy outage (P2-2b).
  - P2-2b (QA review_p22b_a610de3.md; see `named-tunnel/P22B_EDGE_DROPS.md`): the usual live drop is the egress proxy
    answering 200 to CONNECT and then closing the stream (cloudflared logs `TLS handshake with edge error: EOF`). The
    fix has four parts, all switched on by keys in `$ASTRO/tunnel.env` (absent = 0ad4ead behaviour):
    - `NAMED_CF_EDGE_PORTS=7854,7855,7856,7857`: the named tunnel uses its own forwarder, `cf-edge-forward-p22b.py`
      (installed as `/usr/local/bin/cf-edge-forward-p22b.py`; the 7844-7847 `cf-edge-forward.py` for the quick and OTA
      tunnels is unchanged). It buffers the TLS ClientHello, waits for the first upstream byte, and on 200-then-EOF
      retries with a fresh CONNECT and replays it, holding a dial at most 12 s (cloudflared gives up at 15 s). It logs
      stream closes and one failure summary per port per 10 s to its own rotating `$ASTRO/cf-edge-forward-p22b.log`.
      `supervisor.sh` checks each forwarder by its own listening ports and respawns it.
    - `NAMED_CF_RETRIES=2`: cloudflared `--retries 2` caps both of its backoff levels (per-connection 0-4 s instead of
      0-32 s, verified on the real 2026.11.1 binary; supervisor-level 0-40 s instead of 0-320 s, from source).
    - `NAMED_PATH_PROBE=1`: `tunnel-ready-watch.sh` probes the egress path (`cf-edge-forward-p22b.py probe`) while /ready
      is failing, never restarts cloudflared mid-hole (at most `PATH_HOLD_MAX` 600 s; the supervisor-loop restart has
      the same gate), and restarts it 3 s after the path is back (3-8 s in practice) if cloudflared has not reconnected
      by itself. A probe that says "down" twice >= 60 s apart while /ready stays 200 is not trusted (re-checked every
      5 min; a single early "down" just before /ready drops counts as right).
    - `NAMED_PUBLIC_ALERT=1`: the watch runs `tunnel-public-alert.sh`, which only RECORDS `TUNNEL_PUBLIC_DOWN`/`UP` lines
      and `$ASTRO/tunnel_public_down.state` (public URL down > 30 s); it notifies no one.
    With all keys unset the scripts decide exactly like 0ad4ead. cloudflared is never stopped with `pkill -f`: only
    after checking the pid is cloudflared with the exact command line (`tunnel-mode.sh cf_kill_verified`).
    Protocol stays `http2` (QUIC/UDP cannot pass the HTTP CONNECT egress proxy). Deploy and rollback:
    `named-tunnel/p22b-deploy.sh` (one tested command per step; see P22B_EDGE_DROPS.md). `SKIP_SWEEP=1` in the
    supervisor's environment skips its once-per-start test-leftover sweep (used by the deploy's supervisor restarts).

## Stable server URL (publish-server-config.sh)

Installed builds read `{"api": "https://..."}` from `EXPO_PUBLIC_CONFIG_URL` (eas.json) and switch to it when their
server stops answering, after its `/api/health` answers `{"ok": true, "service": "stacktogether"}`.
`tunnel-watchdog.sh` (every supervisor loop, 5 min) runs `publish-server-config.sh`, which validates the current
quick-tunnel URL and rewrites `$ASTRO/server-config/server.json` when it changes. To publish it, make
`$ASTRO/server-config` a clone of the public config repo (e.g. github.com/<user>/starparty-config, file
`server.json` on `main`) with push access of its own (deploy key); the script then commits and pushes.

## Permanent address (named tunnel)
Prepared, not live: see NAMED_TUNNEL.md (options, cutover/rollback runbook, QA checklist). Mode switch: $ASTRO/tunnel.env (absent = quick tunnel, unchanged).
