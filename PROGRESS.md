# PROGRESS (update every session; see AGENTS.md workflow rule 3)

Last updated: 2026-11-24 21:55 UTC (rig-features branch)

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
  - main `d8683d1`; api/worker images built from `a1b5c85` (backend identical).
  - Named tunnel `starparty-box` da58b7bf-65bd-443c-a8f7-32c912a535e1, via cf-edge-forward 7844-7847, http2.
  - `/workspace/astro/tunnel.env` sets `TUNNEL_MODE=named`.
  - server.json (lrldlum/starparty-config) is commit `ca9ccf6` and points at https://app.polaroystarparty.com.
- **Supervisor (pid in /workspace/astro/supervisor.pid):**
  - Runs every 5 min: restarts a missing named cloudflared, and restarts on 530 / 'Tunnel not found'.
  - Watchdog writes tunnel_status.json (with "mode"); the publisher keeps server.json on the named URL.
  - Resilience was tested at the cutover: killed, restarted within one loop, same URL.
- **Quick tunnel:** pid 1874387 (`establishing-aruba-email-afterwards`) is still running but no longer supervised,
  for clients that haven't switched yet.
- **Apps:** they accept any https server from server.json (mobile/src/serverConfig.ts). The web app at / is
  same-origin. The Mac launcher follows server.json.
- **Tests:**
  - mobile `npm test` 217/217
  - `deploy/box/recover-stale-tunnel.sh selftest` all pass
  - backend pytest 370 passed / 1 skipped (as of 1612430)
  - QA scripts in deploy/box/named-tunnel/qa/: smoke.mjs, profile.cjs, cleanup.sh
- **Rollback:** deploy/box/NAMED_TUNNEL.md "Rollback" (tunnel) and
  /workspace/astro/backups/predeploy-v5-20261124_125520/README.txt (v5 engine).

- **Branch `rig-features` (worktree /workspace/astro/repo-features, off main `c22db1f`): NOT deployed.** The plan is
  /workspace/astro/plans/FEATURE_PLAN_2026-11-24.md.
  - Done with tests: rig photo columns and filter (plan step 1); rig-photo upload, resize, EXIF strip, blurhash and
    routes, `/api/me.avatar`, and the members payload with rig, calibration and shooting (3); engine rig key
    `rig<id>` (5); event `seq` + `GET /stacks/{id}/jobs` (6); `measure_psf` v2 (7).
  - PSF real-frame gate vs Siril (qa/psf_gate, 10 ASI2600MC M20 lights): median drift < 1 %, max 3.5 %, so it is
    within ±10 %.
  - **Flat darks + light offset (step 10a, added Nov 24):**
    - mobile: `darkflat` FrameType, and ASIAIR flat-dark detection. The ASIAIR has no Dark Flat type, so these are
      Bias_/Dark_ frames at the flats' exposure, plus DarkFlat_/FlatDark_ names and folders;
    - backend: `darkflat` library kind matched to the flats, and the light offset removed when there are flats but
      no bias and no dark (docs/calibration_offset.md);
    - rationale for sign-off: /workspace/astro/plans/DARKFLAT_OFFSET_RATIONALE.md.
  - Tests on the branch:
    - backend: full suite green except `test_webapp_unified::test_real_app_serves_the_export_when_present`, which
      needs the web export that only the live checkout has;
    - mobile: 227/228. The failure is "FITS header parse on the public sample", because
      backend/tests/data/public is gitignored data that exists only in the live checkout.
  - The worktree's mobile/node_modules is a symlink to the live checkout's (read-only use). Delete the symlink,
    never the target.

## Next
1. **IPA rebuild with the new eas.json, via Chief Of Staff.**
   - Justin runs `eas login` (polaroytech) on his Mac.
   - Unpack `git archive HEAD:mobile` from main, then `eas build --platform ios --profile preview --local`, then
     `deploy/ota/ota-publish.sh <ipa>`.
   - Submit nothing to the App Store or TestFlight.
2. **Android APK:** in progress.
3. **Stop the quick tunnel around 2:35 PM ET on Nov 25** (2026-11-25 19:35 UTC). First check /api/diag/events for
   clients still on the quick URL, then `pkill -f 'cloudflared tunnel --url http://127.0.0.1:8741'`. That pattern
   never matches the OTA tunnel.
4. rig-features: step 12, raw retention. Keep raw lights until 1 day after the party ends, then purge them; masters
   are kept; keep the disk guard and show it in the UI. Unblocked by Justin on Nov 24, not started. Then mobile
   avatar UI (step 4). Backup-script change waits for deploy time. Nothing on the branch deploys without Justin's OK.
5. Chief Of Staff updates the tunnel-watch routine prompt for named mode (NAMED_TUNNEL.md, "Tunnel-watch routine
   prompt").

## Never-touch
- **CoS's OTA install-page tunnel:** cloudflared 1836272 (`--url http://127.0.0.1:8892`) and HTTP server 1771185.
  Don't stop, restart or reconfigure them.
- **`/workspace/astro/tunnel.env` and tunnel credentials:**
  - Files: `/workspace/astro/named-tunnel/credentials.json`, `config.yml` and `~/.cloudflared/cert.pem`.
  - Never print, copy, commit or edit them.
  - Change tunnel.env only for an approved cutover or rollback.
- **App Store / TestFlight:** no submissions, uploads or agreement acceptance.
- **Justin's Mac:** never delete anything on it. Add files only (for example under ~/starparty-build/).
- User 4 (justin.l.belanger@gmail.com), party 3, stack fc32ed885bdb.
