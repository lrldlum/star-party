# Cloud agent brief 03: UPLOADER: guest-side uploader (start_uploader + small status page), resume, no duplicates

You are a Cursor cloud agent. This brief is self-contained. Do the work, open ONE pull request, and stop. Do not message anyone else;
write what you need to say in the PR description and in `docs/host-app/progress/uploader.md`.

- **Repo:** `lrldlum/star-party` (private) — https://github.com/lrldlum/star-party
- **Your branch:** `host-uploader`. Branch off `host-app-alpha`. Open the PR into `host-app-alpha`.
- **Design (normative):** `docs/host-app/DESIGN.md` (section 3 CONTRACTS is the interface; sections 5-10 give platform, ASIAIR, security, QA gate details)
- **Product:** the Star Party Host App, a program Justin runs on his own computer: local Star Party API in single-host mode, the
  existing stacker (CUDA with CPU fallback on Windows, Metal on Mac), local storage, web viewer, LAN or Cloudflare quick tunnel,
  ASIAIR auto-connect and pull (read-only), and a guest uploader. Alpha targets: Justin's ASUS TUF Gaming A15 (Windows, NVIDIA) and
  his M1 Mac (16 GB). Windows alpha Fri Dec 4; Mac signed CPU Sun Dec 6; Metal Mon Dec 7.

## You own (may edit)
- `host/uploader/**` (including `host/uploader/tests/**`, the status page static files under `host/uploader/static/`), `docs/host-app/progress/uploader.md`

## You may NOT touch
`host/core/**`, `host/contracts/**` (CONTRACT CHANGE PR instead), `host/asiair/**` (you import it, you never edit it), `host/network/**`, `host/web/**`, `host/platform/**`, `packaging/**`, `backend/**`, `bridge/**` (reference only), `mobile/**`.

## Common rules (apply to every host-app agent; read them all)

**Repo and branches**
- Repo: `https://github.com/lrldlum/star-party` (PRIVATE, never make it public). Work on the branch named above, opened as a PR
  into `host-app-alpha` (NOT `main`). Never push to `host-app-alpha` or `main` directly.
- Rebase on `host-app-alpha` every day (and before opening/updating the PR). Never edit, force-push or merge another agent's
  branch; if you need something from another area, comment on that agent's PR or open a `CONTRACT CHANGE` PR (it edits
  `docs/host-app/DESIGN.md` and `host/contracts/` together; every agent rebases onto it).
- Stay inside your owned paths (listed below). Touching a path you do not own is a bug in your PR, except to rebase.
- Read first: `AGENTS.md`, `PROGRESS.md`, and `docs/host-app/DESIGN.md`. **Section 3 (CONTRACTS) is normative**: folder layout,
  ports/binding, interfaces, config schema, HTTP API, invite token, dedupe, light identification, partial-file rule, disk cap,
  factories. Code against it from day one. If `host/contracts/` is not on `host-app-alpha` yet, create the same files locally
  verbatim from DESIGN.md 3.4 (same paths); on rebase take the `core` version.
- Keep a short log of what you did, tried and what is next in `docs/host-app/progress/<your-area>.md` (not the root
  PROGRESS.md, to avoid conflicts; `core` links them from PROGRESS.md).

**Hard rules**
- NEVER touch the live Star Party server, `app.polaroystarparty.com`, any Polaroy host, any cloudflared tunnel, any Cloudflare
  account or DNS, or any other machine or network than your own cloud VM. Do not try to reach them. The repo contains
  deployment scripts under `deploy/`: do not run them.
- No secrets in the repo, logs, test output, PR text or commit messages. Never print a secret value. Do not create, request or
  commit tokens, keys, certificates, keystores, passwords, tunnel credentials, Apple/EAS/Expo anything. If a feature needs a
  secret (for example signing), read it only from CI environment variables / GitHub Actions secrets at run time and make the
  step skip cleanly when it is absent.
- No purchases (code-signing certificates, domains, paid services, extra runners). No publishing: no public release, no
  package registry upload, no App Store / TestFlight / Play Store, no mobile build of any kind (no IPA, APK, `eas`, `expo
  prebuild`). Workflow artifacts on the private repo are the only distribution.
- Do not change the live deployment files (`docker-compose.yml`, `Dockerfile`, `deploy/**`) or the mobile app (`mobile/**`).
- The ZWO/Sky-Watcher rig photos are not in this repo and must not be added. Do not add any third-party image.
- The ASIAIR is strictly read-only (DESIGN.md section 8): no write, delete, rename, mkdir, marker file, settings or firmware
  call on an ASIAIR share. Open files read-only.
- The app makes NO system changes: no firewall rules, registry keys, services, scheduled tasks, admin elevation, or Windows/macOS
  settings changes (DESIGN.md section 8).
- Your cloud VM has NO GPU. CUDA and Metal paths are tested only through the fake shims (`STACK_FAKE_CUPY=1` and the shim
  the `metal` agent adds). The real GPU checks happen later on Justin's hardware (ASUS TUF A15 / M1 Mac) run by QA or Justin;
  say in your PR what still needs a real-hardware check.

**Quality rules (from AGENTS.md, approved by Justin)**
- Every bug fix comes with a test that fails before the fix and passes after it. Show both results in the PR.
- If the same error or result happens twice in a row, stop retrying and escalate: write what you expected vs what you saw in a
  PR comment and in your progress log, then continue with other work.
- Tests clean up after themselves: temp directories only (pytest `tmp_path`, `STARPARTY_HOME` pointed at a temp dir), no files
  outside them, no leftover processes or listening ports, no data in the repo tree. A test run must leave `git status` clean.
- Python 3.12, type hints on public functions, pinned dependency versions, `ruff`-clean if `ruff` is configured by `core`.
- Never weaken or delete an existing test to get green. Existing backend tests must still pass (`cd backend && pytest -q`).
- Keep commits small and the PR description factual: what is done, what is not, test commands and results, measured numbers,
  risks, and what needs a real-hardware check.
- Keep usage modest: batch work, no busy-loops, no huge downloads in CI beyond what the brief names.

## Your task

### Goal
Implement `host.uploader.create_uploader(root, platform, config) -> Uploader` and `python -m host.uploader.run`: the same zip in
**uploader mode** for a guest. It watches the guest's ASIAIR share (through `host.asiair.create_source`, with the uploader as the
sink) or a local folder, and uploads each new light to the host's party using an **invite token**, over the LAN or the host's quick
tunnel. It retries and resumes after link drops and never sends the same frame twice. The guest's state is LOCAL only
(`<root>/uploader/`). Strictly read-only on the ASIAIR (that part is the asiair agent's code, but your tests must prove the
whole uploader path never writes to the share).

### Behaviour
- **Setup:** the status page (served on `127.0.0.1:8742` only, per DESIGN.md 3.3) has one field "Host address or invite link" and
  accepts either a pasted invite link (`http://192.168.1.20:8741/join?invite=spi_...` or the `https://...trycloudflare.com/join?invite=...` form) or
  address + token. `configure(UploadTarget)` redeems with `POST /host/api/public/redeem` `{token, device_name}` (3.6), stores the device
  token, `party_id`, `stack_id`, `expires_at` in `<root>/uploader/secrets.json` (never logged), and shows "Connected to <host>, party
  <name>". A 410 shows "This invite is no longer valid. Ask the host for a new link." (plain words); 404 "Unknown invite".
  If the device token expires or gets 401 mid-session, show "The host ended your access" and stop.
- **Uploads** use exactly the stream API of DESIGN.md 3.6: `POST /api/stacks/{stack_id}/subs/stream` with `upload_id = sha256` (64 hex),
  `PUT .../stream/{token}` with `Upload-Offset` in 4 MiB chunks, `POST .../complete`. Resume after any drop from the server's
  `offset` (a 409 with `{"offset": n}` means continue from n); `restart: true` only when the server's meta disagrees on size.
  Retries use the backoff and classification of `mobile/src/asiair/uploadQueue.ts` (`classifyUploadError`, `parseRetryAfter`,
  exponential backoff with 0.75-1.25x jitter, probe `GET /host/api/health` before sending a whole file after a failure, honour
  `Retry-After`; 507 -> `paused_reason="disk_full"` retry every 60 s; 413/415 -> `SinkRejected`, no retry).
- **No duplicates:** `<root>/uploader/sent-sha256.txt` per DESIGN.md 3.8: append-only digest list, loaded into a set at start, `fsync`
  after each line, written ONLY after `complete` returned 2xx. A queued frame whose sha256 is already in the sent-store is dropped
  before any network call. Persist the pending queue to `<root>/uploader/queue.json` (atomic) so a restart resumes.
- **Local sink for the asiair source:** `HttpUploader` implements `FrameSink`: `accept()` enqueues (returns fast; the asiair source
  keeps pulling), a worker uploads one file at a time (lights first), `status()` returns `SinkStatus`.
- **Status page** (plain HTML+JS, no bundler, polling `GET /uploader/status` JSON on 127.0.0.1:8742): a "Connect to ASIAIR" button (calls
  `AsiairSource.start`), the ASIAIR state/address/share/frames pulled/last frame time, the upload state (queued/uploading with %/uploaded/
  failed, host address, tunnel or LAN), and plain-words errors. Routes: `GET /` page, `GET /uploader/status`, `POST /uploader/connect-asiair`,
  `POST /uploader/configure`, `POST /uploader/retry`. The page binds to loopback only and carries a random per-run token as a header/cookie
  so a web page in the guest's browser cannot drive it (CSRF).
- Folder mode (advanced): `source: "folder"` uses `AsiairSource` folder fallback with the same sink.

### Acceptance criteria and tests
1. Against a live `host.core` in stub-or-real mode (when `core` has landed; before that a minimal fake host server in `host/uploader/tests/fake_host.py` that implements the 3.6 redeem + stream endpoints with the real status codes): redeem, upload 6 x 52 MB synthetic FITS, all arrive once.
2. **Throttled link with a mid-upload drop** (`qa/throttle_proxy.py` at 2 and 5 MB/s, plus a proxy that closes the connection after N bytes): resumes from the server offset, bytes re-sent after the drop are less than one chunk, final sha256 matches, one sub per frame.
3. **No duplicates across restart:** kill the uploader after `complete` but before the sent-store flush (inject), restart, resend: the server folds it (same `upload_id`), the sent-store ends with one line; kill after the flush: nothing is sent again. Same frame content under a different name is not sent twice.
4. Error classes: 401 (revoked), 410 invite, 413/415 rejected, 429/503 with `Retry-After`, 507 disk-full pause/resume, host unreachable (offline) backoff; each with the plain-words message.
5. Status fields: all of `SinkStatus` and the ASIAIR block shown on the page and in `/uploader/status`.
6. **Read-only:** an end-to-end test with the asiair source pointed at `scripts/smb_write_sim.py` (or the fake SMB layer used by the asiair agent) asserts zero write operations reached the share while frames flowed to the fake host.
7. The page and API bind only `127.0.0.1:8742`; a request with a foreign `Host` header or without the run token is refused.
8. No data left behind: tests use `STARPARTY_HOME=<tmp>`; spool, queue and sent-store removed; `git status` clean.


## When you finish
Open the PR into `host-app-alpha` with: what is done and what is not, how to run the tests and their results (paste the summary), measured numbers
(sizes, timings) where the brief asks, what still needs a real-hardware check (TUF GPU, M1 Metal, a real ASIAIR), open risks, and any
`CONTRACT CHANGE` you needed. Keep `docs/host-app/progress/<area>.md` current.
