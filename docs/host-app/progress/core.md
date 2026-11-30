# core

## Goal
Land the host-app contracts, factories, stubs and entry point on `host-core`, including the QA port rule, then the host-mode backend behaviour those routes need.

## Tried
- Contracts copied from DESIGN.md 3.4 into `host/contracts/`, with the imports each file needs so they import.
- Port selection is `STARPARTY_PORT`, then config `port`, then 8741. Busy ports fail within 5 seconds. `port_fallback: true` tries the next 10. Tests bind an ephemeral port, never 8741.
- SQLite init no longer sends Postgres `ALTER ... IF NOT EXISTS`. That statement raises `sqlite3.OperationalError` (covered by a test). Local storage refuses `..`, absolute keys and symlink escapes.

## Tests
- `pytest host -q`: 41 passed, 2 skipped (windows and macOS platform implementations are not on this branch).
- `pytest backend -q` with `STACK_FAKE_CUPY=1`: 598 passed, 6 skipped, 1 failed before the skip. The failure was `test_pipeline.py::test_two_rigs_make_one_deeper_master` (`build-astrometry-index` missing). That test is now skipped when `shutil.which` cannot find the tool.

## Known
- `host/platform/windows.py` and `host/platform/macos.py` are not in this PR. The contract test skips them until those agents land.
- `outputs.py` `os.replace` sites are outside this area's owned paths. `session.py` uses `Platform.atomic_replace` for the replaces that can race with readers.
- Invites are enforced by `host/core/invites.py` (format, hash, expiry, revoke, max uses, 410/404, rate limit). The `Invite` table and nullable `Device.expires_at` are on the models. A full engine upload of three synthetic lights through a running host process is not in this PR yet.
- Cloudflared 2026.11.2 pins live in `host/platform/cloudflared.py`. Windows amd64 is `555b46c85582461d189cac30d14ad05480d612613801be9f110b8ce08c5b2113` (55,470,800 bytes, from host-win-pkg and the release checksum). Darwin arm64 tgz is `8654fbdc9057f3e13e95f7892f417f8643113bee1b91ee2388fd0acb05210d55` from the official release checksums. A test checks `setup.ps1`, `windows.py` and `macos.py` against those pins when those files are in the tree.
- The host signup test runs in a child process. Importing `app.main` in the same pytest process left the hub's event loop closed and broke later backend tests. CI sets `RAW_DISK_MIN_FREE_GB=0` because a runner with under 15 GB free would skip saving the raw lights those tests expect.
- No GPU on this VM. `backend.active` stays `cpu`. CUDA and Metal still need Justin's TUF and M1.

## Conftest packages
`pytest host backend` imported every bare `tests/conftest.py` as `tests.conftest`, so a host conftest shadowed `backend/tests/conftest.py`. `host/tests` is a package. `host/tests/test_conftest_packages.py` fails if a `host/**/tests` directory with a `conftest.py` (or a parent under `host/`) has no `__init__.py`. The Windows fcntl stand-in stays in `test_windows.py`. `host/platform/tests/conftest.py` is gone on alpha (`3d7705a`, PR #10) and this branch does not add it back.

## QA follow-up (host-core-2)
- Invite expiry compares `expires_at`. `STARPARTY_TEST_NOW` applies only when `STARPARTY_TEST_MODE=1`. Admin revoke is `DELETE /host/api/invites/{id}` with the host key; the page hook is `starpartyHost.revokeInvite`.
- Tunnel guest rate limits are per invite/device token (public 30/min, redeem 10/min) with global ceilings 300 and 100. They no longer share one IP bucket.
- `port_fallback` applies to `STARPARTY_PORT` as well (`port+1`..`port+10`). Health reports `network.port`. `tunnel.metrics_port` is null when ephemeral. SMB port: `STARPARTY_ASIAIR_SMB_PORT`, `asiair.smb_port`, 445. Uploader port: `STARPARTY_UPLOADER_PORT`, `status_port`, 8742.
- Docs: Mac signing secrets are only `MACOS_CERT_P12_BASE64`, `MACOS_CERT_PASSWORD`, `ASC_KEY_ID`, `ASC_ISSUER_ID`, `ASC_KEY_P8_BASE64`, `APPLE_TEAM_ID`. Brief 04 says QA uses a fake cloudflared. §10.5 and §10.6 describe `scripts/asiair_sim.py` and `scripts/smb_write_sim.py`.

## Invite sqlite
Host mode writes invites, guest device-token hashes and revocations into sqlite (`host/core/invite_store.py`). Redeem joins the engine stack, so `POST /api/stacks/{id}/subs/stream` accepts the device token with no manual insert. A new app on the same database still accepts it. Revoke blocks new joins at once; the device token keeps working until the undo window ends, then a stream start is 401 with "This invite was turned off". `host/tests/test_invite_sqlite_stream.py`.

## QA review (a37d340)
CORE-4 (sqlite device token, `resolve_user`, and the engine stack from `PUT /host/api/party`) is the invite-persistence commit; the stream test checks the frame file inside that stack. CORE-2 is `GET /health`, the same handler as `GET /host/api/health`, and the test requests `/health`. The rest of that review (Windows exclusive bind, flushed console lines, config upload limits, disk recheck, capped copy, tunnel `Cf-Connecting-IP`, POST `/join`, private secrets, atomic master FITS, revoke path, `mac_signing`) is on this branch with tests.

## QA gate 58b0953 (host-core-3)
Oversize uploads are refused before Starlette spools them. Config reloads on the disk tick. Cf-Connecting-IP is trusted only on the tunnel origin port. Unknown tokens share the client bucket. Admin POST/PUT require JSON and a same-origin Origin. The login page and session refuse tunnel headers. CI installs Playwright and impacket. Copy text says "on this computer", sizes say MiB, and the connect form accepts bracketed IPv6.

## QA delta 06de5dd (still host-core-3)
- NEW-16: upload routes check the member token before reading the body, then spill to a temp file in 64 KiB pieces. Calibration, rig photos, subs, stream PUT, quick preview, `/api/uploads` and diag are covered. Diag caps at 256 KiB while streaming. A missing token writes nothing.
- NEW-17: the Playwright browser fixture is module-scoped and clears the loop it leaves on the thread, so `asyncio.run` in the live-preview test works after the web tests.
- NEW-6: unknown redeem tokens share the client IP and do not spend the real invite's bucket or the global redeem ceiling.
- NEW-18: the network manager listens on its own loopback origin and cloudflared targets that port. The host copies `origin_port` from the manager. Cf-Connecting-IP is per client only there.
- NEW-19: auth enumeration sends `{}` and no longer treats 415 as an auth result.

## GUI round host-gui-1
Guest join uses a dark page with the party name. A host party is `live` for the guest app, and the same-origin page sends the redeem cookie. Pulled ASIAIR frames go through `HostIngest` into the open party's stack. Night mode is a red multiply layer, on after 18:00, toggled with N.

The second pass counts `stacks[].subs` from the stack manifest and increments `frames_received_from_guests` on a guest upload. The uploader takes an flock before it sweeps `.partial` files and binds its port before the worker starts. `sign_notarize_local.sh` picks `StarPartyHost-mac-<git>.zip` and rewrites the parent `build_info` from the bundle. uvicorn runs with `proxy_headers` off, so a rotating `X-Forwarded-For` stays on the loopback lockout. The Mac seal hash is taken at `codesign --force` and ignores the stapled ticket.

The third pass serves a night HTML error page when the browser asks for `text/html`, confirms revoke with "Tap again to revoke" plus Undo, and uses one night muted colour (`#f03a2a`) on the host and the uploader. The host page leads with the stack, then party, ASIAIR, and invites. A phone guest sees the live picture and a plain "Live · N subs" line.

A host pull calls `_ingest_sync` for that frame only. It does not assign `ASYNC_INGEST`, so a guest upload in the same moment stays on the async path. The pull thread queues the file and returns; two workers register lights together, so the next pull is not waiting on `add_sub`. That wait arrived in 174bc9c, which ran ingest on the pull thread. fe3eee5 had left the async workers on. The in-progress mark is the content sha, claimed before register and cleared in a `finally`. A guest upload of that same file, or a second host worker, does not add a second sub, and `_store_sub` checks the sha again under its lock. A restack stays one worker per stack and retries a failure at most three times. A retryable ingest error is queued again, and disk full waits out the pause. A rejected frame is logged and the spool file is removed. The spool is a fits file plus a json sidecar. A later start registers each sha once. Revoke grace follows the invite clock. `init_db` is one caller at a time. A stream body that is shorter than Content-Length is 400. Retryable ingest is kept for 30 minutes. Disk full shows on the sink while the queue waits. Workers wait on a condition. The sha claim reads the manifest before the ingest lock. A new light resets the restack failure count. A cloud device token does not import `host`. A revoked invite cannot upload, including after a restart; the party page still has the undo window. Disk full is rechecked without a status poll. A bad spool sidecar is quarantined. Quit stops ingest workers within a couple of seconds and the next start stacks what was left. A lying Content-Length on `POST /api/diag/events` is 400. The pull still checks the file name, size, FITS header and disk space, and it does not spend the per-member rate limit. `HostIngest._drain` holds a lock so two status polls cannot queue the same held frame twice. Revoke blocks new joins at once and signs current guests out only after about 10 seconds, so Undo in that window keeps them signed in. Undo after the window restores the link and leaves those devices signed out. Disconnect sets the ASIAIR back to idle. "Open the host page" is only when the TCP client is loopback or one of this machine's own addresses. A frame that is still being saved is described in plain words. Quit stops the ASIAIR puller and abandons an in-flight register instead of joining it on every shutdown path, so SIGTERM returns within 2 seconds with the puller running and after disconnect; the sidecar is still there and the next start stacks that light. Disk full rechecks free space on the one-second pause tick, with no status poll. A reload during the undo window still resolves `/api/me` for that guest, and a frame upload stays 401. Recovered lights are counted on their own, and Last frame uses the sidecar time instead of saying no frames yet. A shutdown error from a closed executor keeps the spool file. SIGTERM also drops non-daemon pool threads so Quit stays within 2 seconds, and the fits file and sidecar are unchanged for the next start. Undo clears the device expiry a refused upload wrote during the window, including after a restart. A body shorter than Content-Length closes the connection so the next keep-alive request is not an empty 400. A missing or broken sidecar is rebuilt from the FITS header when that header says light, and quarantined only when it does not. While pulling is paused, the disk loop checks free space every second, so an empty ingest queue still resumes without a page open. Quit stops the puller and returns. A stuck pool thread may os._exit only after the tunnel is stopped, the spool is fsynced, and the log is flushed. Undo puts back the device expiry from before the revoke. A guest row with no expiry is given a finite session and is never treated as forever. A body longer than its Content-Length is cut to the declared bytes, answered 413 or 422, and the connection is closed. The spool file is `<sha>__<origin>`, so a missing sidecar can be rebuilt from Light_ or from an ASIAIR light folder even when the header has no IMAGETYP. While pulling is paused, free space and the saved config are checked every second, and the full file recount still runs on its usual interval, so a higher cap, a lower free-space reserve, or deleted files lift the pause with no page open.

## Next
- `LocalIngest` against a real stack, three synthetic FITS, resume, and sha256 dedupe.
- Point `outputs.py` at `Platform.atomic_replace` once that file is in an owned change.

## Never-touch
Live server, `app.polaroystarparty.com`, `deploy/`, `mobile/`, secrets, store submissions.
