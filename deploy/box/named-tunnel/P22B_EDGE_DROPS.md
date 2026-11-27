# P2-2b: named-tunnel edge drops — rework after QA CHANGES REQUIRED (review_p22b_a610de3.md)

**Updated:** 2026-11-27 UTC · **Branch:** `tunnel-edge-resilience` (worktree `/workspace/astro/repo-p22b`), on top of `a610de3`
**Status:** built and tested OFF-LIVE only. **Not deployed.** The live deploy needs Justin's own OK.
The first version (a610de3) and its long incident timeline: `git show a610de3:deploy/box/named-tunnel/P22B_EDGE_DROPS.md`.
Never printed: tunnel credentials, tokens or secrets.

## Plain-English summary for Justin

The site drops for a minute or two (sometimes much longer) because the box's single route out to Cloudflare goes dark
for a while. The usual way it fails is sneaky: the route says "connected" and then hangs up. Two things made the
outages longer than the dark spell itself: the tunnel program waits longer and longer between retries, and our own
watchdog restarted it while the route was still dark, which reset it into an even slower retry cycle. The fix: a new
forwarder for the permanent address that quietly retries the "connected-then-hung-up" case, a cap on the tunnel
program's retry wait, and a watchdog that checks the route first, never restarts during a dark spell, and restarts
right away when the route is back. It also records when the public site has been down for more than 30 seconds.
Box freezes themselves (the box pausing for 20-50 minutes) can't be fixed from inside the box.

## Root cause (corrected per QA)

- **One egress path.** All forwarder ports CONNECT through the single box egress proxy `127.0.0.1:8791`; all 4 HA
  connections die in the same second (Nov 24: 19:52, 21:52, 22:34, 23:08, 23:48, 00:00; Nov 27: 03:01, 05:51, 08:49,
  10:08, 11:07, 12:09).
- **The usual failure is 200-then-EOF**, not a CONNECT failure: the proxy answers `200` and closes the stream before the
  first byte. cloudflared logs `TLS handshake with edge error: EOF` / `connection with edge closed`; the live forwarder
  logs nothing (it only logs CONNECT failures; `cf-edge-forward.log` has no lines on Nov 27).
- **Hole length is not measured as 90 s.** `graceS:90` is a proxy setting. Bounded holes: ≤18 s to ~105 s; short holes
  self-heal in ~12 s if cloudflared is left alone.
- **Amplifiers we control:** (a) cloudflared's two backoff levels (per connection 0–32 s, supervisor 0–320 s);
  (b) restarts issued while the path is still dark: the watch (21:52, 23:08, 23:49 on Nov 24; 08:50, 10:08 on Nov 27,
  both right after a box-freeze gap of 2741 s / 2842 s) and the supervisor loop (09:18:46, 10:47:07 on Nov 27,
  seconds after the watch's own restart).
- **Not controllable from the box:** host VM-fork pauses and box freezes. On Nov 27 tunnel.log is silent from 08:50:15
  to 09:18:43 (the box itself was frozen); registration took 1–3 s once it thawed.

## What changed (all opt-in via `$ASTRO/tunnel.env`; without the keys the scripts behave as before)

| QA item | Fix | Test (fails before, passes after) |
|---|---|---|
| P1-1 200-then-EOF | New `cf-edge-forward-p22b.py` (named tunnel only): buffers the client's ClientHello, CONNECTs, replays it, waits for the **first upstream byte**; EOF/timeout before it = failed attempt, retried with a fresh CONNECT, alternating region1/region2 | `test_p1_1_replay_after_200_then_eof`, `test_retries_alternate_regions` |
| P1-2 hold vs 15 s dial deadline | Hold capped at 12 s. `NAMED_CF_RETRIES=2` → `cloudflared --retries 2` (real binary: per-connection wait "up to 2s/4s", max gap 4.0 s vs 32 s default; process keeps running). Path-aware watch (below) | `test_p1_2_hold_capped_under_cloudflared_deadline`; watch selftest 2k; real-binary run |
| P1-2 restart mid-hole | `tunnel-ready-watch.sh` probes the path (`cf-edge-forward-p22b.py probe`: ≤1 CONNECT per region + TLS ClientHello) only while /ready ≠ 200; holds while dark (polls every 5 s); restarts 5 s after the path returns if cloudflared hasn't reconnected; probe error ⇒ old rule. The supervisor-loop restart (`recover-stale-tunnel.sh run`) has the same gate and skips if /ready is already 200 | decide table rows (a610de3 returns `restart` for `down`), selftest 2k/2l, `p22b-selftest.sh` gate tests |
| P1-3 ports not persisted | `NAMED_CF_EDGE_PORTS` read from tunnel.env on every named start (supervisor, watch, restart-ready); falls back to 7844–7847 (logged) if the p22b forwarder isn't listening | `p22b-selftest.sh` (kill/start, restart-ready, fallback, rollback) |
| P1-4 ambiguous supervisor check | `supervisor.sh` checks each forwarder by its own listening ports, own pidfile, own script | `p22b-selftest.sh` (either one killed → respawned); a610de3's `pgrep` returns 0 with only the live 7844 forwarder running |
| P2-1 zombie retries | ClientHello consumed, FIN detected with `recv()==b''`; ≤32 held clients | `test_p2_1_stop_when_client_gone` (a610de3: 4 CONNECTs after close), `test_p2_1_concurrency_cap` |
| P2-2 budget vs holes | No long budget any more: hold 12 s per dial; long holes are covered by the watch | as P1-2 |
| P2-3 selftest wrote live state | Selftest assigns STATE/SLOG/ALERTS itself and refuses to run otherwise; asserts the real files untouched | alert selftest (a610de3 leaves `tunnel_public_down.state` in a fake ASTRO root; new leaves nothing) |
| P2-4 alert goes nowhere | Claim dropped: the script RECORDS (`TUNNEL_PUBLIC_DOWN`/`UP` lines + state file) and notifies no one; a routine must read it. Stale state after a freeze resets the clock; runs on every named poll; no `curl -k` | alert selftest 5–7 |
| P3-1 `--no-prechecks` | Removed from the named start | `p22b-selftest.sh` |
| P3-2 logging | Per-stream close line (`closed_by=upstream` = mid-stream EOF), one failure summary per port per 10 s naming `200-then-EOF`, own rotating log (5 MB × 3) | `test_p3_2_*` |
| P3-3 per-recv timeout | One monotonic deadline per CONNECT exchange | `test_p3_3_connect_deadline_is_total` |
| P3-4 fails-before on old code | All forwarder tests are black-box (subprocess), run against 0ad4ead, a610de3 and the new file | matrix below |
| P3-5 install over the live file | New file `/usr/local/bin/cf-edge-forward-p22b.py`; `cf-edge-forward.py` reverted byte-for-byte to 0ad4ead (OTA + quick tunnel keep the old code) | `p22b-selftest.sh` |

Mid-stream EOF on an *established* edge connection cannot be replayed (TLS state); it is now logged
(`closed_by=upstream`), and cloudflared's next dial is the one that gets held and replayed.

## Results (off-live rig, `named-tunnel/qa/p22b-rig/`, details in `results/`)

QA's cloudflared-model rig (15 s dial give-up, real per-connection + supervisor backoff), 4 clients, loopback test
ports, fake egress proxy. Seconds from the path returning to the first connection registering; 5 seeds; "worst" =
no-jitter backoff. The watch decisions come from the real `tunnel-ready-watch.sh decide`; path checks run the real
`cf-edge-forward-p22b.py probe`. B0 reproduces QA's numbers (eof 100 s: 158.1, 2.7, 99.5, >240, 134.6).

| Scenario | Before: 0ad4ead, no watch (QA baseline) median / max / worst | Live today: 0ad4ead + blind watch, median / max / worst | After (full fix) median / max / worst | After, restart cost 12 s |
|---|---|---|---|---|
| CONNECT-EOF, 100 s hole | 134.6 / >240 / 55.2 | 16.2 / 20.2 / 20.2 | **4.3 / 7.5 / 10.9** | 4.3 / 16.4 / 19.9 |
| 200-then-EOF, 100 s hole | 100.5 / >240 / 55.8 | 5.2 / 18.3 / 20.2 | **3.3 / 7.0 / 11.1** | 4.3 / 16.0 / 20.1 |
| 200-then-EOF, 10 s hole | – | 9.5 / 18.7 | **2.2 / 8.8** (old forwarder + same watch: 11.8 / 18.8) | |
| 200-then-EOF, 30 s / 150 s | – | 1.6 / 10.5 · 9.0 / 18.9 | 9.3 / 10.7 · 7.7 / 9.2 | |
| CONNECT-EOF, 10 / 30 / 150 s | – | 9.5 / 18.7 · 3.0 / 11.2 · 17.4 / 27.2 | 0.8 / 7.6 · 6.9 / 10.4 · 7.8 / 8.6 | |

- The model's "live today" column is optimistic: it restarts mid-hole at no cost. Live, those mid-hole restarts hit
  "no free edge addresses left" and backoff (Nov 24 21:52 → 70 s, 23:08 → 76 s, 23:49 → 63 s to register).
- Where the gain comes from: long holes → `--retries 2` + restart when the path returns (old forwarder with the same
  watch: 3.2 s median at 100 s); short holes (< 12 s) → the forwarder's replay (2.2 s vs 11.8 s median at 10 s).
- `--retries 2` on the real 2026.11.1 binary (throwaway random tunnel id, temp config, fake loopback edge closing every
  connection, 180 s): keeps running; log "Retrying connection in up to 2s/4s"; max gap between dials 4.01 s (88 dials).
  Default: "up to 2s…32s", max gap 31.98 s (16 dials). The supervisor-level cap (0–40 s instead of 0–320 s) is from
  source (`retry.NewBackoff(config.Retries, …)`); a fake edge can't register, so it was not exercised on the binary.
- Load on 8791 while dark: probe ≤ 2 CONNECTs per 5 s (only while /ready ≠ 200, none once the path is back); a held
  dial ≤ ~6 CONNECTs per 12 s (tests `test_probe_is_gentle_on_the_proxy`, `test_held_dial_is_gentle_on_the_proxy`).

Fails-before matrix (black-box `test_cf_edge_forward_p22b.py`, 14 tests): 0ad4ead 10 fail, a610de3 11 fail, new 14 pass
(1 skip on old files). Selftests all pass: watch (incl. 2k path-down hold / path-back restart, 2l probe error), alert
(incl. freeze, no `-k`, live files untouched), `p22b-selftest.sh` (14), recover-stale-tunnel, old forwarder unit.
a610de3's `decide` returns `restart` for "path down"; a610de3's alert selftest leaves `tunnel_public_down.state` in a
fake ASTRO root.

## Deploy (needs Justin's explicit OK; no QA gate running; one ~2–12 s public blip in step 5)

Live `repo/deploy/box` is identical to 0ad4ead, so the branch files drop in cleanly. The live repo has someone else's
uncommitted PROGRESS.md edit, so copy the deploy files instead of merging (merge the branch later).

```bash
A=/workspace/astro; W=$A/repo-p22b/deploy/box; L=$A/repo/deploy/box
ts=$(date -u +%Y%m%dT%H%M%SZ); bak=$A/named-tunnel/p22b-rollback-$ts; mkdir -p "$bak"
# 0. backup (no downtime)
cp -a $L/{supervisor.sh,tunnel-ready-watch.sh,recover-stale-tunnel.sh,tunnel-public-alert.sh} "$bak/" 2>/dev/null
cp -a $A/tunnel.env "$bak/tunnel.env"
ps -eo pid,lstart,cmd | grep -E 'cloudflared|cf-edge-forward|supervisor.sh|tunnel-ready-watch' | grep -v grep > "$bak/pids.txt"
sha256sum /usr/local/bin/cf-edge-forward.py > "$bak/old-forwarder.sha256"     # must not change
# 1. scripts (no downtime; running loops keep the old copy in memory)
cp $W/{supervisor.sh,tunnel-ready-watch.sh,recover-stale-tunnel.sh,tunnel-public-alert.sh,cf-edge-forward-p22b.py} $L/
mkdir -p $L/named-tunnel/qa && cp -r $W/named-tunnel/qa/p22b-selftest.sh $W/named-tunnel/qa/p22b-rig $L/named-tunnel/qa/
# 2. new forwarder on 7854-7857 (no downtime; nothing uses it yet)
sudo -n install -m 755 $L/cf-edge-forward-p22b.py /usr/local/bin/cf-edge-forward-p22b.py
(cd $A/repo || exit 1; CF_FWD_PORTS=7854,7855,7856,7857 CF_FWD_LOG_FILE=$A/cf-edge-forward-p22b.log \
  setsid nohup python3 /usr/local/bin/cf-edge-forward-p22b.py >> $A/cf-edge-forward-p22b.stdout.log 2>&1 < /dev/null & echo $! > $A/cf-edge-forward-p22b.pid)
ss -ltn | grep -E ':785[4-7] '                                   # 4 listeners
python3 /usr/local/bin/cf-edge-forward-p22b.py probe              # one probe = <=2 CONNECTs through 8791; expect "up ..."
# 3. turn it on in tunnel.env (takes effect at the next named start / next watch poll after step 4)
printf 'NAMED_CF_EDGE_PORTS=7854,7855,7856,7857\nNAMED_CF_RETRIES=2\nNAMED_PATH_PROBE=1\n' >> $A/tunnel.env
# 4. restart the supervisor + watch so they load the new code (no tunnel downtime). Only between QA gates.
kill "$(cat $A/tunnel-ready-watch.pid)" "$(cat $A/supervisor.pid)"; sleep 2
$L/start-supervisor.sh      # supervisor starts a new watch; both forwarders already listening -> no action
# 5. the one blip: restart the named cloudflared onto 7854-7857 with --retries 2 (~2-12 s of public 530)
$L/recover-stale-tunnel.sh restart-ready p22b_deploy
```

**Smoke (step 6):** `/ready` 200 and `readyConnections: 4`; public `/api/health` 200; the named cloudflared cmdline has
`--edge 127.0.0.1:7854..7857 --retries 2` and no `--no-prechecks`; `ss -tnp | grep 8791` shows the p22b forwarder's
4 streams; `cf-edge-forward-p22b.log` has `listening on` lines; `supervisor.log` has a new `READY_WATCH started`;
`sha256sum -c $bak/old-forwarder.sha256` OK; OTA tunnel and its 7844 forwarder untouched; after one poll,
`$A/tunnel_public_down.state` says `status=up`.

**Expected downtime:** steps 0–4 none. Step 5: one named restart. Live healthy restarts took 1–3 s from
"Starting tunnel" to 4 registrations (Nov 24 21:18, 22:34, 23:08; Nov 27 09:18), up to ~11 s including shutdown.
Budget 2–12 s of public 530.

## Rollback

- **Fast (one 2–12 s blip, < 1 min):** remove the three `NAMED_*` lines from `$A/tunnel.env`
  (`cp $bak/tunnel.env $A/tunnel.env`), then `$L/recover-stale-tunnel.sh restart-ready p22b_rollback`. The named
  tunnel returns to 7844–7847 with default retries; the watch stops probing on its next poll (keys are re-read every
  poll); the supervisor stops caring about 7854–7857. Then `kill $(cat $A/cf-edge-forward-p22b.pid)`.
- **Full code:** fast rollback, then `cp $bak/*.sh $L/`, `rm $L/cf-edge-forward-p22b.py /usr/local/bin/cf-edge-forward-p22b.py`
  (sudo), restart supervisor + watch as in step 4. `/usr/local/bin/cf-edge-forward.py` and the 7844 forwarder are never
  changed by this deploy, so nothing to restore there.

## What this does not fix

- Box freezes / host VM-fork pauses (Nov 27: 20–50 min gaps; 08:50–09:18 the box logged nothing). Nothing in the box
  can shorten them; the fix only makes sure recovery starts within ~5–8 s of the box and path coming back.
- One connector behind one egress. Options outside this branch: ask the platform whether the `direct` egress route or
  the `0.0.0.0:8790` listener can carry CONNECT to `*.argotunnel.com:7844` (second path); a second connector off this
  box (separate project). Not probed, per the hold.
- The alert only records; something outside the box (e.g. the star-party-tunnel-watch routine) must read
  `tunnel_public_down.state` / `TUNNEL_PUBLIC_DOWN` to notify anyone.
