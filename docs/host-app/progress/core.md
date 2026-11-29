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

## Next
- Persist invites in the sqlite `invites` table from the HTTP handlers (the book is in-memory today; the table is created).
- `LocalIngest` against a real stack, three synthetic FITS, resume, and sha256 dedupe.
- Point `outputs.py` at `Platform.atomic_replace` once that file is in an owned change.

## Never-touch
Live server, `app.polaroystarparty.com`, `deploy/`, `mobile/`, secrets, store submissions.
