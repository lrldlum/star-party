# PROGRESS (update every session; see AGENTS.md workflow rule 3)

Last updated: 2026-12-06 (main has the Windows app and Phase 1 dashboard chain through PR #32, merge 41ddc28; not deployed)

## Goal
A Windows desktop app for Justin's ASUS TUF that is the v5 iPhone UI (Live View, master tabs, rigs,
parties), with the local host and CUDA/CPU stacking behind it. The host admin page stays at /host/
for the old launcher. The public site is not part of this.
Keep Star Party (StackTogether) live and reliable for Justin's group on the permanent address
https://app.polaroystarparty.com, ship the v5 iPhone app on it, and bring up Android.
The sky checker and profile Bortle number are built on this branch and are not deployed.
Do not deploy them and do not touch the live server.

## Tried
- **Merged the Windows app and Phase 1 dashboard into main (2026-12-06), not deployed.** Merge commits, not squashes: #18 `22b0ba6`, #19 `5066548`, #20 `6c97440`, #21 `7155030`, #22 `2bed66a`, #25 `de36246`, #29 `14c59f9`, #32 `41ddc28`. #24's telemetry commits are inside #32 and therefore on main; PR #24 was left open. Auto-cal (#26, #27, #30), post-process (#33, #34, #36, #37) and draft #38 were not merged. The Sky Checker schema from #31 stayed in `_patch_schema` beside the host device columns. Installer for this main is `StarPartySetup-main.exe` in the agent store (83781380 bytes). Live server not touched. TUF not touched.
- **Sky Checker and Bortle (2026-12-06), not deployed.** Backend plus UI on
  `cursor/sky-forecast-bortle-8984`. Forecast: `GET /api/sky/forecast` and
  `GET /api/parties/{id}/sky/forecast` (the old `/sky` route stays the frame overlay).
  Open-Meteo + 7Timer; the go/fair/no-go rating is computed on the device per
  `docs/design/sky_checker/SPEC.md` (7Timer 1–8 maps to the grid's 1–5). SQM beats
  a manual pick. Party members see only the Bortle chip and its source glyph, not
  home coordinates. The Windows page is the approved mockup HTML at
  `/static/host/sky.html` (PR #29 should link Sky under Tonight with `?embed=1`
  so the page does not draw a second sidebar; `?red=1` opens the red page).
  iPhone screen is `mobile/app/sky-checker.tsx`. The Windows profile puts the
  Bortle scale (B1–B9, the member's class marked) beside the Sky darkness card.
  Screenshots in `docs/design/sky_checker/built/`. Licenses in `docs/sky_data_licenses.md`.
- **Windows app shell (2026-12-06).** One Electron process. The host is a child (`pythonw`, `windowsHide`), restarted if it crashes, stopped when the window quits. A second launch focuses that window. There is no Host (GPU) shortcut. The install secret is accepted only on a separate 127.0.0.1 listener that cloudflared is not pointed at. The main port and the tunnel origin ignore that secret and keep the host-key check. `Forwarded`, `X-Real-IP`, `Via` and `True-Client-IP` are tunnel headers too. After `/health` the app posts `/host/api/asiair/connect` on the desktop listener once. Guest SMB uses `ClientConfig(require_secure_negotiate=False)` for that call. The overlay is staged from this checkout by `node overlay.js` (`app.py`, `webapp.py`, `party_logic.py`, `smb_io.py`) and is not committed. The desktop page has a left sidebar (Live View, Party, ASIAIR, Uploads/Members, Stacks, Settings) and opens in full color. The host key posted to `/api/auth/desktop` on the tunnel origin is 403. The puller notifies waiters when a frame is pulled, so the connect tests do not use a fixed 8 s poll. The installer for the TUF is in the agent store next to SHA256SUMS.txt and BUILD.txt. Not signed. Not deployed. Live server not touched.
- **Phase 1 live dashboard (2026-12-06, not deployed).** Windows host page at `/dashboard` in the approved left-sidebar layout (full color, red night). iPhone Live View opens on Dashboard; Frames and Timeline are the other tabs; Histogram is under the ••• menu. Telemetry gaps from the mockup spec are filled on `GET /host/api/party/telemetry` and the joiner read. `/dashboard` requires a host session. The desktop header is not a credential, and the install secret is only accepted on the desktop listener. Screenshots in `docs/design/phase1/built/`. Live server not touched.
- **Windows app shell (2026-12-06).** One Electron process. The host is a child (`pythonw`, `windowsHide`), restarted if it crashes, stopped when the window quits. A second launch focuses that window. There is no Host (GPU) shortcut. The install secret is accepted only on a separate 127.0.0.1 listener that cloudflared is not pointed at. The main port and the tunnel origin ignore that secret and keep the host-key check. `Forwarded`, `X-Real-IP`, `Via` and `True-Client-IP` are tunnel headers too. After `/health` the app posts `/host/api/asiair/connect` on the desktop listener once. Guest SMB uses `ClientConfig(require_secure_negotiate=False)` for that call. The overlay is staged from this checkout by `node overlay.js` (`app.py`, `webapp.py`, `party_logic.py`, `smb_io.py`) and is not committed. The desktop page has a left sidebar (Live View, Party, ASIAIR, Uploads/Members, Stacks, Settings) and opens in full color. `StarPartySetup.exe` is 83738607 bytes, sha256 `8ca8a16996a39da4e6849e488b6ecf905a5addf805f96515a1682359c11da71c`. Not signed. Not deployed. Live server not touched.
- **Host ASIAIR drive, folder, and party start (2026-12-06).** The computer that hosts picks onboard (`EMMC Images`), USB (`Udisk Images`, or `USB Images` if that is the share), or SD (`SD Images`, or `TF Images`). Absent drives are hidden. The choice is stored on the party (`PUT /host/api/asiair`). Autorun's `Autorun/Light/<Target>` folder is matched to the party target with spaces, dashes, and underscores ignored (`IC342` → `IC 342`); otherwise the folders are listed. Lights whose filename time (else mtime) is not after the party's `created_at` are skipped even when `backfill_minutes` is huge or the seen list does not have them. A phone only joins and uploads from its own ASIAIR; it cannot create or host a party. The puller thread is not a daemon; test teardown stops any puller a test left running so pytest does not wait on it after the summary. Not deployed.
- **Host live-session telemetry (2026-12-06, data and API only, not deployed).** `GET /host/api/party/telemetry` uses the same host auth as `GET /host/api/party`. `GET /api/parties/{id}/telemetry` is the joiner read and leaves out disk figures. Both read the stack manifest (accept/reject, header EXPTIME/FILTER/OBJECT) and in-flight `incoming/*.json` upload sidecars. No new capture path. The dashboard UI comes later. Test: `host/tests/test_party_telemetry.py` (404 before the route, pass after).
- **Live View stayed on the first frame (2026-12-06).** A 90-sub ASIAIR pull kept folding lights into `cache/live_running.npz`, but `outputs/preview.png` and `outputs/live_stf.npz` were written once. On Windows, `os.replace` of a preview the viewer still has open raises `PermissionError` and the live thread dropped the rest of that publish. `publish_tmp` retries the replace, the running-stack npz is closed before it is replaced, and `GET /host/api/status` puts `v=<render version>` on `preview_url` so Live View refetches. `backend.active` follows CUDA when that is the stacker. `LIVE_PREVIEW_INTERVAL_S` can slow the PNG writes; the last queued light always publishes. Test `host/tests/test_live_preview_refresh.py` failed before (no `v=` in the status URL; a locked replace left the preview at version 1) and passes after.
- **Windows client + ASIAIR (2026-12-04).** The v5 desktop window had no SMB bridge (`/smb-bridge` and `/api/mac-discover` 404), so Find said the scan needs the iPhone or the Mac launcher. Bonjour `_smb._tcp` is not used: resolve `asiair.local`, then `asiair.lan`, then a /24 probe of TCP 445. The Electron client serves the bundled v5 UI on `app://` and pipes SMB through the main process. Shared `sessionPick` (phone and the next web export) picks the SMB share with the newest frames, matches the party target (IC342 / Caldwell 5, M31 / NGC 224 / Andromeda, plus a fuzzy name), and drops frames from before the party `created_at`. That timestamp is not on the live party payload until `party_payload` is deployed; it is not deployed. Host: `sspilib>=0.5.0` is pinned, a missing `smbclient` import is logged and raised instead of a silent stub, and `STARPARTY_DESKTOP=1` starts the puller without the admin Connect button. No firewall rule (outbound TCP 445 and outbound DNS for the two names). `StarPartySetup-Client.exe` build 1.0.0.2 is 85947053 bytes, sha256 `4ace84b5fd06d0a0cfe9e13a7675d194b82c1b108b00a22923803f134c385868`. The web export was rebuilt, so the installer includes the drive picker, target-folder match, and the party-start filter. If the party start time is missing, the screens say so and still include the frames already in the folder.
- **Desktop shell (2026-12-02).** The TUF package opened the host admin page, which is a different UI from the iPhone app. GET / on this computer still redirects to /host/ for a normal browser. The native window sends `X-StarParty-Desktop: 1` and gets the v5 web export, centered at 430 px, signed in by posting the host key to loopback `POST /api/auth/desktop` (tunnel headers refused, key not put in a URL). Electron (no Edge) plus an NSIS per-user installer. The 2.9 GB Python/CUDA runtime is not in the installer; the app uses `C:\StarParty\StarPartyHost-60bb9dd3cb5b` and copies three files over it. Closing the window leaves the host up; Quit on the tray stops it. The live-view bundle was patched in place (`__STARPARTY_DESKTOP__`) because `mobile/node_modules` is not on this machine; `party/[id].tsx` has the same check for the next `scripts/build_webapp.sh`.
- **A frame that already had 202 was deleted when ingest hit EMFILE, so the phone never resent it.** The incoming file stays and is retried with a bounded backoff, and startup recovery still queues it. The connection budget subtracts an ingest reserve derived from the worker count. Low fd headroom is 503 with Retry-After before the body is read. sqlite "unable to open database file" and EMFILE are 503, never 500. Signed uploads no longer share a per-address cap of 16, so a venue Wi-Fi can hold the pool; the per-token cap of 4 remains, including one token across many addresses, and every token of one person shares that cap. Unsigned traffic keeps the per-address cap. A 503 or a busy reset does not spend the stream's hard-failure retries. A diag batch starts from the last size that got through. A repeat redeem replaces the guest's token instead of minting another, and one invite's tokens together cannot hold the whole signed pool. Eviction churn at a 256 fd limit answers 503, not 500. A half-sent body that goes quiet is 408 with "The upload was too slow. It will retry." The bound port is printed as `ready <port>` before the slow imports, and written to STARPARTY_READY_FILE. A slow-cut test waits for the configured cut plus a margin, so a 30 s cut that lands at 31.6 s still counts. The first chunk of a drip does not pay for the rate window, so a GUI trickle is cut at 30 s rather than 60 s. The web room does not poll while its party socket is open. A 503 logs the path and the reason. The four startup 503s are sqlite locks when the first wave of uploads lands together; the busy timeout is 5 s so a short wait finishes, and a lock that outlasts that is still 503.
- **One signed guest could hold all 48 signed upload slots, so the next guest's upload was reset.** The signed pool adds a per-token cap of about 4. Signed uploads do not also use the per-address cap. Diag batches are split by UTF-8 bytes, and a 413 halves the batch instead of dropping it. A party close after the client is gone is one debug line. A client-sent `X-SP-Conn` is stripped. A locked database is retried only before the body is read.
- **First-frame sign-in parsed the raw websocket bytes, so permessage-deflate (phones and browsers) never became a guest and every socket died at 4 s.** The party handler promotes the socket after the server has decoded `{type:auth}`. A same-origin web session with no `?profile=` opens that socket on the cookie and does not send an auth frame. `last_seen` is written at most once a minute. sqlite "database is locked" retries, then 503. Signed upload slots are their own pool (about 48, capped by the open-file budget) so an unsigned diag flood cannot 503 them. A small body must move about 96 bytes in 30 s; a 32-byte floor let one late burst pass the window and die at about 60 s. The host page ignores a stale first 401 after sign-in.
- **Connection classes patched one bug at a time, each patch opening another hole.** One admission policy now (`host/core/http_limits.py`, body clocks in `upload_guard.py`, table in DESIGN §3.13). Host-loopback keeps its reserve. A signed guest (validated token) has a share sized for 40 browsers from the open-file budget. Redeem has its own small pool, about 1 KiB and a 10 s clock, and does not take the guest reserve. Unsigned and unclassified connections count against the unsigned share from the moment they are accepted and are evicted first, by last activity. A party socket cancels the header timer before the upgrade, so it is not cut at 10 s. A token in the header, cookie, or first `{type:auth}` frame is what makes it a guest; anything else stays in a bounded pending pool and is closed when the window ends. A new socket for the same token replaces the old one. A capacity error is 503 with Retry-After, not 500. A bearer is a signed guest only after a cached invite-hash or JWT HMAC check, once per request head, so a junk bearer stays unsigned and does not query the database. The unsigned tunnel cap stays 64 KiB. The phone and the web bundle split a diag batch under that instead of dropping it. Join CSS and JS are served through the tunnel. A reset after a partial send says the upload is retrying.
- **Joining the in-flight register on every shutdown path, and treating "cannot schedule new futures" as a bad frame.** Quit now stops the puller once, keeps the fits file and sidecar, and exits even if a pool thread is still running.
- **Undo left the device expiry a 401 had stamped, then cleared it to NULL.** Revoke no longer writes expires_at. Undo restores the original expiry. A missing guest expiry becomes now plus the session length, and a past expiry is still refused during the undo window.
- **A body longer than Content-Length answered 400.** Only the declared bytes are kept. The route then answers 413 or 422, and the connection closes.
- **A short Content-Length on a keep-alive connection.** The 400 closes the connection instead of letting the leftover bytes become another request.
- **Quarantine of every light that had no usable sidecar.** A FITS header that says light is rebuilt into a sidecar and stacked. Anything else is still quarantined.
- **Joining the in-flight register on every shutdown path: Quit stayed up for about 9 seconds after disconnect, and never exited while the ASIAIR thread was running.** One stop of the puller, and the register is left on disk instead of joined again. SIGTERM is within 2 seconds either way. The next start stacks the sidecar.
- **Disk-full resume that waited for the 30 second folder walk unless a page polled status.** The disk loop checks free space and the saved config every second while paused, and still recounts files on the usual interval, so a cap change or deleted files lift the pause with an empty queue.
- **A slow small body answered 400, and a rebuilt light was stacked twice.** A normal upload waits up to 30 s between chunks. Content-Length together with Transfer-Encoding is 400. Rebuilding a light does not edit the file, and an old `<sha>.json` is deleted when the spool name changes.
- **A cap pause that a page had polled took about 50 s to notice deleted files, and a full disk waited 30 s to pause.** The disk loop's full tick always recounts, so a /status scan cannot make it reuse a stale size. The first look is about a second after start. Lowering `min_free_gb` is what lifts a reserve pause.
- **A body that never arrived held the connection, and a sidecar sha of all zeros was trusted.** The idle timer starts at the first read on every body, including JSON. Past 64 waiting bodies, or 8 from one address, the next one is 503. Startup raises the open-file limit. A recovered sidecar sha has to match the file.
- **A failed temp file kept its stall slot, and tunnel stalls blocked host sign-in.** The slot is released if creating the temp file fails, and one held past the idle timer is reclaimed. Host routes have 8 slots of their own. Tunnel and LAN each have 32. A slot is charged only after the body has been pending for a second. Headers that never finish are closed, and one address can hold only 32 open connections.
- **The host's browser shared the tunnel's connection cap, and a flowing upload died at 30 s.** Loopback on the main port and the tunnel origin port are not counted per address. The idle timer restarts on every chunk, with a separate total cap. A half-sent body is 400. Uploads from one address can hold 16 slots and wait briefly for a free one. A full file table during body setup is 503.
- **A trickle was dropped from the pool while it was still sending, and tunnel keep-alives filled the host's reserve.** A slot's timer refreshes on every chunk, so only a body that has gone quiet is reclaimed. Each temp file counts toward the open-file budget, and that reserve is only for loopback on the main port. The tunnel origin has its own connection ceiling. A large body that sends less than 1 KiB in 30 s is closed; a small trickle of 1 byte every 0.25 s is not. Idle keep-alives can be closed, oldest first. The host page and the host API use one rule: this computer, including its own LAN address. Another machine with the host key does not get the host API.
- **A slow upload answered 400, so the phone threw the frame away.** Idle, the total cap, and the minimum rate answer 408, "The upload was too slow. It will retry." A body that ends short of Content-Length, and Content-Length together with Transfer-Encoding, stay 400. The 408 closes the connection, deletes the temp file, and releases the slot. The retry stacks the same bytes once. The rate window is checked when it ends, not when the next drip arrives.
- **Unsigned tunnel drips held every guest connection, and party sockets were closed as idle keep-alives.** An unsigned tunnel body is capped at 64 KiB and 45 s. Eight tunnel slots and part of the tunnel connection ceiling stay for a signed-in guest or a redeem. A party websocket is not an idle HTTP connection: it has its own cap, one per guest, and an unsigned flood cannot close it.
- **Quit called os._exit while the ASIAIR thread was still up, so the tunnel was not stopped.** The puller is joined and Quit returns. A stuck pool thread may still os._exit, but only after the tunnel is stopped, the spool is fsynced, and the log is flushed.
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
- **Desktop installer:** `packaging/windows/desktop/`. `StarPartySetup.exe` is a per-user NSIS installer (no admin), one Star Party shortcut, upgrade in place. It does not contain Python or CuPy. Each build stages `overlay/` from the current tree (`node overlay.js`). First launch copies `app.py`, `webapp.py`, `party_logic.py`, and `smb_io.py` onto `C:\StarParty\StarPartyHost-60bb9dd3cb5b`, keeping `*.sp-previous`. Steps are in `packaging/windows/desktop/INSTALL.txt`. Not signed. Not merged. Live server not touched.
- **Live (current):** api + worker images are rig-features `5f0ef89` (sha256:2b664c94a815...). This `retention-keep`
  branch is **not live**. Justin's OK is being asked via Chief Of Staff. Until it is deployed, the 5f0ef89 sweep
  will still purge party 50's stack `84ad7f790beb` from 2026-11-27 16:12:49 UTC (11:12:49 AM ET). A verified copy
  of that stack is at `/workspace/astro/backups/keep-party50-ic342/`.
- **This branch (`retention-keep`, from exactly 5f0ef89, does not include `3efdc7e`):** `RAW_KEEP_PARTIES` and
  `RAW_KEEP_STACKS` are honored by `sweep()`. Everything else keeps the 1-day rule. Box config (not a secret):
  `/workspace/astro/raw-keep.env` (`RAW_KEEP_PARTIES=50`), read by compose via `--env-file` and
  `/workspace/astro/docker-compose.raw-keep.yml`. Deploy / rollback / dry-run:
  `/workspace/astro/deploy-tools-retention-keep/` (rollback target is `5f0ef89`).
  Fail-before: the two new tests failed on 5f0ef89 (`keep_parties` missing; sweep purged `keep50` and `named`).
  Pass-after and `tests/test_raw_retention.py`: 21 passed. Full backend via `sp-pytest.sh`: 546 passed, 3 skipped,
  1 env-only failure (`test_real_app_serves_the_export_when_present`, `/docs` not mounted in the harness — same as 5f0ef89).
- **Live (earlier notes below may lag the 5f0ef89 deploy):**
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
- **Branch `rig-features` (worktree /workspace/astro/repo-features): NOT deployed, never pushed.** It has main
  `0ad4ead` merged in. The plan is /workspace/astro/plans/FEATURE_PLAN_2026-11-24.md.
  - `581ad03` contains:
    - rig photo columns and filter, and the rig-photo upload, routes, avatar and members payload (plan steps 1, 3);
    - engine rig key `rig<id>` (5), event `seq` + `GET /stacks/{id}/jobs` (6), `measure_psf` v2 (7). It passed
      the real-frame gate vs Siril (qa/psf_gate): median drift < 1 %, max 3.5 %;
    - flat darks + light offset (10a): docs/calibration_offset.md, rationale in
      /workspace/astro/plans/DARKFLAT_OFFSET_RATIONALE.md (CDS/QA sign-off pending).
  - The worktree's mobile/node_modules is a symlink to the live checkout's (read-only use). Delete the symlink,
    never the target.
- **Rollback:** deploy/box/NAMED_TUNNEL.md "Rollback" (tunnel) and
  /workspace/astro/backups/predeploy-v5-20261124_125520/README.txt (v5 engine).

## Next
1. **Sky checker and Bortle are on this branch and are not deployed.** Mockups are still waiting on the owner.
   This session does not merge the PR and does not touch the live server.
2. **Deploy `retention-keep` only after Justin's OK (via Chief Of Staff).** Live stays on 5f0ef89 until then.
0. **Justin installs StarPartySetup.exe on the TUF** (INSTALL.txt). Close any host window from start_host.bat first. Double-click the Star Party icon. Quit from the tray when the night is over.
0. **Justin installs StarPartySetup.exe on the TUF** (INSTALL.txt). Close any host window from start_host.bat first. Double-click the one Star Party icon. Closing the window stops the host this app started. Confirm by hand: no console window, no host-key prompt, sidebar in full color, ASIAIR connect after the host answers.
1. **Deploy `retention-keep` only after Justin's OK (via Chief Of Staff).** Live stays on 5f0ef89 until then.
   Command: `bash /workspace/astro/deploy-tools-retention-keep/deploy.sh`. Then
   `bash /workspace/astro/deploy-tools-retention-keep/dry-run-keep.sh`. Rollback:
   `bash /workspace/astro/deploy-tools-retention-keep/rollback.sh`. Deadline: 11:12 AM ET on Nov 27.
2. **IPA rebuild from main (build 2: P2-1, P3-1, P3-2, P3-3 fixes), via Chief Of Staff.**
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
5. **Next approved api image rebuild:** ships the rebuilt SPA (P2-1 chat fix for web users). Not done yet; it needs
   Justin's OK.

6. **rig-features (Nov 24 evening):** done after the merge: raw retention + disk guard (step 12), the mobile
   avatar UI (4), the remaining unblocked steps, and 25 screens for CDS under
   design/redesign_v5/rig_avatars/build_screens/. The status of each is in the "rig-features log" below.

## rig-features log
- 21:55 UTC: merged main 0ad4ead (PROGRESS.md conflict only).
- 22:00 UTC: 46115e3 step 12 raw retention (raw lights kept until 1 day after party end, worker sweep, masters kept, disk guard 15 GB with raw_guard + disk_low/disk_ok events, Download sheet raw line). backend test_raw_retention 13 pass (keep test fails on main: KeyError 'raw'); mobile rawRetention 4 pass.
- 22:06 UTC: CDS tweaks (darkflat order approved): wizard flatDarkLines (one line at SE), Library sortMasters Flats · Flat darks · Darks · Bias + "Master flat dark", calibration_status (only a missing flat warns; flats+flat darks = calibrated) backend + mobile, SubDetails quiet offset row. backend 39 pass (cal status/darkflat/raw), mobile 243/243, tsc clean.
- 22:30 UTC: QA darkflat 581ad03 CHANGES REQUIRED -> fixed (6095d46 + this commit): P2-A 0.5 %, P2-B flat darks validated phone+engine (note, skipped, event, amber live line), P3-A..E, P3-F (Q1 base repro fails on c22db1f with 10.7 %). Reply: /workspace/astro/plans/DARKFLAT_QA_RESPONSE.md. Found + fixed a step-12 regression: recalibrate skipped lights redone on 4 flats when the 5th landed (test_recalibrate hid it behind its first assertion); now only lights fully calibrated ON ARRIVAL are exempt (full_on_arrival), and stale mirrors it.
- 22:30 UTC: avatar UI started: worktree mobile/node_modules is now a real dir of symlinks into the live checkout's node_modules + real copies of expo-image-picker 58.0.10, expo-image-manipulator 58.0.16 and their dep expo-image-loader (staged in /workspace/astro/rf-mods). The live checkout's node_modules is untouched.
- 22:45 UTC: avatar UI part 2 (b856fcc) + CDS build screens:
  - Avatar UI part 2 committed: rig editor photo/crop/"Use as my avatar"/filter, Profile avatar card + rig rows + empty state, Tools sheet "In this room", photo upload (web postFileWeb / native nativeUpload).
  - Suites @ b856fcc: backend full 457 passed / 1 skipped / 0 failed; mobile 260/260, tsc clean.
  - Build screens 01–10 + Library›Masters saved to design/redesign_v5/rig_avatars/build_screens/ (README there lists built vs not built). 11–25 not built yet.
  - Tooling: /workspace/astro/rf-shots/{mock_server.py,shoot.py} (mock on 127.0.0.1:18471; 8791 was already taken by another process, left alone).
  - Open: package-lock not updated for expo-image-picker/manipulator; expo-image-loader is a transitive dep.
- 23:00 UTC: 4742260 package-lock: expo-image-picker 58.0.10, expo-image-manipulator 58.0.16 and their required dependency **expo-image-loader 58.0.3** (covered by the approval, listed here per Justin).
- 23:00 UTC: 482b5e5 QA b856fcc re-review (CHANGES REQUIRED, small): R1/R2 in-stack flat darks use the phone's temp rule (unknown or within 5 C; library reuse keeps +-2 C), R3 Dark_ back to darks only when darks are on, get_stack party-end cache 60 s, P3-E for library master darks. QA tests adopted unedited; each fails on b856fcc. Backend full 461 passed / 1 skipped; mobile 262/262.
- 23:05 UTC: 3a09ab5 raw retention gaps: calibration raws + caches go at party end + 1 day (masters + provenance kept); solo stacks 1 day after the last upload; cleared stacks refuse re-stack/re-calibration/new frames (409); app shows "Raw frames no longer available". 7 new/updated backend tests fail on 482b5e5, pass now; mobile 264/264.
- 23:20 UTC: e8b75fe step 8 leaderboard backend (engine/quality.py, leaderboard.py, party/alltime routes, PSF on ingest, final re-rate at party end). Backend full 512 passed / 1 skipped.
- 23:50 UTC (WIP, not committed yet): backend for screens 11–21 — calibration/plan (checks, skipped reasons incl. "raw frame no longer available"), apply_to (form field + /calibration/apply_to), calib_progress events, host group/exclude (exclude_members; own master/points unchanged), member masters + compare metrics (masters/members, member preview/fits), Download all include=group,members with CDS Q6 names, before_recal render for the 15 slider. tests/test_member_masters.py fails 8/8 on e8b75fe. Mobile: partyFeatures.ts (+8 unit tests), CalibrationSheet (12/13), CalibrationProgress (14), CompareSlider (15/18), live view cal bar + tools-sheet calibration card with the amber cal-skipped line (11), party/masters (16/17/19/20), DownloadAllSheet (21), party/compare (18), party/leaderboard (22/24/25), party/score (23); SubDetails opens from sub rows in 17/23. Mobile 272/272, tsc clean.
- Parent 23:30 UTC: merge main 00452dd (Android release hygiene) into rig-features at the next clean commit, then rerun mobile.
- 00:00 UTC: 2005d19 screens 11–25 committed (the 23:50 WIP; targeted backend 104/104). 904e2f4 = `git merge 00452dd` (clean, no conflicts). Mobile after merge: 277 pass / 1 skipped / 0 fail, tsc clean. The new wifiRebornGradlePatch test reads node_modules: in this worktree the react-native-wifi-reborn symlink was replaced by a patched copy (symlink deleted, live checkout's node_modules untouched).
- 00:05 UTC: 083a0d6 drop hardcoded "about 1 min" restack ETA. Shots 11a–25 + x_sub_details_* in design/redesign_v5/rig_avatars/build_screens (14 and 20b reshot from the final export); README has the built-vs-design table.
- 00:06 UTC: 5b3054e rebuilt tracked web bundle (scripts/build_webapp.sh). Backend full 523 passed / 1 skipped (test_webapp_unified deselected: /docs not mounted; its 1 failure is that harness issue, 4 others pass).
- 00:40 UTC: 0d32add QA 482b5e5 P3-G/H (party-end cache forget(); master dark for flats only when it matches them). QA C1/C2/E1 fail on 75b2656, pass now. Backend full 531 passed / 1 skipped.
- 00:45 UTC: f8fcfd1 CDS 75b2656 must-fixes 1, 2, 5 (scope narrowed by Justin to the rig-photo screens 01–06), plus partial 4/6/7/8/9/14 already done. Mobile 279 tests: 278 pass / 1 skipped. Re-shot 01–06. Not done: 10–13 must-fixes, 7 fixture, 20b bar, nice-to-haves, QA partial findings; tracked web bundle not rebuilt.
- 01:50 UTC: QA 9b3ee71 NOT PASS fixes: c3f509e F-2 (member masters in a background heavy.slot worker; GET status only, no stack lock, coalesced, per-member invalidation; 2 tests fail on 9b3ee71), fe72985 B2 (new-rig Save keeps the rig id; retry re-sends only the photo; bottom toast; rigSave.unit.test.ts), 8f78365 build 3. Backend full 533 passed / 1 skipped; mobile 282 pass / 1 skipped; tsc clean. Then the web bundle rebuild. P3 items skipped. No IPA, no deploy.
- 15:47 UTC: atomic master .npy writes + truncated-master GET 200 (on top of d1df8a5, no deploy). write_npy_atomic (temp in the same dir, flush/fsync, os.replace, fsync dir) for every master_linear.npy and the masters-path caches; group_metrics and other readers treat a truncated/unreadable master as missing, quarantine it to *.npy.corrupt, and GET /masters/members returns 200 and queues a rebuild. Tests in test_master_npy_atomic.py fail 4/4 on d1df8a5, pass now. Backend full 537 passed / 1 skipped; mobile 282 pass / 1 skipped; tsc clean. No frontend change, web bundle not rebuilt. P3 skipped. No IPA, no deploy.
- 16:35 UTC (2026-11-26): QA 42aad06 NOT PASS fixes (no deploy, no IPA, 8791 left alone).
  - `8c5eac7` B1 (P1): build_member_master no longer swallows OSError; worker persists state=error + input sig, backs off, and does not re-queue until GET ?retry=true or new input. test_qa_member_master_error.py failed on 42aad06 (member stayed `running` with repeated Permission denied) and passes now.
  - `8e7d0f6` B2 (P1): heavy.slot is priority-then-FIFO so a waiting calibration runs next ahead of queued member-master builds. test_heavy_priority.py failed on 42aad06 (order m0,m1,m2,cal,…) and passes now.
  - `3712eb6` cache-write gap: cache/{sid}.npy, reference_lum.npy, and the small preview caches use write_npy_atomic. test_cache_npy_atomic.py failed on 42aad06 (in-place np.save of reference_lum.npy) and passes now.
  - Backend full command (this worktree; unlike the earlier 537/1-skipped reports, this run does **not** deselect test_webapp_unified.py):
    `cd /workspace/astro/repo-features && nice -n 19 bash /workspace/astro/repo/deploy/testclean/sp-pytest.sh backend -q --tb=line`
    Result: **546 passed, 1 skipped** (`test_forced_failure_for_cleanup_proof`, only with SP_FORCE_FAIL=1), **1 failed** (`test_webapp_unified::test_real_app_serves_the_export_when_present`, harness PermissionError on `/docs` — same known issue).
    vs QA on 42aad06 (539 passed, 3 skipped, 1 env-only failure of `test_two_rigs_make_one_deeper_master`): same 543-test collection at that SHA. The two-count gap is tests they skipped that passed here, plus they failed the astrometry-index test (it passed here) and we failed the /docs webapp test (it passed on their box). This tip adds 5 tests.
  - Mobile `npm test` 282 pass / 1 skipped; `tsc --noEmit` clean. No frontend change, web bundle not rebuilt.
  - Live (read-only) P2 off-box incident: current api container was recreated at the Nov 25 12:37 PM ET restore, so uvicorn logs from the Nov 24 evening run are gone (no POST /api/me/rigs and no 401s in the current container). Hourly SQL backups through 9:49 PM ET Nov 24, the 12:38 PM ET Nov 25 post-restore dump, and live DB now all show exactly 1 rig: id=1, user_id=4, name "New", created 2026-11-21 10:52:42 ET; `rigs_id_seq.last_value=1`. No stray rig was created. Did not modify live data.
- Open: native-frame member masters (now group-frame from cached registered subs); real restack %; ASIAIR calibration source wiring for apply_to on native; Download all sizes are estimates.

## cuda-stacker log (branch off live 0cede70; off-live, never deployed)
- Goal: optional NVIDIA/CUDA path for the stacker + a Windows benchmark Justin runs on his ASUS TUF A15, to decide on a
  home server with one or two RTX 3060 12 GB.
- `backend/app/engine/gpu.py`: `STACK_BACKEND=cpu|cuda|auto` (default cpu since the QA fixes; was auto). auto = CuPy (`cupy-cuda12x`) imports and a
  CUDA device runs a test kernel, else CPU. CPU code unchanged; GPU variants reuse the same functions with
  `xp=cupy` / `cupyx.scipy.ndimage`: debayer (1024-row bands), warp (spline prefilter + per-band affine, float64
  coords), integrate (same row chunks, so the same per-chunk noise floor; cube, clip and weighted mean on the device).
  Any GPU exception -> logged + the step is redone on the CPU; `STACK_GPU_STRICT=1` re-raises (benchmark);
  `Preempted` always propagates. RunningStack (Live previews), stars, matching and normalization stay CPU.
- Tried: a bigger GPU integration chunk (`STACK_GPU_CHUNK_MB`) for speed: dropped. noise_floor is per chunk, so other
  chunks change rejection (PSNR 44 dB on a noise-only test); the GPU uses the CPU chunking.
- Byte identity: `tests/test_cuda_backend.py::GOLDEN` = sha256 of CPU outputs (debayer, banded debayer, warp order 3/1,
  integrate winsorized/sigma/none + coverage + rejected) computed on the untouched 0cede70 tree; CPU mode and auto-
  without-CuPy must reproduce them.
- No GPU on the box: `backend/tests/fake_cupy` is a strict numpy-backed CuPy (device arrays refuse implicit host
  conversion like real CuPy; fault injection, OOM limit, shared-device OOM across processes). Full suite with the GPU
  branches: `STACK_FAKE_CUPY=1 STACK_BACKEND=cuda python -m pytest`. The parity test uses real CuPy when present.
- Parity tolerance (real GPU): transforms <= 0.05 px at the frame corners; final stack PSNR >= 60 dB over the CPU
  range, max |diff| <= 1 % of range, >= 99.9 % of pixels within 1e-4 of range, NaN masks agree >= 99.99 %. On the shim:
  exact (0 diff).
- Benchmark: `backend/tools/cuda_bench/` (benchmark.py, setup.ps1/.bat, run_benchmark.bat, README.txt,
  requirements-win.txt pinned for Python 3.11-3.13 win_amd64, CuPy 14.2.0 [ctk] = NVIDIA CUDA 12.9 runtime wheels).
  `bash backend/tools/cuda_bench/build_zip.sh` -> `/workspace/astro/cuda-bench/starparty-cuda-bench-<sha>.zip` (vendors
  align/debayer/fitsio/gpu/integrate/preempt/stars). Tests: `tests/test_cuda_bench.py` (levels, parity, OOM stop,
  temp cleanup on error, CPU-only).
- Box shim run at full ASI2600MC size (4 frames): CuPy pool peak ~0.41 GB per stack; CPU integrate dominates
  (~91 s of 122 s for 4 frames on the box). Real GPU numbers only come from Justin's laptop run.
- Never in this branch: no live deploy, no docker, no changes to /workspace/astro/repo.
- QA 90334e1 (CHANGES REQUIRED, /workspace/reviewer/starparty/qa_cuda_90334e1.md) fixed, tests fail on 90334e1 and
  pass now (list in /workspace/astro/cuda-bench/fails-before-90334e1.txt):
  - Engine: default `cpu`, unknown value -> cpu (P2-5); `cuda` without CUDA raises `GpuUnavailable` from
    `gpu.startup_check()` in API/worker startup (P3-3); GPU output with non-finite pixels where the input covers is a
    `GpuResultError` -> CPU redo (debayer: 3x3 NaN neighbourhood; warp: coverage map + bands; integrate: finite vs
    any-valid) (P3-1); warp prefilter = `spline_filter1d` per axis in float64, cast to float32 between axes, like scipy
    (P3-2; byte-identical on the shim); stats counter under a lock; tests use monkeypatch + an env-leak guard (P3-7).
  - Benchmark: keep-awake via SetThreadExecutionState (P2-2); SPILLED/INVALID level when nvidia-smi VRAM >= 97 % of
    total or CuPy pools >= 97 % of the card, not counted, run stops; driver + sysmem note in results.json (P2-3);
    owner.pid / worker-<pid>.pid, workers exit and delete their files when the parent dies, stale
    starparty-cuda-bench-* sweep at start (prints GB freed), console close handler (P2-4); fixed hot-pixel map + more
    stars (aligns at 640x480..3124x2088), exit code 4 when a level fails (P3-4); results/latest.txt (P3-5); per-level
    max temp / SM clock min-max / max power, "NOT comparable" when fewer frames, RTX 3060 estimate removed (P3-7);
    `--cpu-only`.
  - setup.ps1 stops if venv python.exe is missing or `benchmark.py --check` fails (P2-1; pwsh scenario test skips
    without pwsh); README rewritten (P3-6).
  - Shim: `cupy._fake.nan_on`, `FAKE_CUPY_TOTAL_MB`, views count 0 bytes.
- QA e6ff72b (CHANGES REQUIRED, small; /workspace/reviewer/starparty/qa_cuda_e6ff72b.md) fixed; new tests fail on
  e6ff72b, pass now (/workspace/astro/cuda-bench/fails-before-e6ff72b.txt):
  - N1: temp prefix `spcb-run-`; the stale sweep deletes only folders whose owner.pid names a dead PID (also legacy
    `starparty-cuda-bench-*` temp dirs), never pid-less / unreadable ones, never the kit folder or its parents.
  - N2: setup.ps1 prints + saves `sys._base_executable` (python-for-nvidia-setting.txt); results.json records
    python_executable / python_base_executable; README step 5 = Global Settings (revertible) or that base file.
  - N3: spill = nvidia-smi >= 93 % of total, or simultaneous CuPy pool bytes (shared array summed by the parent) +
    k CUDA contexts (measured via nvidia-smi before/after worker start, else 0.5 GB each assumed) >= 93 %;
    SUSPECT flag when GPU phase time per stack > 2x the x1 level.
  - N4: GPU integrate raises GpuResultError when center (count >= 1), sigma or the per-pixel spread (count >= 2)
    or the noise floor is non-finite; CPU path untouched.
  - N5: 3.14 blocker is the NumPy 2.1.3 pin. Kit version + synthetic data v2 in results/summary; older zips not
    comparable.
- QA eb4ece1 (PASS WITH NITS; /workspace/reviewer/starparty/qa_cuda_eb4ece1.md) fixed; Justin keeps the eb4ece1 zip.
  New tests fail on eb4ece1 and pass now (/workspace/astro/cuda-bench/fails-before-eb4ece1.txt):
  - M1: owner.pid of 0, a negative number, or > 2**31-1 (e.g. 99999999999) is kept; pid_alive never raises;
    a liveness error keeps the folder; a sweep exception in main is a warning, not a crash.
  - M2: SUSPECT when per-stack GPU time > 1.3 x k x the x1 time (a full GPU already slows about linearly with k).
    SUSPECT does not count as a fit; the run stops there. README matches the code.
  - M3: setup.ps1 writes python-for-nvidia-setting.txt from Python as UTF-8 with a BOM (non-ASCII user names).

## Host app
Progress logs for the host app live in `docs/host-app/progress/` (core: `docs/host-app/progress/core.md`). Design: `docs/host-app/DESIGN.md`.

host-gui-1: preview URLs keep their access token, old open parties become live, guests do not spawn a party, pulled frames stay counted, and stacked comes from the engine stack. A second uploader cannot delete the live spool. Local Mac signing selects the zip for the current git and refreshes the parent build info. Guest uploads increment the guest-frame counter. uvicorn does not trust X-Forwarded-For. A browser that asks for HTML gets a night error page. On this computer, meaning loopback or one of this machine's own addresses, that page links to the host. A LAN guest sees "Ask the host for a new QR code." The phone picture is the frame's own shape. A frame that is still being saved is described in plain words. Revoke asks again (Click on a pointer, Tap on a touch screen), then can be undone inside about 10 seconds. Undo after that does not sign the kicked guest back in. Disconnect returns the ASIAIR to idle so Connect is visible again. The phone status bar is one scrolling row, and the phone picture letterboxes. Save party, Create invite, and the night idle badge stay at least 4.5:1 under the red overlay. The host page leads with the stack. At 1440, network and this computer sit under the stack, beside party, ASIAIR and invites. The caption uses the preview time, so guest frames count, and ages read in minutes and hours like Last frame. A host pull records a frame without changing ASYNC_INGEST, checks the file without spending the guest rate limit, and schedules the live preview. The per-light wait arrived in 174bc9c, the only commit between fe3eee5 (32.3 s for six real lights) and the 279.8 s run: that commit ingested the host frame on the pull thread. fe3eee5 left the async workers on and returned immediately. 8a46a54 made the restack yield, so the sixth light landed about 4 s after the fifth, and the six lights still took about 83 s because each add_sub still blocked the next pull. The pull now queues the file and returns. Two workers register lights together, and six pulls return in well under a second while a slow stacker is still working. Each sync ingest claims the frame's sha in the in-flight registry before the slow register, and clears that mark when the call returns. A second host worker or a guest upload of the same file is one sub. `_store_sub` checks the sha again under its lock. A restack stays single-flight: one worker per stack, and a failure is tried again up to three times. The full-resolution stall QA saw was two small frames rejected for too few stars, not a stuck restack. A retryable ingest error, including disk full, is queued again with a bound and waits while the disk-full pause is on. A rejected frame is logged and its spool file is removed. A queued light is a fits file plus a json sidecar, renamed into place. Quit or a crash leaves them. The next HostIngest registers each sha once. Revoke grace uses the same clock as the invite book, including the test clock. init_db is serialized so two callers cannot both create the users table. A stream PUT whose Content-Length is not the body is 400. A retryable outage is kept for 30 minutes, not five tries. Disk full shows on the sink status while the queue is held. Workers wait on a condition instead of polling. The sha claim does not read the manifest under the ingest lock. A new light resets the restack failure count. The turned-off line is not repeated by the chat poll. A bad invite asks for a new QR once. On a phone the picture starts below the Back and title pills. Disk full clears the still-being-saved line. Shutdown tests put backend on PYTHONPATH themselves. After the undo window, a guest's own /api/me says the invite was turned off, and the page shows that instead of Sign in. The undo toast hides when the window ends. Quit calls `asiair.stop()` and does not wait out an in-flight register, so SIGTERM is within 2 seconds with the puller running and with the puller already disconnected; the sidecar stays and the next start stacks it. A disk-full pause rechecks free space on the one-second tick, so it resumes without anyone opening the page. A reload during the undo window still gets `/api/me` for that guest; a frame upload is 401. After a restart the status separates Recovered from Pulled and Last frame uses the recovered sidecar time.

QA delta on host-core-3 (NEW-16, NEW-17, NEW-6 redeem, NEW-18, NEW-19): upload auth runs before the body is read and bodies are spilled in 64 KiB pieces; the Playwright loop is closed at web-module teardown; junk redeems do not burn a real invite; the tunnel origin port comes from the network manager.

QA on PR #16 head 9ab8089 (CHANGES REQUIRED, small): the Mac sign scripts were rewriting `Contents/Resources/build_info.json` after codesign. The bundle now stays `signed`; `notarized` is only the parent file outside the `.app`, and only after notarytool and stapler validate. Forged non-global Cf-Connecting-IP values on the tunnel origin share the no-header counter. Uploader startup deletes leftover `*.partial` spool files. Live was not touched. Detail is in `docs/host-app/progress/network.md` and `docs/host-app/progress/mac-pkg.md`.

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
