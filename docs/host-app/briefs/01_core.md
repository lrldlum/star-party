# Cloud agent brief 01: CORE: single-host API, storage, auth and invites, config, contracts and stubs

You are a Cursor cloud agent. This brief is self-contained. Do the work, open ONE pull request, and stop. Do not message anyone else;
write what you need to say in the PR description and in `docs/host-app/progress/core.md`.

- **Repo:** `lrldlum/star-party` (private) — https://github.com/lrldlum/star-party
- **Your branch:** `host-core`. Branch off `host-app-alpha`. Open the PR into `host-app-alpha`.
- **Design (normative):** `docs/host-app/DESIGN.md` (section 3 CONTRACTS is the interface; sections 5-10 give platform, ASIAIR, security, QA gate details)
- **Product:** the Star Party Host App, a program Justin runs on his own computer: local Star Party API in single-host mode, the
  existing stacker (CUDA with CPU fallback on Windows, Metal on Mac), local storage, web viewer, LAN or Cloudflare quick tunnel,
  ASIAIR auto-connect and pull (read-only), and a guest uploader. Alpha targets: Justin's ASUS TUF Gaming A15 (Windows, NVIDIA) and
  his M1 Mac (16 GB). Windows alpha Fri Dec 4; Mac signed CPU Sun Dec 6; Metal Mon Dec 7.

## You own (may edit)
- `host/contracts/**`, `host/core/**`, `host/__init__.py`, `host/requirements-host.txt`
- `host/platform/__init__.py` (factory) and `host/platform/fake.py`, `host/tests/**` (cross-area and contract tests)
- Host-mode edits in the backend (ONLY behind `HOST_MODE=1`, existing behaviour unchanged): `backend/app/{config,db,storage,security,main,webapp}.py`, `backend/app/engine/{session,heavy,raw_retention}.py` call sites, `backend/app/engine_routes.py` limits and disk-full handling, `backend/app/models.py` (nullable `Device.expires_at`, `Invite` table)
- `.github/workflows/ci.yml` (Linux unit tests), `docs/host-app/progress/core.md`

## You may NOT touch
`host/asiair/**`, `host/uploader/**`, `host/network/**`, `host/web/**`, `packaging/**`, `.github/workflows/{windows,mac}.yml`, `backend/app/engine/{gpu,align,debayer,integrate}.py` and the fake GPU shims (metal), `host/platform/{windows,macos}.py`, `mobile/**`, `deploy/**`.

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

### Why this is first
Every other agent codes against what you land. **Phase A is due Mon Nov 30**: merge a small PR with the contracts and skeleton so
the others can rebase onto real files. Then fill in the real behaviour in rolling PRs.

### Phase A (target Mon Nov 30): contracts + skeleton
1. `host/contracts/` containing, verbatim from DESIGN.md 3.4: `__init__.py` (`API_VERSION = 1`), `types.py`, `asiair.py`, `network.py`,
   `uploader.py`, `platform.py` (dataclasses, Protocols, exceptions). Add a test that imports them.
2. `host/platform/__init__.py` (`get_platform()` by `sys.platform`; `STARPARTY_PLATFORM=fake`), `host/platform/fake.py` (a complete
   `Platform` for tests: temp root, fixed fake LAN address, no real sleep guard), and `host/tests/test_platform_contract.py`
   parametrized over implementations (windows/macos agents add theirs by importing; the test skips an implementation that is not
   importable on the current OS and CI of each OS runs its own).
3. `host/core/stubs.py`: `StubAsiairSource`, `StubNetworkManager`, `StubUploader` (canned, deterministic statuses; the Asiair stub can
   simulate searching -> connected -> frames increasing -> reconnecting), used when a factory (3.13) is missing or `HOST_STUBS=1`.
4. `python -m host.core.run` starts the app (FastAPI on 127.0.0.1:8741 per 3.3), creates `<root>/config.json` and `secrets.json`
   (3.2, 3.5), serves `GET /host/api/health` and the static folder `host/web/static/` at `/host/` (an empty placeholder
   `index.html` if the webui agent has not landed yet), and mounts the existing backend in host mode. Every route in DESIGN.md 3.6
   exists, either real or returning the documented shape from the stubs (`501` is not allowed; use stub data).
5. `.github/workflows/ci.yml`: Linux, Python 3.12, `pytest host backend -q` with `STACK_FAKE_CUPY=1`.
6. Open the PR into `host-app-alpha`, ask for it to be merged first (comment; the GDL merges).

### Phase B (target Wed Dec 2 for the pieces below, then rolling): real behaviour
- **SQLite host mode.** `db.py`: when the URL is sqlite, skip the Postgres-only `ALTER ... IF NOT EXISTS`/`CREATE INDEX IF NOT EXISTS`
  block and add missing columns by inspecting `PRAGMA table_info`; `DOUBLE PRECISION`/`TIMESTAMP WITH TIME ZONE` are only in those
  ALTER statements. `models.py` stays Postgres-compatible. Host mode never imports `processing.py`, `worker.py`, `pipeline/`.
  The whole existing backend suite must pass with `HOST_MODE=1` on sqlite where it applied before.
- **Local storage.** `storage.py`: `STORAGE_BACKEND=local` stores keys as files under `<data_dir>/objects/` (keys sanitized, no `..`,
  atomic writes); `put_bytes/get_bytes/delete_key/ensure_bucket` keep their signatures; callers do not change. Test: path-escape keys
  are refused.
- **Auth and invites** (DESIGN.md 3.6, 3.7, 8): random per-install `jwt_secret` (refuse `dev-only-change-me` in host mode),
  `host_key` + `sp_host` cookie session, host-admin routes with the tunnel-header and `Host` checks (3.3), CORS limited to the bind
  origins, signup/pair/admin/legacy routes disabled (404) in host mode, invite create/list/revoke/redeem exactly as 3.7, `GET /join`,
  `Device.expires_at` (guest_session_days) honoured by `resolve_user`, rate limits (429 + `Retry-After`), generic 410 text.
- **Route-auth enumeration test**: walk `app.routes`, assert every route returns 401/403 without a token except the allow-list in
  DESIGN.md section 8; it fails when a new route is added without being listed.
- **Limits**: size (413), FITS magic and extension (415), per-member rate (429), path confinement (writes only under the party/stack
  folder, tested with `..`, absolute paths, symlink), all behind host mode.
- **Disk cap** (3.11): used/cap/free computed as specified, `storage.full`, `507` on uploads, pause/resume of the `AsiairSource`
  (call `pause("disk_full")`/`resume()`), re-check every 30 s, **no deletions anywhere**; host mode disables `raw_retention` sweeps.
  Tests with a tiny cap and a fake `free_disk_bytes`.
- **Concurrency**: `max_concurrent_stacks` semaphore around stack/integrate work (config or `Platform.default_max_concurrent_stacks()`).
- **Windows-safety ports of shared code** (Linux-testable): `engine/session.py` `_locked` uses `Platform.file_lock` (default impl
  `fcntl` on POSIX, `msvcrt.locking`/lock file on Windows, implemented by `win-pkg` in `host/platform/windows.py`; until then the
  fake and a POSIX default); `engine/heavy.py:available_mb` uses `Platform.available_memory_bytes`; `os.replace` call sites in
  `engine/session.py`/`outputs.py` use `Platform.atomic_replace` (only the ones that can race with open readers on Windows).
- **`core.LocalIngest`** (FrameSink): hands a `PulledFrame` to the engine through the same function `upload_sub` uses, as the host's
  member, idempotent on `sha256` (use `upload_id=sha256`), maps errors to `SinkRetryable`/`SinkRejected`, keeps `SinkStatus`.
- **`/host/api/status`** assembling HostStatus from the real pieces (backend.active via `engine.gpu`, storage, network, asiair,
  ingest, stacks) and the `PUT /host/api/party` party creation (host user, party, stack).
- **Config**: load/validate/atomic save per 3.5; reload on change; the host page may only change the keys listed in 3.5.
- **Entry point polish**: print the URL and the admin-key login URL (`/host/#key=...`) but never log the key; open the browser unless
  `--no-browser`; clean shutdown; plain-language errors for a busy port.

### Acceptance criteria
1. `pytest host backend -q` green on Linux CI with `STACK_FAKE_CUPY=1` and `STARPARTY_PLATFORM=fake`; no leftovers.
2. `python -m host.core.run --stubs` serves every route of DESIGN.md 3.6 with the documented JSON shapes (a test per route checks keys and status codes).
3. Contract tests for invites: format `spi_` + 32 chars, hashed at rest, expiry (inject a clock), revoke kills issued device tokens at once, max_uses, generic 410, 404 unknown, rate limit.
4. Route-auth enumeration test present and passing; admin routes refuse requests with `Cf-Connecting-Ip` or a foreign `Host`.
5. A real-engine integration test: start host mode on sqlite + local storage in a temp root, create a party, redeem an invite, upload 3 small synthetic FITS through the stream API (including a resume after a cut-off PUT), stack, fetch preview; assert sha256 dedupe (same file twice = one sub) and zero leftovers.
6. Disk-full test: tiny cap -> 507, `storage.full`, `pause("disk_full")` called, nothing deleted (tree hash identical), resume when raised.
7. Binding test: only `127.0.0.1:8741` listens by default (use an ephemeral port in the test; assert the bind list from `NetworkManager.bind_addresses()` stub).
8. `docs/host-app/progress/core.md` and a README section `host/README.md` explaining how each other agent plugs in.

### Tests you must also write
Fail-before/pass-after tests for each backend host-mode change (sqlite init, local storage escape, signup disabled, secret refusal, CORS, limits, concurrency semaphore).


## When you finish
Open the PR into `host-app-alpha` with: what is done and what is not, how to run the tests and their results (paste the summary), measured numbers
(sizes, timings) where the brief asks, what still needs a real-hardware check (TUF GPU, M1 Metal, a real ASIAIR), open risks, and any
`CONTRACT CHANGE` you needed. Keep `docs/host-app/progress/<area>.md` current.
