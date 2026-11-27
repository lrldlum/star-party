# PROGRESS (update every session; see AGENTS.md workflow rule 3)

Last updated: 2026-11-27 UTC (P2-2b round 3: QA review_p22b_89899da.md PASS WITH NOTES; NEW-1..7 fixed on branch tunnel-edge-resilience)

## Goal
Keep Star Party (StackTogether) live and reliable for Justin's group on the permanent address
https://app.polaroystarparty.com, ship the v5 iPhone app on it, and bring up Android.

## Tried
- **Rotating quick tunnels (`*.trycloudflare.com`) as the public URL: dead end.**
  - The box freezes for minutes to hours (cloudflared retries jump 1-2 h; hourly backups skip).
  - Cloudflare deletes a quick tunnel while the box is frozen ('Unauthorized: Tunnel not found'), so every outage
    changed the URL. Seen 2026-11-24 at 14:26, 17:04, 18:27, 18:54 and 19:26 UTC.
  - server.json lets apps follow a new URL, but only after a delay.
- **Recovery that required two failed checks 5 minutes apart: too slow.** At 18:27:32 the check ran 1 s before
  Cloudflare's rejection, and the box could freeze again before the next loop. Fixed in `35fc9f0` (terminal fast
  path + 30 s recheck); it auto-recovered at 18:54 and 19:27 UTC.
- **Named tunnel caught only by the 5-min loop: too slow (QA P2-2).**
  - All 4 edge connections dropped at once: 530 for 2 min 14 s at 19:52 UTC, and again at 20:55 UTC.
  - Fixed and deployed live at 21:17 UTC: `tunnel-ready-watch.sh` polls /ready every 15 s (see Known).
  - Test-timing lesson: a fresh start counts as a restart, so the next /ready restart waits READY_MIN_GAP (90 s). Back-to-back
    tests therefore look slower than a real outage.
- **P2-2b edge drops: a610de3 got QA CHANGES REQUIRED (review_p22b_a610de3.md); reworked on the same branch.**
  - Usual live failure = egress proxy 8791 answers CONNECT 200, then closes before the first byte ("200-then-EOF");
    a610de3 only handled CONNECT failures, and its 2.1 s claim came from a client that never gives up (cloudflared
    abandons a dial at 15 s). Stop rule hit, so the root cause was re-attacked instead of retuning.
  - Real amplifiers: cloudflared's 2-level backoff, and restarts issued while egress is still dark (watch and
    supervisor loop; Nov 24 21:52/23:08/23:49, Nov 27 08:50/10:08 after box-freeze gaps of 2741/2842 s).
  - Fix (opt-in via tunnel.env keys NAMED_CF_EDGE_PORTS / NAMED_CF_RETRIES / NAMED_PATH_PROBE; off-live, not deployed):
    named-only forwarder `cf-edge-forward-p22b.py` on 7854-7857 (ClientHello replay until the first upstream byte,
    12 s hold, region alternation, stream/failure logging, rotating log, path `probe`); `cloudflared --retries 2`;
    path-aware ready-watch + supervisor-loop gate (never restart while dark, restart ~3-8 s after the path returns);
    per-forwarder supervision; public-down RECORD (no notifier) with freeze handling. 7844-7847 forwarder unchanged.
  - Plan, results, deploy + rollback: `deploy/box/named-tunnel/P22B_EDGE_DROPS.md` (copy in /workspace/astro/plans/).
  - Box freezes (20-50 min, Nov 27) are not fixable from inside the box.
- **P2-2b round 4: 7504ab5 got QA PASS WITH NOTES (review_p22b_7504ab5.md). Fixed: S-1 (re-check the probe on the
  next 200 after "probe was right"; PROBE_CHECK_SEC 900), R3-1 (watch singleton via flock, fd closed for children),
  R3-2 (failed cutover turns the keys back off), R3-3 (sweep notes in the deploy doc).**
- **P2-2b round 3: 89899da got QA PASS WITH NOTES (review_p22b_89899da.md). NEW-1..NEW-7 fixed before any deploy:**
  - NEW-1 gate uses the cloudflared process age (QA's patch; QA race repro now skips). NEW-2 probe distrusted only
    after 2 disagreements >= 60 s apart with /ready 200 throughout; untrusted re-checked every 5 min.
  - Deploy: restart-supervisor refuses while a test-leftover sweep runs, starts the supervisor with SKIP_SWEEP=1 and
    the new watch directly (no 900 s gap, never 2 sweeps / 2 watches); then cutover = gates -> keys on -> restart,
    back to back (env-on no longer a step). cutover / rollback reruns restart nothing; rollback-full retires the
    backup pointer. Round-3 table in P22B_EDGE_DROPS.md.
- **P2-2b round 2: 497f230 got QA CHANGES REQUIRED (review_p22b_497f230.md; core fix verified). All fixed:**
  - N1 "keys unset = unchanged" was false (gate skipped /ready 200 forever, alert ran unconditionally, forwarder check
    changed). Now: gate only with NAMED_PATH_PROBE=1 and /ready-200 skip only < 120 s after a restart; alert only with
    NAMED_PUBLIC_ALERT=1; keys unset -> 0ad4ead pgrep forwarder check.
  - N2 SIGTERM handler deadlock (logger lock re-entered): handler only sets a flag; listeners shut down; log after.
  - N3/N4/N5/N6/N8, D1-D6: see the round-2 table in P22B_EDGE_DROPS.md. Deploy/rollback is now one tested script,
    `deploy/box/named-tunnel/p22b-deploy.sh` (no pkill anywhere; pidfile kills after a cmdline check; probe hard gate;
    waits for the new watch behind the 900 s sweep; exact sha256-checked full rollback).
  - Lesson: "unset = unchanged" claims need a test that runs the unset path, not a reading of the diff.
  - Numbers corrected to QA's rig: 100 s 200-then-EOF hole costs ~6 s median / 9 s max after the path returns
    (expect 5-10 s) vs ~22 s live today. The old "100.5 s -> 3.3 s" compared against no watch at all.
- **QA IPA d8683d1 findings, fixed on main with a repro test each (failed before the fix, passes after):**
  - P2-1 chat `reconcileTail` dropped newer messages: `6ff387c`
  - P3-3 `readRange` unhandled rejections: `0570061`
  - P3-1 release-bundle leftovers: `15a910f`
  - P3-2 build number: `1b99cdf`
- **The tracked SPA export must be rebuilt after mobile/src changes:** `scripts/build_webapp.sh`; done in `b1c8d1d`.
- **Box load:** a gradle Android build (load ~180) made a 1 s test take 30 min. Run heavy suites in the background.
- **Permanent address on polaroytech.com: not pursued.**
  - It needs a Squarespace/Google-Admin nameserver change, and Justin won't do Squarespace sign-ins.
  - Cloudflare partial setup is the Business plan ($200/mo), and subdomain delegation is Enterprise-only.
  - A CNAME to cfargotunnel.com from Squarespace doesn't work.
  - Chosen instead: a separate domain, polaroystarparty.com, at Cloudflare Registrar.
- **Cloudflare Workers VPC:** not viable. It needs QUIC/UDP 7844, and the box has TCP egress only.
- **EAS cloud iOS builds:** free quota exhausted until Dec 1. Local `eas build --local` on Justin's Mac needs his
  Expo login (account polaroytech).

## Known
- **Live:**
  - main `3d6cfb0`, which merged `tunnel-ready-check` `6e45c72`.
  - deploy/box scripts are live from this tree. api/worker images are still built from `a1b5c85`.
  - The backend code is the same, but the SPA export changed in `b1c8d1d`; it ships only with the next approved image build.
  - Named config has `metrics: 127.0.0.1:20290`, `retries: 10`, `grace-period: 5s`. Pre-P2-2 copy:
    `named-tunnel/config.yml.pre-p22`; old main is in `named-tunnel/p22_old_main.txt` (`b1c8d1d`).
  - Named tunnel `starparty-box` da58b7bf-65bd-443c-a8f7-32c912a535e1, via cf-edge-forward 7844-7847, http2.
  - `/workspace/astro/tunnel.env` sets `TUNNEL_MODE=named`.
  - server.json (lrldlum/starparty-config) is commit `ca9ccf6` and points at https://app.polaroystarparty.com.
- **Supervisor (pid in /workspace/astro/supervisor.pid):**
  - Runs every 5 min: restarts a missing named cloudflared, and restarts on 530 / 'Tunnel not found'.
  - Watchdog writes tunnel_status.json (with "mode"); the publisher keeps server.json on the named URL.
  - Resilience was tested at the cutover: killed, restarted within one loop, same URL.
- **tunnel-ready-watch (P2-2, live since 21:19 UTC):**
  - pid in /workspace/astro/tunnel-ready-watch.pid; the supervisor keeps it alive, and it exits when the supervisor dies.
  - Polls `127.0.0.1:20290/ready` every 15 s.
  - Restarts after 2 failed polls (at most one per 90 s), starts a missing cloudflared within 1 poll, and rewrites
    `named-tunnel/cloudflared-named.pid`.
  - All named starts go through `$ASTRO/tunnel-restart.lock`.
  - Live tests:
    - kill → 200 again in 12.4 s, new pid in the pidfile, 1 process, no alert;
    - SIGSTOP (/ready 000) → restarted, 200 after 90.8 s (held by the 90 s gap after the kill test), same-URL TUNNEL_RESTART line.
  - tunnel.log is shared with the quick tunnel, so its 'Tunnel not found' lines also appear there.
- **Quick tunnel:** pid 1874387 (`establishing-aruba-email-afterwards`) is still running, unsupervised.
  - Cloudflare expired it about 21:20 UTC ('Tunnel not found'); its URL answers 000.
  - Clients follow server.json to the permanent URL.
- **Apps:** they accept any https server from server.json (mobile/src/serverConfig.ts). The web app at / is
  same-origin. The Mac launcher follows server.json.
- **Tests:**
  - mobile `npm test` 225/225 (`b1c8d1d`), `tsc` clean, asiair unit 9/9.
  - `npm run test:release-bundle`: iOS and Android release bundles have no 8741 or trycloudflare strings.
  - `recover-stale-tunnel.sh selftest` and `tunnel-ready-watch.sh selftest` all pass.
    - Under load, ready-watch had 1 timing flake in 4 runs.
  - `named-tunnel/qa/ready-watch-offlive.sh` (real cloudflared, fake creds) all pass.
  - backend pytest via sp-pytest.sh: 369 passed / 1 skipped / 1 failed.
    - The failure is test_webapp_unified: `/docs` is not mounted in the harness container.
    - The backend code is identical to the live one.
  - QA scripts in deploy/box/named-tunnel/qa/: smoke.mjs, profile.cjs, cleanup.sh, ready-watch-offlive.sh
- **Rollback:** deploy/box/NAMED_TUNNEL.md "Rollback" (tunnel) and
  /workspace/astro/backups/predeploy-v5-20261124_125520/README.txt (v5 engine).

## Next
1. **IPA rebuild from main (build 2: P2-1, P3-1, P3-2, P3-3 fixes), via Chief Of Staff.**
   - Run `npm run bump-build` first for any later build, and `npm run test:release-bundle`.
   - Justin runs `eas login` (polaroytech) on his Mac.
   - Unpack `git archive HEAD:mobile` from main, then `eas build --platform ios --profile preview --local`, then
     `deploy/ota/ota-publish.sh <ipa>`.
   - Submit nothing to the App Store or TestFlight.
2. **Android APK:** in progress.
3. **Stop the quick tunnel around 2:35 PM ET on Nov 25** (2026-11-25 19:35 UTC). First check /api/diag/events for
   clients still on the quick URL, then `pkill -f 'cloudflared tunnel --url http://127.0.0.1:8741'`. That pattern
   never matches the OTA tunnel.
4. Chief Of Staff updates the tunnel-watch routine prompt for named mode (NAMED_TUNNEL.md, "Tunnel-watch routine
   prompt").
   - TUNNEL_RESTART lines may now end in `reason=ready_fail(...)`.
   - P2-2b also writes `TUNNEL_PUBLIC_DOWN` / `TUNNEL_PUBLIC_UP` and `$ASTRO/tunnel_public_down.state` (after a
     live deploy of branch `tunnel-edge-resilience`).
5. **Next approved api image rebuild:** ships the rebuilt SPA (P2-1 chat fix for web users). Not done yet; it needs
   Justin's OK.
6. **P2-2b live deploy of `tunnel-edge-resilience`:** QA PASS WITH NOTES on 89899da; round-3 notes fixed; needs
   Justin's OK. Steps and rollback: `deploy/box/named-tunnel/P22B_EDGE_DROPS.md`, executed with
   `named-tunnel/p22b-deploy.sh` (backup, install, probe-gate, fwd-start, restart-supervisor, cutover, smoke;
   rollback-fast/-full). One 2-12 s public blip (step 4, cutover). restart-supervisor refuses while a test-leftover
   sweep runs and skips the sweep on its own restart. Do not git pull/reset /workspace/astro/repo between install and
   rollback-full. OTA tunnel, Riftkeepers and the 7844-7847 forwarder are untouched.
   - After deploy, Chief Of Staff should have the tunnel-watch routine read `$ASTRO/tunnel_public_down.state` /
     `TUNNEL_PUBLIC_DOWN` lines: the script only records, it notifies no one.

## Never-touch
- **CoS's OTA install-page tunnel:** cloudflared 1836272 (`--url http://127.0.0.1:8892`) and HTTP server 1771185.
  Don't stop, restart or reconfigure them.
- **`/workspace/astro/tunnel.env` and tunnel credentials:**
  - Files: `/workspace/astro/named-tunnel/credentials.json`, `config.yml` and `~/.cloudflared/cert.pem`.
  - Never print, copy or commit them.
  - Edit config.yml / tunnel.env only for an approved change (P2-2 added the metrics, retries and grace-period lines
    with Justin's OK, 2026-11-24 3:53 PM ET) or for a rollback.
- **App Store / TestFlight:** no submissions, uploads or agreement acceptance.
- **Justin's Mac:** never delete anything on it. Add files only (for example under ~/starparty-build/).
- User 4 (justin.l.belanger@gmail.com), party 3, stack fc32ed885bdb.
