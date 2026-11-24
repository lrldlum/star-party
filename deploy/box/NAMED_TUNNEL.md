# Permanent Star Party address (named Cloudflare Tunnel): plan, cutover, rollback, QA

Status: **STAGED, NOT CUT OVER.** The named tunnel has been running in parallel since Nov 24 19:01 UTC (see below).
Branch `named-tunnel` in /workspace/astro/repo-tc. Live main, tunnel.env, the supervisor, the live quick tunnel
and server.json are unchanged. Every step marked **[APPROVAL]** needs Justin's explicit OK, relayed by Chief Of
Staff.

## STAGED Nov 24 2026 (option E chosen): https://app.polaroystarparty.com
- **Domain and account:** Justin bought polaroystarparty.com in the Polaroy Cloudflare account
  (68491234e97a542136fed9baf8c95f7c). Origin cert: ~/.cloudflared/cert.pem (`cloudflared tunnel login`, 19:00 UTC).
- **Tunnel:** `starparty-box`, id **da58b7bf-65bd-443c-a8f7-32c912a535e1** (locally managed).
  - Credentials: /workspace/astro/named-tunnel/credentials.json (0600, never printed or committed).
  - DNS: `cloudflared tunnel route dns starparty-box app.polaroystarparty.com` (proxied CNAME to the tunnel; no
    other zone touched).
- **Config:** /workspace/astro/named-tunnel/config.yml (from config.yml.example; ingress app.polaroystarparty.com
  -> http://127.0.0.1:8741, then http_status:404). preflight.sh: 12 pass, 0 fail.
- **Staged process, running in parallel with the live quick tunnel** (started with setsid nohup, not by the supervisor):
  - command: `cloudflared tunnel --config /workspace/astro/named-tunnel/config.yml --edge 127.0.0.1:7844..7847 --protocol http2 --no-autoupdate run`
  - log: /workspace/astro/named-tunnel/cloudflared-named.log
  - pidfile: /workspace/astro/named-tunnel/cloudflared-named.pid
  - 4 HA connections registered (bos03, ewr07 ×2, bos03).
- **Isolation (quick mode, no tunnel.env):**
  - supervisor.sh, recover-stale-tunnel.sh and restore.sh only pgrep/pkill
    `cloudflared tunnel --url http://127.0.0.1:8741`, so they can't match or kill the staged process.
  - The watchdog, recovery and publisher read only /workspace/astro/tunnel.log; the staged process logs elsewhere.
- **Staging QA (all pass):**
  - /api/health 200 (note: `/health` is not an API route; it returns the SPA's index.html with 200)
  - web v5 at /
  - signup, discovery, join, WS hello over wss, chat both ways, WS bad token 4401, SPA catch-all
  - `?profile=` isolation
  - cleanup removed party 48 and users 77/78
  - quick tunnel still 200 afterwards

### Cutover checklist for this setup **[APPROVAL: Justin, relayed]**
Live main is `35fc9f0` (v5 + recovery hotfix). Branch `named-tunnel` already contains main (merged), so step 2
is a fast-forward.
1. **Pre-checks**
   - `deploy/box/named-tunnel/preflight.sh app.polaroystarparty.com` (in repo-tc) shows 0 fail.
   - `curl https://app.polaroystarparty.com/api/health` returns 200.
   - Record the quick tunnel PID (`pgrep -f 'cloudflared tunnel --url http://127.0.0.1:8741'`), the supervisor
     PID (/workspace/astro/supervisor.pid), the forwarder PID, and the OTA PIDs. Never touch the OTA ones.
   - Record `OLD_MAIN=$(git -C /workspace/astro/repo rev-parse HEAD)`.
   - Take a DB dump with deploy/box/db-backup.sh.
2. **Stop the supervisor loop BEFORE changing any script.** Bash reads a running script from disk as it goes, so
   merging over a running supervisor.sh can corrupt that loop.
   - `kill $(cat /workspace/astro/supervisor.pid)` stops the loop. Its `sleep` child just exits.
   - The quick cloudflared, forwarder and containers keep running; nothing watches them for these few minutes.
   **Then merge the scripts:**
   - `git -C /workspace/astro/repo merge --ff-only <named-tunnel sha>` (fetch from repo-tc first).
   - Scripts and eas.json only. api/worker images are NOT rebuilt or restarted.
   - Run `deploy/box/recover-stale-tunnel.sh selftest`; all must pass.
3. **Mode switch, with server.json held**
   - `cp deploy/box/named-tunnel/tunnel.env.example /workspace/astro/tunnel.env`. It sets TUNNEL_MODE=named,
     TUNNEL_PUBLIC_URL=https://app.polaroystarparty.com and TUNNEL_PUBLISH_HOLD=1.
   - Check that `deploy/box/recover-stale-tunnel.sh mode` prints mode=named and the config pattern.
4. **Hand the named process to the supervisor's log**
   - The staged process logs to named-tunnel/cloudflared-named.log, but recovery evidence comes from tunnel.log.
   - Run `pkill -f 'cloudflared tunnel --config /workspace/astro/named-tunnel/config.yml'`, then
     `deploy/box/recover-stale-tunnel.sh start`. It starts the same command with output to tunnel.log.
   - Wait for 4× "Registered tunnel connection" in tunnel.log, then check /api/health returns 200.
   - Only the named URL blips for a few seconds. Nobody uses it yet; server.json still points at the quick URL.
5. **Start the supervisor again** with the new scripts: `deploy/box/start-supervisor.sh`.
   - Check supervisor.log says "supervisor started". The next loop must NOT start a second named cloudflared
     (pgrep matches the existing one), and the quick cloudflared keeps running untouched.
6. **QA gate (held)**
   - Run the QA checklist below against https://app.polaroystarparty.com: `qa/smoke.mjs`, then `qa/profile.cjs`,
     then `qa/cleanup.sh`.
   - Run the resilience test: kill the named cloudflared. Within one loop the supervisor restarts it, with the same
     URL and no URL_CHANGED alert.
   - On any failure, go to Rollback.
7. **Publish server.json**
   - Delete the `TUNNEL_PUBLISH_HOLD=1` line from tunnel.env, then run `deploy/box/tunnel-watchdog.sh`.
   - Check that server-config.log says "published https://app.polaroystarparty.com", and that raw GitHub
     `starparty-config/main/server.json` has `"api": "https://app.polaroystarparty.com"`.
   - Installed apps and the Mac launcher switch on their next recovery check.
8. **Watch routine.** Update the tunnel-watch routine prompt (see the "Tunnel-watch routine prompt" section) to
   named mode: fixed URL, `--config` pattern, and any URL change counts as an alert.
9. **IPA rebuild** (needs Justin's Expo login on his Mac)
   - eas.json preview EXPO_PUBLIC_API_URL is already https://app.polaroystarparty.com on this branch.
   - Run `git archive HEAD:mobile` from main, unpack on the Mac, then
     `eas build --platform ios --profile preview --local`, then `deploy/ota/ota-publish.sh <ipa>`.
   - Submit nothing to the App Store or TestFlight.
10. **24 h later**
    - Check /api/diag/events for clients still on the quick URL. If none (or only stale), run
      `pkill -f 'cloudflared tunnel --url http://127.0.0.1:8741'`. That pattern never matches the OTA tunnel on :8892.
    - In named mode the supervisor won't restart the quick tunnel.
11. **Record:** update /workspace/astro/live_commit.txt and memory.

### Rollback (any step)
1. `rm /workspace/astro/tunnel.env`. The supervisor returns to quick mode on its next loop. If the quick tunnel
   is gone, it starts a new one, the watchdog republishes server.json, and the app follows it.
2. `pkill -f 'cloudflared tunnel --config /workspace/astro/named-tunnel/config.yml'` (or leave it running; harmless).
3. If the merged scripts misbehave: stop the supervisor first (`kill $(cat /workspace/astro/supervisor.pid)`), then
   `git -C /workspace/astro/repo reset --hard $OLD_MAIN`, then `deploy/box/start-supervisor.sh`.
4. If server.json was already published with the named URL and it fails, step 1 republishes a quick URL
   automatically. To force it: `deploy/box/tunnel-watchdog.sh`.
5. The DNS record and tunnel on polaroystarparty.com can stay. Deleting them (`cloudflared tunnel delete
   starparty-box`) is only needed to retire the setup.

## Why
Quick tunnels (`*.trycloudflare.com`) get a new random URL on every restart. A brief Cloudflare edge drop at
17:14 UTC on Nov 24 2026 knocked out both tunnels and rotated the URL again. Installed apps recover through
server.json, but only after a delay, and the old URL is dead. A named tunnel keeps the **same hostname**: cloudflared
reconnects by itself, there's no new URL, no server.json change, and nothing for the app to chase. It also gets 4 HA
connections over cf-edge-forward ports 7844–7847 (a quick tunnel is capped at 1).

## Facts checked on Nov 24 2026
- polaroytech.com: registrar **Squarespace Domains II LLC** (bought through Google Workspace, Google invoice
  5724783408). Created 2026-10-15, expires 2027-10-15, `clientTransferProhibited`. It is inside ICANN's 60-day
  new-registration transfer lock until about Dec 14 2026. **DNSSEC signed** (DS keyTag 29986, alg 8).
- Nameservers: nsc1–nsc4.squarespacedns.com (Google Cloud DNS backend).
- Records that must survive any move:
  - `@` A 185.199.108.153, .109, .110, .111 (GitHub Pages)
  - `www` CNAME lrldlum.github.io
  - `@` MX 1 smtp.google.com
  - `@` TXT "v=spf1 include:_spf.google.com ~all"
  - `google._domainkey` TXT (Google DKIM, 2048-bit)
  - `_domainconnect` CNAME _domainconnect.domains.squarespace.com (Squarespace-specific; can be dropped)
  - No `_dmarc` record and no CAA record.
- No Cloudflare account exists anywhere on the box: no ~/.cloudflared, no cert.pem, no credentials, no notes.
- A CNAME to `<uuid>.cfargotunnel.com` only works when the CNAME sits in a zone **in the same Cloudflare account**
  (Cloudflare docs, "DNS records" for Tunnel). A CNAME at Squarespace to cfargotunnel.com does NOT work.

## Options (Cloudflare docs and pricing read Nov 24 2026)
| # | Option | Cost | Sign-ins | Risk to polaroytech.com mail/site | Steps |
|---|---|---|---|---|---|
| A | Move the whole polaroytech.com zone to Cloudflare Free (nameserver change) | $0 | Cloudflare signup (email code to info@); one registrar session to change NS: Squarespace domains panel, reached from Google Admin console as the Workspace admin (no Squarespace passkey **if** the Google route works; unconfirmed) | **Medium.** All records must be copied exactly first. DNSSEC must go off; Squarespace says custom NS disables it automatically. A mistake breaks info@ email. | ~10 |
| B | Cloudflare partial (CNAME) setup | Business plan $200/mo annual ($250 monthly) | Same as A, plus payment | Low | ~8 |
| C | Delegate only `starparty.polaroytech.com` (NS records) to Cloudflare | Enterprise only (subdomain setup: Free/Pro/Business = No) | — | — | not available |
| D | Single CNAME at Squarespace to `<uuid>.cfargotunnel.com` | — | — | — | **does not work** (zone must be in the same CF account) |
| E | **New domain at Cloudflare Registrar** (e.g. a .com) used only for Star Party | .com $11.17/yr; cheaper TLDs about $5–7/yr (.fyi $5.20, .us $6.50) | Cloudflare signup (email code); card at checkout **[APPROVAL + payment]** | **None.** polaroytech.com is untouched. | ~6 |
| F | ngrok static domain | Free: 1 dev domain, 1 GB/mo out, 20k requests, browser **interstitial** (ERR_NGROK_6024) on web pages. Hobbyist $8–10/mo. Custom domain only on Pay-as-you-go ($20/mo + $0.01/active hr). | ngrok signup | None | ~5 + new agent on box |
| G | Tailscale Funnel | Free (all plans; beta) | Tailscale signup (Google/Microsoft/GitHub SSO) | None | ~6 + tailscaled (userspace) on box |
| H | Cloudflare Workers VPC (worker on workers.dev reaching the tunnel) | Free in beta | Cloudflare signup | None | **not viable here**: needs QUIC/UDP 7844 and the box is TCP-only via the egress proxy |

Notes:
- **F (ngrok):** the free interstitial breaks the web app at / for first-time browser visitors; the iPhone API
  calls would need an extra header. 1 GB/mo is low for image previews. Paid tiers still give an ngrok-branded name.
  The agent can use the box's CONNECT proxy, but that has not been tried here.
- **G (Tailscale):** the name is `<machine>.<tailnet>.ts.net` (no custom domain). Ports 443/8443/10000 only.
  Bandwidth limits can't be configured. Running tailscaled behind this box's outbound-only proxy is unverified.
- **E vs A:** E is the lowest-risk path and needs no Squarespace at all. A is on-brand and free, but it touches the
  company's mail DNS and needs one registrar session.

## What the box side needs (identical for A and E; hostname is just config)
`/workspace/astro/tunnel.env` selects the mode. Without that file, the box runs the quick tunnel exactly as today.

```
/workspace/astro/tunnel.env                    TUNNEL_MODE=named, TUNNEL_PUBLIC_URL=https://<host>
/workspace/astro/named-tunnel/config.yml       tunnel UUID, credentials-file, protocol http2, ingress <host> -> http://127.0.0.1:8741
/workspace/astro/named-tunnel/credentials.json chmod 600, never committed, never printed
```

The start command (recover-stale-tunnel.sh `start_named_tunnel`) is:
`cloudflared tunnel --config $ASTRO/named-tunnel/config.yml --edge 127.0.0.1:7844..7847 --protocol http2 --no-autoupdate run`

The supervisor re-reads tunnel.env every loop. Stale-tunnel recovery in named mode treats a public 530 (Cloudflare
1033) as evidence and waits for the same URL to answer. The watchdog writes `"mode"` into tunnel_status.json. The
publisher only accepts exactly TUNNEL_PUBLIC_URL in named mode. The OTA install-page tunnel is never matched,
because it uses a different `--url` port.

Credentials, either way:
- **Dashboard (remotely managed) tunnel:** create the tunnel in Zero Trust > Networks > Tunnels, add public hostname
  `<host>` → `http://127.0.0.1:8741`, then copy the token into a 0600 file. Run
  `named-tunnel/token-to-credentials.py <tokenfile> /workspace/astro/named-tunnel/credentials.json`. It prints only
  the UUID.
- **Locally managed tunnel:** `cloudflared tunnel login` (browser sign-in to the Cloudflare account) →
  `cloudflared tunnel create starparty` → `cloudflared tunnel route dns starparty <host>`.

## Cutover runbook **[APPROVAL: "cut over the live tunnel to <host>"]**
Precondition: the DNS/zone side is done (A or E), the hostname shows a CNAME to `<uuid>.cfargotunnel.com`, and
credentials are staged.
1. Merge `named-tunnel` into /workspace/astro/repo main (scripts only; api/worker images unchanged, no rebuild).
   Record the old main SHA.
2. Stage the files above (cp named-tunnel/config.yml.example, edit UUID/host, chmod 600 creds). **Don't** create
   tunnel.env yet. Run `deploy/box/named-tunnel/preflight.sh <host>`: every line PASS except
   "/api/health -> 530" (DNS ok, tunnel not running).
3. Note PIDs: quick cloudflared (`pgrep -f 'cloudflared tunnel --url http://127.0.0.1:8741'`), forwarder,
   supervisor, and the OTA tunnel (1791432 / http 1771185; never touch).
4. Start the named tunnel **alongside** the quick one (zero downtime):
   `cp named-tunnel/tunnel.env.example /workspace/astro/tunnel.env` (edit host; it has `TUNNEL_PUBLISH_HOLD=1`, so
   server.json stays on the quick URL during QA), then
   `deploy/box/recover-stale-tunnel.sh start`. Wait for 4× "Registered tunnel connection" in tunnel.log, and for
   `curl https://<host>/api/health` to return 200.
5. Run the QA checklist below against https://<host>. If anything fails, go to Rollback.
6. Publish: delete the `TUNNEL_PUBLISH_HOLD=1` line from tunnel.env, then run `deploy/box/tunnel-watchdog.sh` (it
   calls publish-server-config.sh). server.json now says
   https://<host>; check it on raw.githubusercontent.com. Installed apps switch on their next recovery check.
7. After 24 h with no app still on the quick URL (diag events), stop the quick tunnel:
   `pkill -f 'cloudflared tunnel --url http://127.0.0.1:8741'`. That pattern never matches the OTA tunnel.
   The supervisor won't restart it, because in named mode it only looks for the named pattern.
8. Update /workspace/astro/live_commit.txt, the tunnel-watch routine prompt (below), and memory. Build a new IPA
   with eas.json pointing at https://<host> (this branch already does; change the host if option E uses another
   name).

## Rollback (any time, takes under 1 minute)
1. `rm /workspace/astro/tunnel.env` (or set `TUNNEL_MODE=quick`).
2. `pkill -f 'cloudflared tunnel --config /workspace/astro/named-tunnel/config.yml'`
3. If the quick tunnel was already stopped: `deploy/box/recover-stale-tunnel.sh start` (new trycloudflare URL), then
   `deploy/box/tunnel-watchdog.sh` to republish server.json. The supervisor does this anyway within 5 minutes.
4. Scripts: `git -C /workspace/astro/repo reset --hard <old main SHA>` only if the merged scripts misbehave. Quick
   mode is behaviour-identical, except that api.trycloudflare.com is now ignored when picking the URL.
5. DNS (A only): leaving the Cloudflare zone in place is harmless. To undo a zone move, set the Squarespace
   nameservers back **[APPROVAL]**.

## QA checklist (standing rules; run against https://<host> and http://127.0.0.1:8741)
`node deploy/box/named-tunnel/qa/smoke.mjs <base> <tag> > out.json` covers rows 1–8. Then run
`deploy/box/named-tunnel/qa/cleanup.sh out.json` (box-local admin API, @example.com only).
1. `/api/health` returns 200 `{"ok":true,"service":"stacktogether"}`.
2. Web v5 at `/`: 200, same-origin marker, bundle 200. Unknown path returns the SPA; `/api/nope` returns a JSON 404.
3. Sign up two @example.com accounts (share_consent true).
4. Discovery: the host's new party shows in `/api/parties?status=open` for the guest.
5. Join: guest joins, member_count 2.
6. WebSocket: both sockets get `hello` with the right viewer_id over **wss://<host>** (proves WS works through the
   named tunnel).
7. Chat both ways: host→guest over REST arrives live on the guest's WS; guest→host over WS arrives live on the
   host's; both are in history.
8. WS auth frame with a bad token closes with 4401.
9. `?profile=` isolation: `node deploy/box/named-tunnel/qa/profile.cjs https://<host> <host-email>` → bob is
   signed in by Bearer; carol is signed out even with bob's cookie in the jar.
10. App follows server.json: `curl -s https://raw.githubusercontent.com/lrldlum/starparty-config/main/server.json`
    shows https://<host>; mobile `npm test` (serverConfig/tunnelFollow suites) passes; an installed old build
    switches (diag event `server_switched` or similar in /api/diag/events).
11. Resilience: `pkill -f 'cloudflared tunnel --config ...named-tunnel/config.yml'` → the supervisor restarts it
    within one loop (≤5 min), the **URL stays the same**, health 200 again, and there's no URL_CHANGED alert.
12. No user 4 / party 3 / stack fc32ed885bdb changes. The OTA tunnel PID is unchanged.

## Tunnel-watch routine prompt (Chief Of Staff edits; not done here)
- Read `"mode"` from tunnel_status.json.
- In named mode, expect `url == https://<host>` permanently. Treat **any** URL change, or a trycloudflare URL, as an
  alert.
- Match cloudflared by `cloudflared tunnel --config /workspace/astro/named-tunnel/config.yml` in named mode, or
  `cloudflared tunnel --url http://127.0.0.1:8741` in quick mode. No fixed `--edge 127.0.0.1:7844`.
- Expect the forwarder on 7844–7847.
- Never treat `api.trycloudflare.com` as a tunnel URL.

## P2-2: 15-second readiness check (branch `tunnel-ready-check`)

**Why.** In the QA gate on 2026-11-24, all 4 edge connections dropped at once ("no free edge addresses left to
resolve to"). https://app.polaroystarparty.com answered 530 / error 1033 from 19:52:54 to 19:55:08 UTC until the
5-minute supervisor loop restarted cloudflared. Afterwards `cloudflared-named.pid` still held the old pid.

**What changes.**
- **`tunnel-ready-watch.sh`** is a new loop. supervisor.sh starts it with `ensure_ready_watch` and keeps it running.
  It exits by itself when the supervisor pid is gone. In named mode, every 15 s it:
  - polls `http://<metrics>/ready`, which returns 200 while at least 1 edge connection is registered;
  - after 2 failed polls in a row, runs `recover-stale-tunnel.sh restart-ready`. This is the same kill / start /
    wait / log path as other restarts, at most one per 90 s, and a fresh start also counts;
  - starts a missing named cloudflared within one poll;
  - rewrites `cloudflared-named.pid` whenever it differs.
  
  A gap of more than 60 s between polls (a box freeze) resets the count, so cloudflared gets one more poll to
  reconnect on its own. The loop logs to supervisor.log as `READY_WATCH ...`.
- **`recover-stale-tunnel.sh`:**
  - Every named start or restart takes `$ASTRO/tunnel-restart.lock` and re-checks under it, so the supervisor, the
    recovery run and the watch can never start two cloudflareds.
  - Every start or restart writes the real pid with pgrep.
  - cloudflared and its wrapper never inherit the lock fds.
  - A restart waits for local `/ready` 200, then public 200.
  - New `restart-ready` subcommand. TUNNEL_RESTART lines can end in `reason=...`.
- **`config.yml.example`** adds:
  - `metrics: 127.0.0.1:20290` (20241–20243 are already used by the quick and OTA tunnels' default metrics);
  - `retries: 10`;
  - `grace-period: 5s` (SIGTERM exit is about 20 ms with nothing in flight).
- **Edge spread** is already handled. `cf-edge-forward.py` alternates ports 7844–7847 between region1 and region2,
  with fallback, and cloudflared's default `ha-connections` is 4. cloudflared has no per-connection colo option, and
  `--region` only narrows to a single region, so nothing else changes.

**Tests (all off-live):**
- `deploy/box/tunnel-ready-watch.sh selftest`: a fake cloudflared under /tmp; covers the decision table, missing →
  start, blip → no restart, sustained 503 → restart with a new pidfile and 1 process, kill → restart, concurrent
  starts, the lock, supervisor exit, no-metrics and quick mode.
- `deploy/box/recover-stale-tunnel.sh selftest`.
- `deploy/box/named-tunnel/qa/ready-watch-offlive.sh`: the real cloudflared binary with a throwaway config and an edge
  that refuses connections, so `/ready` really returns 503.

### Deploy (only with Justin's OK; given 2026-11-24 3:53 PM ET)
1. **Back up and record.**
   - `deploy/box/db-backup.sh`
   - `git -C /workspace/astro/repo rev-parse HEAD > /workspace/astro/named-tunnel/p22_old_main.txt`
   - `cp -p /workspace/astro/named-tunnel/config.yml /workspace/astro/named-tunnel/config.yml.pre-p22`
2. **Stop the supervisor, then merge.**
   - Stop: `kill $(cat /workspace/astro/supervisor.pid)`. Do this while it sleeps, not mid-restart. Check
     `tail supervisor.log`, then wait until `pgrep -f 'supervisor.sh loop'` is empty.
   - Merge: `git -C /workspace/astro/repo merge --no-edit tunnel-ready-check`.
   - Run `deploy/box/recover-stale-tunnel.sh selftest` and `deploy/box/tunnel-ready-watch.sh selftest`. Both must say
     all passed.
3. **Add the three keys to the live config, then restart cloudflared.**
   - Add `metrics: 127.0.0.1:20290`, `retries: 10` and `grace-period: 5s` to `/workspace/astro/named-tunnel/config.yml`
     (after `no-autoupdate`).
   - Check port 20290 is free: `ss -ltn | grep :20290` prints nothing.
   - Restart: `pkill -f 'cloudflared tunnel --config /workspace/astro/named-tunnel/config.yml'`, then
     `setsid deploy/box/recover-stale-tunnel.sh start`.
   - Expect a few seconds of 530. Then `curl 127.0.0.1:20290/ready` shows readyConnections 4 and the public
     /api/health is 200.
4. **Start the supervisor.**
   - `TZ=UTC deploy/box/start-supervisor.sh`.
   - Within one loop, supervisor.log shows `tunnel-ready-watch not running; starting it` and then
     `READY_WATCH started ...`.
   - The pidfile equals `pgrep -f 'cloudflared tunnel --config /workspace/astro/named-tunnel/config.yml'`.
5. **QA.**
   - Kill test: kill the named cloudflared and time it back to 200 on https://app.polaroystarparty.com/api/health
     (target 30–45 s).
   - Then check: the pidfile was rewritten, there is 1 process, and there is no URL_CHANGED alert.
   - Then run smoke.mjs and cleanup.sh.

### Rollback (any step fails twice, or behaviour is wrong)
1. Stop the supervisor: `kill $(cat /workspace/astro/supervisor.pid)`. The watch exits within 15 s; if it doesn't,
   `pkill -f tunnel-ready-watch.sh`.
2. `git -C /workspace/astro/repo reset --hard $(cat /workspace/astro/named-tunnel/p22_old_main.txt)`. This is
   scripts only: the api and worker images are unchanged.
3. `cp -p /workspace/astro/named-tunnel/config.yml.pre-p22 /workspace/astro/named-tunnel/config.yml`, then restart
   the named cloudflared:
   - `pkill -f 'cloudflared tunnel --config /workspace/astro/named-tunnel/config.yml'`
   - `setsid deploy/box/recover-stale-tunnel.sh start`
4. `TZ=UTC deploy/box/start-supervisor.sh`.
5. Leave tunnel.env in named mode. Deleting it (quick-tunnel fallback, see "Rollback" above) is only for a broken
   named tunnel.
