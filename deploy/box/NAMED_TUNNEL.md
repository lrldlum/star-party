# Permanent Star Party address (named Cloudflare Tunnel): plan, cutover, rollback, QA

Status: **PREPARED, NOT LIVE.** Branch `named-tunnel` in /workspace/astro/repo-tc. Nothing here has touched DNS,
Cloudflare, payments, or the live tunnel, supervisor, cloudflared or forwarder. Every step marked **[APPROVAL]**
needs Justin's explicit OK, relayed by Chief Of Staff.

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
