# Uploader

Last updated: 2026-11-29

## Goal
Guest uploader (`host.uploader.create_uploader` and `python -m host.uploader.run`): redeem an invite, stream each new light to the host, resume after a dropped link, never send the same frame twice. Status page on `127.0.0.1:8742` only. Read-only toward the ASIAIR share.

## Tried
- Coded against DESIGN.md 3.4. `host/contracts/` is not on `host-app-alpha` yet, so this branch carries a verbatim copy. On rebase, take core's copy and drop this one if they differ.
- `host.asiair` is not on the branch. Connect calls `host.asiair.create_source` when that import works. Tests inject a read-only source. The uploader never writes a share path (open mode, link destination, unlink, rename, mkdir are tripwired).
- Upload client speaks DESIGN.md 3.6: `upload_id` = sha256, 4 MiB `Upload-Offset` chunks, `restart: true` only after the server reports a different stored size. A dropped PUT resumes from the next start's `offset`.
- Sent-store is append-only and fsync'd only after `complete` returns 2xx. The queue is `queue.json`, written with `Platform.atomic_replace`. A sha256 already in the sent-store is dropped before any stream call.
- Retries follow `uploadQueue.ts`: classify, `Retry-After` (cap 600 s), exponential backoff 2 s..30 s with 0.75–1.25 jitter, `GET /host/api/health` before the next file after a failure. 507 waits 60 s with `paused_reason=disk_full`. 413/415 are not retried. 401/410 stop the session.

## Known
- Measured on this VM (no GPU, synthetic FITS, fake host):
  - 6 × 52,188,480-byte frames: one sub each, sha256 matched, wall clock 88.0 s including writing the files.
  - Throttled drop (`qa/throttle_proxy.py` + a one-shot close after 6.5 MB) of a 9,000,000-byte frame:
    - 2 MB/s: 7.6 s, resume offset 4,194,304, 3,448,779 body bytes on the dropped chunk (under one 4 MiB chunk).
    - 5 MB/s: 5.4 s, same resume offset, 2,728,466 body bytes on the dropped chunk.
- `python -m pytest host/uploader/tests -q` — 14 passed (2026-11-29).
- Tests use `STARPARTY_HOME` under pytest `tmp_path`. No repo files left behind.

## Port override (2026-11-29, contract)
QA's box already has 8741 taken. The status port follows the host rule:
`STARPARTY_UPLOADER_PORT`, then `uploader.status_port`, then 8742. A taken port
exits within 5 seconds: `Port <n> is in use. Set STARPARTY_UPLOADER_PORT or change status_port in config.json.`
It does not hang and it does not pick another port. Tests bind free ports, not 8741 or 8742.

Fail before the change (`test_port_in_use_fails_within_5s_and_names_the_env_var`):
`AssertionError: assert 'STARPARTY_UPLOADER_PORT' in 'Port 40869 is in use. Close the other Star Party uploader.'`
Pass after: that test, plus precedence and the non-hanging bind, are in
`python3 -m pytest host/uploader/tests -q -k "not six and not throttled"` — **16 passed** in 7.68 s.
The 6×52 MB and throttle tests were not re-run; they do not open the status page.

## Rebase onto host-app-alpha (3d7705a)
Rebased onto `3d7705a` (PR #10). `host/contracts/` matches that tip; this branch does not carry its own copy. Nothing under `host/platform/tests` differs from alpha: no `__init__.py` and no `conftest.py`. PR #7 and PR #9 are still open, so the core-stream test still writes the device row itself. `load_uploader` now returns the real uploader, so `host/tests/test_stubs.py` expects `HttpUploader` unless `HOST_STUBS=1`. The core-stream test clears `party_hub.hub.loop` afterwards so later chat tests do not see a closed loop. One test, `test_core_stream.py`, redeems on `host.core` and streams a 2×2 FITS through the mounted engine on a free port. It passed in 2.15 s. The engine still authorizes sqlite device rows, so the test registers the redeemed token there before the upload. The in-memory invite book does not write that row.

## Sent-store per party (QA F-06)
Lines are `host<TAB>party_id<TAB>sha256`. The same frame can upload to another party. A bare sha256 line is migrated onto the saved session's host and party. Fail before: `test_same_frame_is_sent_to_a_second_party` saw 1 stream start (`assert 1 == 2`). Pass after: that test is in `python3 -m pytest host/uploader/tests -q -k "not six and not throttled"` — 20 passed in 10.17 s. ASIAIR connect imports `host.asiair.create_source` and does not copy share access, settle, or reconnect.

## Pytest package
`host/uploader/tests/__init__.py` makes that conftest `host.uploader.tests.conftest` so it does not shadow `backend/tests/conftest.py` under `pytest host backend`. `host/tests/__init__.py` does the same for `host/tests/conftest.py`. `host/platform/tests` stays as alpha left it (fcntl stand-in inside `test_windows.py` only). The core-stream test also drops the app log handler it installs, so a later capfd test still sees deferral lines. The 6-frame sent-store check expects `host<TAB>party_id<TAB>sha256`.

## Next
- When `host.asiair` lands, run the read-only tripwire against `scripts/smb_write_sim.py` through `create_source`.
- Real-hardware check still open: a real ASIAIR share, and the same stream on Justin's TUF or M1. No GPU work in this area.

## Never-touch
Live server, `deploy/`, `mobile/`, user 4, party 3, stack `fc32ed885bdb`. No secrets in this tree.
