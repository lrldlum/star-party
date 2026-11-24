# P2-2b: named-tunnel edge drops (~2 min public outages)

**Date:** 2026-11-24 22:52 UTC  
**Branch:** `tunnel-edge-resilience` `2300708` (`2300708a760f5abe20c8d1614a7a1dad492df519`) off main `0ad4ead`, worktree `/workspace/astro/repo-p22b`  
**Status:** root cause found (read-only on live). Fix built and tested off-live. **Not deployed.** Live deploy needs Justin's own OK.  
**Never printed:** tunnel credentials, tokens, or secrets.

## Plain-English summary for Justin

The public site at app.polaroystarparty.com goes down for about two minutes whenever the box's only path out to Cloudflare hiccups. That path is a local proxy the box has to use because it is not allowed to reach the internet directly. The hiccup usually lasts about a minute and a half (the proxy has a 90-second grace when its own upstream client drops). Sometimes the box is also overloaded, or the host snapshots the virtual machine, which tears the path down. Restarting the tunnel program does not help until that path is back, and then the program waits even longer before trying again. The fix, which is built and tested but not live, keeps retrying that path in the background so the site comes back a couple of seconds after the path does, instead of half a minute later, and writes an alert if the public site is down for more than 30 seconds. A second copy of the tunnel on your Mac would only help if that Mac can reach the app running on this box, which it currently cannot, so nothing was set up there. None of this goes live without your OK.

---

## Root cause

The failure is **the box egress path behind `cf-edge-forward.py`**, not Cloudflare's edge as a whole, and not a bug in the /ready watch.

All four local forwarder ports (7844–7847) send `HTTP CONNECT region1|region2.v2.argotunnel.com:7844` through **one** proxy: `127.0.0.1:8791` (`sand-egress-tunnel` server, PID 5560 since 2026-11-23 13:24 UTC). Box DNS for those hostnames is a sinkhole (`198.18.0.1`), which is why the forwarder exists. There is no second egress path. When 8791 EOFs or black-holes CONNECT, **both regions fail together**, so region failover cannot help. The live forwarder only logs the last failed target, only on CONNECT failure (not mid-stream EOF), and on failure it immediately closes the accepted client. cloudflared then sees `TLS handshake with edge error: EOF` and enters its reconnect sleep ("Retrying connection in up to 8s/16s/32s"). That sleep is why a ~90 s path hole becomes a ~2 minute public outage, and why a /ready restart cannot shorten it.

`/tmp/egress-tunnel.log` is mode 0600, owner `sand-host`, and was **not readable** from this investigation. Evidence below is from tunnel.log, the forwarder log, supervisor.log, dmesg, `/tmp/sand-box-telemetry.log`, and world-readable status files.

### Why ~100 s (and not a Cloudflare-wide outage)

1. **Egress desktop path grace is 90 s.** Telemetry events `{"event":"disconnect","graceS":90,"kind":"egress_tunnel_desktop"}` (77 disconnects in this boot). When the host-side egress client drops, CONNECT through 8791 EOFs or hangs until the client is back.
2. **cloudflared backoff on top.** After a restart at 21:52:44 UTC, handshakes EOF'd, then `Retrying connection in up to 32s`, then **exactly 60 s of silence** until the first successful register at 21:53:54 UTC.
3. **Cloudflare API was reachable while the tunnel path was not.** At 21:52:54 UTC the new cloudflared precheck said:
   - DNS to `127.0.0.1:7844–7847`: PASS (local only; meaningless for the real edge)
   - UDP/QUIC to those ports: FAIL (expected; the forwarder is TCP-only)
   - TCP/HTTP2 to all four ports: FAIL, "HTTP/2 connection is blocked or unreachable"
   - `api.cloudflare.com:443`: **PASS**
   So general HTTPS egress to Cloudflare still worked; CONNECT to `*:7844` (argotunnel) did not. This is the local proxy/forwarder path, not a Cloudflare-wide outage.
4. **Direct proof of CONNECT EOF.** Live forwarder log, one line, during the 20:50 overload:
   `2026-11-24T20:47:35Z port 7847 forward error: proxy CONNECT region1.v2.argotunnel.com:7844 failed: b''`
   Empty response after CONNECT — the proxy accepted TCP and closed. That is the last target (region2 is primary on 7847, so region2 had already failed too; the old code only logs the last error). No other CONNECT errors were logged all day because mid-stream EOFs are not logged.

### Timeline of the listed drops (UTC)

| Event | What happened | Public impact |
|---|---|---|
| **13:23** | Then-public *quick* tunnel (HA=1). Lost `connIndex=0` at 13:23:37; TLS EOF 13:23:44–13:23:51; no re-register until 13:58:00. Named tunnel was not public yet. | Quick-URL issue, not today's named URL. |
| **19:52** | All 4 named connections closed at 19:52:54. 33 TLS EOFs through 19:53:26. One register at 19:54:06 (72 s). Supervisor restarted the process at 19:55:04; four registers 19:55:05–19:55:08. `/ready` watch did not exist yet. | ~2 min 14 s (until the process restart finished). |
| **20:25** | All 4 closed at 20:25:51. One register 15 s later, then flapping; handshake EOFs into 20:34. Box SAND supervisor `status_stale` at 20:29:20, then `startup_status_timeout` every ~2 min through 20:54:10. memAvailable ~700 MB. | Path flapping during box pressure; not a clean 100 s hole. |
| **20:50** (known overload) | Forwarder CONNECT EOF 20:47:35. Connections lost 20:48:48. TLS EOFs until 20:55:08. **OOM killer 20:55:05–20:55:20** (chrome, then qemu-system-x86). TUNNEL_RESTART 20:55:34; four registers immediately. | Outage until the OOM / restart (~7 min from first loss to registers). This one is box memory, not only the 90 s grace. |
| **21:52** (QA) | All 4 closed 21:52:09. Watch fail 1 at 21:52:23, restart at 21:52:38 (new process 21:52:44, metrics `:20290`). Precheck at 21:52:54: HTTP/2 blocked, API ok, then 32 s backoff. **dmesg 21:53:33: `random: crng reseeded due to virtual machine fork`**, plus `virtio_balloon: Out of puff`. First register 21:53:54 (105 s after the drop). Public health 200 at 21:54:06. | **1 min 51 s** public down. Watch worked (detect 14 s, restart 29 s). The edge path, then the 32–60 s backoff, set the length. The VM fork sits in the middle of that window. |
| **22:34** (after QA, also observed) | `/tmp/sand-egress-tunnel-client` *born* 22:34:40 (content `1` = client connected). All 4 lost 22:34:37. Watch `/ready=503` at 22:34:49. First registers 22:34:55 (18 s — path came back fast). A second named process started 22:34:57; `already connected to this server` / `no free edge addresses` / `dup_edge_conn` on conn 3 until 22:35:55. | Short public dip (~18 s) plus a delayed 4th HA connection because two connectors overlapped on `127.0.0.1`. |

### CoS angles

**ha-connections.** Named cloudflared opens **4** HA connections (live `/ready` at 22:38 UTC: `readyConnections: 4`; `cloudflared_tunnel_ha_connections 4`; locations bos03, ewr16, bos04, ewr07, all `protocol=http2`). cloudflared 2026.11.1 no longer lists `--ha-connections` in `--help`; the default is already 4. Four connections save a *single* edge drop (13:23-style on a named tunnel would stay up). They do **not** save a shared 8791 failure: all four go through the same proxy and drop together (19:52, 21:52, 22:34).

**Protocol: http2 vs quic.** `protocol: http2` is already forced in `config.yml` and on the command line, and it is the **correct** choice. The egress proxy is HTTP CONNECT (TCP only). Direct QUIC/UDP 7844 cannot be used (Workers VPC was already rejected for the same reason). Prechecks always report `QUIC connection failed` on 127.0.0.1:7844–7847. Chrome on the box is also started with `--disable-quic`. Forcing `quic` would make the tunnel fail to come up at all. Keep `http2`. The named start was missing `--no-prechecks` (quick already has it); during 21:52 the precheck ran, reported "critical failures", and still continued. The branch adds `--no-prechecks` so a down path does not waste that cycle.

**edge-ip-version.** Flag exists (`auto` / `4` / `6`, default `auto`). It has **no effect here**: cloudflared is told `--edge 127.0.0.1:7844` etc., and box DNS for `region*.v2.argotunnel.com` is `198.18.0.1`. Real A/AAAA lookups happen only inside the egress proxy when it handles CONNECT. Setting `edge-ip-version: 4` in config.yml would not change failover. IP-level failover has to be done by racing CONNECT to region1 and region2 (done in the branch) and by the proxy itself.

**Keepalives.** The live forwarder already sets TCP keepalive idle 30 s, interval 10 s, count 3 (~60 s to declare a dead peer). Origin keepalives in cloudflared (`--proxy-tcp-keepalive` 30 s, `--proxy-keepalive-timeout` 1m30s) only affect 127.0.0.1:8741, not the edge path. The branch tightens forwarder keepalive to idle 10 s, interval 5 s, count 3 (~25 s), and, more importantly, **does not immediately EOF the client** when CONNECT fails.

**Box network.** `enp0s3` is 172.30.0.2/24, default route 172.30.0.1. Resolver is 10.0.0.2. Policy rules send RFC1918 and 10.0.0.2 to main; everything else is still this default route, but hostname resolution of the public internet is intercepted (198.18.0.1). ICMP proxy in cloudflared is disabled (not in the ping group). The 20:50 event is a real box-memory failure (OOM). The 21:52 event also has a **host VM fork** in dmesg. Those are box/host issues that take the egress client with them.

**Secondary issue (not the 100 s hole):** because every `--edge` is `127.0.0.1`, a reconnect or a second cloudflared can hit `already connected to this server` / `there are no free edge addresses left to resolve to` / metrics `dup_edge_conn`. Seen at named start (19:28) and at 22:35 when two named processes overlapped. This can delay the 4th HA connection; it is not what holds the public URL down for 2 minutes (one healthy connection is enough for `/ready` and for traffic).

### Reproducing check (off-live)

`deploy/box/test_cf_edge_forward.py::TestBlackholeRecoveryBeforeAfter` opens a mock 8791 that EOFs CONNECT for **100 s** (same as the 20:47:35 empty CONNECT response), then starts returning 200.

| Mode | How | Time until success | Time after the path returned |
|---|---|---|---|
| **BEFORE** (live behaviour) | `retry_budget=0` (one-shot CONNECT, client closed on EOF) + a cloudflared-like 2/4/8/16/32 s reconnect loop | **126.0 s** | **26.0 s** |
| **AFTER** (this branch) | hold the accepted client, 2 s CONNECT timeout, race both regions, 120 s retry budget | **102.1 s** | **2.1 s** |

The 100 s hole itself cannot be shortened from this process (that is the host egress client). The fix removes the extra 26 s of reconnect sleep. On live, that leftover sleep has been 32–60 s (21:52). Results: `/tmp/p22b_blackhole_results.json`.

Shorter unit tests also cover: legacy one-shot close on EOF, same-client recovery after a 2 s hole, region race, client hangup stopping retries, existing multi-port fallback, and `tunnel-public-alert.sh` / `tunnel-ready-watch.sh` / `recover-stale-tunnel.sh` selftests (all passed).

---

## What the branch changes (off-live only)

Worktree `/workspace/astro/repo-p22b`, branch `tunnel-edge-resilience`.

- **`cf-edge-forward.py`:** CONNECT timeout default 3 s (`CF_FWD_CONNECT_TIMEOUT`); race both regions (`CF_FWD_RACE`, default on); retry with backoff for 90 s (`CF_FWD_RETRY_BUDGET`) while holding the client socket; log every failed target and `upstream ready after Xs`; keepalive idle 10 s. `retry_budget=0` restores today's one-shot behaviour.
- **`tunnel-public-alert.sh`:** when the public `/api/health` is non-200 for more than 30 s **and** local origin is 200, log `TUNNEL_PUBLIC_DOWN duration=…s local=200 public=530 url=…` to `supervisor.log` and `tunnel_alerts.log`, and write `/workspace/astro/tunnel_public_down.state` for the tunnel-watch routine. `TUNNEL_PUBLIC_UP` on recovery. Does not restart anything. Hooked from `tunnel-ready-watch.sh` (`PUBLIC_ALERT=0` in that selftest so it never probes the live URL).
- **`recover-stale-tunnel.sh`:** named start now includes `--no-prechecks`, matching the quick tunnel.
- **Not done, by design:** no second connector was set up on Justin's M1 Mac (see below). No live restart, kill, or reconfigure.

---

## Second connector on Justin's M1 Mac (option only — not set up)

Cloudflare named tunnels support multiple connectors on the same tunnel ID. If one connector's egress dies, Cloudflare can send traffic to the other, which would have turned today's 8791 holes into non-events.

What it would take:

1. Install `cloudflared` on the Mac (Homebrew or the official pkg).
2. Copy the named-tunnel credentials (currently `/workspace/astro/named-tunnel/credentials.json`) onto the Mac and lock them down. This is a secret. Do not put it in chat or in a public repo.
3. A config with the same tunnel UUID and hostname, `protocol` whatever the Mac's network allows (quic is fine on a normal home/office net), and **an origin that can reach the live API** at the box's `http://127.0.0.1:8741`.
4. That last point is the blocker: the Mac cannot reach 127.0.0.1:8741 on the box. The box has restricted ingress/egress. A Mac connector would need a *second* path into the origin (SSH tunnel, VPN, Tailscale, or moving the API). Building that path is its own project and would still need Justin's OK. Running a Mac connector whose origin is the public URL would loop.
5. If the origin problem were solved: `cloudflared tunnel run` on the Mac as a LaunchAgent, then verify two connectors in the Cloudflare dashboard and that killing one (or a box egress blip) leaves the public URL up.

Nothing of this was installed or configured.

---

## Live deploy plan (needs Justin's explicit OK)

This approval must be Justin's own words (or a card, as with the 4:34 PM ET web-app rebuild). It does **not** cover the feature branch, a Play/App Store submit, or stopping the leftover quick tunnel.

**Do not** kill or reconfigure CoS's OTA tunnel (cloudflared PID that serves `:8892`) or the leftover quick tunnel. **Do not** run kill tests. Take a pre-change PID snapshot and a copy of the live scripts.

### Step 0 — backup (no downtime)

```bash
ts=$(date -u +%Y%m%dT%H%M%SZ)
bak=/workspace/astro/named-tunnel/p22b-rollback-$ts
mkdir -p "$bak"
cp -a /usr/local/bin/cf-edge-forward.py "$bak/"
cp -a /workspace/astro/repo/deploy/box/{cf-edge-forward.py,tunnel-ready-watch.sh,recover-stale-tunnel.sh,supervisor.sh,tunnel-public-alert.sh} "$bak/" 2>/dev/null || true
# record pids only
ps -o pid,lstart,cmd -p 1754528,$(pgrep -f 'cf-edge-forward.py' | tr '\n' ',' | sed 's/,$//') \
  $(pgrep -f 'cloudflared tunnel --config /workspace/astro/named-tunnel' | paste -sd, -) \
  $(pgrep -f 'tunnel-ready-watch.sh loop' | paste -sd, -) \
  > "$bak/pids.txt"
curl -s -m 3 http://127.0.0.1:20290/ready > "$bak/ready-before.json"
```

Install branch files into `/workspace/astro/repo` (or point `$OPS` at the worktree) **without** restarting processes yet:

```bash
# copy new scripts into the live repo deploy/box/ (or leave OPS on the worktree)
cp /workspace/astro/repo-p22b/deploy/box/cf-edge-forward.py \
   /workspace/astro/repo-p22b/deploy/box/tunnel-ready-watch.sh \
   /workspace/astro/repo-p22b/deploy/box/recover-stale-tunnel.sh \
   /workspace/astro/repo-p22b/deploy/box/tunnel-public-alert.sh \
   /workspace/astro/repo/deploy/box/
```

### Step 1 — watch + alert only (no tunnel downtime)

```bash
# Install is already in repo. Restart only the watch (supervisor will also respawn it).
kill -TERM "$(cat /workspace/astro/tunnel-ready-watch.pid)"   # does not touch cloudflared or the forwarder
# start immediately rather than waiting for the 5 min supervisor loop
setsid nohup /workspace/astro/repo/deploy/box/tunnel-ready-watch.sh loop >/dev/null 2>&1 < /dev/null &
# confirm a new READY_WATCH started line in supervisor.log and that named /ready is still 200
```

Expected downtime: **none**. Rollback: restore the old `tunnel-ready-watch.sh` and repeat the same watch restart.

### Step 2 — forwarder (choose one; this is the part that can blip the public URL)

**Option B (recommended): do not restart the live forwarder on 7844–7847.** OTA (`--edge 127.0.0.1:7844`) and the leftover quick tunnel stay on the existing process (PID 1754528).

```bash
# start a *second* forwarder, new code, unused ports
cp /workspace/astro/repo-p22b/deploy/box/cf-edge-forward.py /usr/local/bin/cf-edge-forward.py
# the running 1754528 still has the old code in memory; leave it alone
setsid nohup env CF_FWD_PORTS=7854,7855,7856,7857 \
  python3 /usr/local/bin/cf-edge-forward.py >> /workspace/astro/cf-edge-forward-p22b.log 2>&1 < /dev/null &
echo $! > /workspace/astro/cf-edge-forward-p22b.pid
ss -ltn | grep -E '785[4-7]'   # must show 4 listeners

# restart *named* cloudflared only, pointed at the new ports
# (recover-stale-tunnel.sh start, with CF_EDGE_PORTS override)
# This uses the existing restart-ready path (same as the watch), so the 90 s min-gap may apply.
# If /ready is currently 200, call restart-ready only with Justin's OK for this blip.
CF_EDGE_PORTS="7854 7855 7856 7857" CF_EDGE_FORCE_ALL=1 \
  /workspace/astro/repo/deploy/box/recover-stale-tunnel.sh restart-ready "p22b_edge_resilience"
```

Expected named-URL downtime: **about 5–20 s** if the egress path is healthy (22:34 re-registered in 18 s). Worst case: if a 90 s egress hole is in progress, the same ~2 min outage as today until the path is back, then ~2 s (new) rather than ~26–60 s.  
OTA and the leftover quick tunnel: **no change**.  
Rollback: `CF_EDGE_PORTS="7844 7845 7846 7847" CF_EDGE_FORCE_ALL=1 recover-stale-tunnel.sh restart-ready "p22b_rollback"` (named goes back to the old forwarder). Then stop the 7854–7857 process only.

**Option A (simpler, not preferred):** replace `/usr/local/bin/cf-edge-forward.py`, SIGTERM PID 1754528, start one new forwarder on 7844–7847, let named/quick/OTA all reconnect. Expected public + OTA blip **5–20 s** (healthy path). This *does* briefly drop CoS's OTA tunnel even though we do not kill its PID. Only use this if Justin explicitly accepts an OTA blip.

### Step 3 — smoke (after either option)

- `curl -s -m 5 http://127.0.0.1:20290/ready` → 200, `readyConnections` ≥ 1 (want 4).
- `curl -s -m 10 -o /dev/null -w '%{http_code}\n' https://app.polaroystarparty.com/api/health` → 200.
- Local origin `http://127.0.0.1:8741/api/health` still 200 (unchanged).
- Confirm OTA's cloudflared PID is still the same process (Option B) or has re-registered (Option A).
- Confirm no `TUNNEL_PUBLIC_DOWN` remains after recovery; clean any test party/user if a smoke login is used (`@example.com` only).
- Do **not** run kill/restart tests on live.

### Rollback (full)

1. Named back to 7844–7847 (Option B) or restore `$bak/cf-edge-forward.py` to `/usr/local/bin` and restart that one process (Option A).
2. Restore old `tunnel-ready-watch.sh` / `recover-stale-tunnel.sh` in the live repo and restart only the watch.
3. Leave tunnel.env in named mode. Do not delete it. Do not touch server.json, credentials, or the OTA/quick PIDs unless Justin says so.
4. Expected rollback downtime: same 5–20 s named blip (Option B) or named+OTA+quick blip (Option A).

---

## Evidence index (read-only)

- QA: `/workspace/reviewer/starparty/qa_ipa_0ad4ead.md` (P2-2 / P2-2b)
- Forwarder log: `/workspace/astro/cf-edge-forward.log` (CONNECT EOF at 20:47:35Z)
- Shared tunnel log: `/workspace/astro/tunnel.log`
- Watch / restarts: `/workspace/astro/supervisor.log`, `/workspace/astro/tunnel_alerts.log`
- Telemetry (egress disconnect `graceS=90`, supervisor_restart `at=` timestamps): `/tmp/sand-box-telemetry.log`
- Egress client flag: `/tmp/sand-egress-tunnel-client` (born 22:34:40 UTC)
- dmesg: OOM 20:55:05–20:55:20; `crng reseeded due to virtual machine fork` 21:53:33
- Off-live numbers: `/tmp/p22b_blackhole_results.json`
- Unreadable, noted: `/tmp/egress-tunnel.log` (0600 sand-host)

## What this does not fix

- The 90 s egress-client grace, VM forks, or box OOMs themselves (those are host/box limits).
- Overlapping named processes causing `dup_edge_conn` on the 4th connection (avoid double starts; the 90 s min-gap already helps).
- The leftover quick tunnel, or OTA's use of the same 7844 port (left alone).
