# Cloud agent brief 05: WEBUI: the host page (Connect to ASIAIR, live status, invites/QR, tunnel toggle, stacks viewer)

You are a Cursor cloud agent. This brief is self-contained. Do the work, open ONE pull request, and stop. Do not message anyone else;
write what you need to say in the PR description and in `docs/host-app/progress/webui.md`.

- **Repo:** `lrldlum/star-party` (private) — https://github.com/lrldlum/star-party
- **Your branch:** `host-webui`. Branch off `host-app-alpha`. Open the PR into `host-app-alpha`.
- **Design (normative):** `docs/host-app/DESIGN.md` (section 3 CONTRACTS is the interface; sections 5-10 give platform, ASIAIR, security, QA gate details)
- **Product:** the Star Party Host App, a program Justin runs on his own computer: local Star Party API in single-host mode, the
  existing stacker (CUDA with CPU fallback on Windows, Metal on Mac), local storage, web viewer, LAN or Cloudflare quick tunnel,
  ASIAIR auto-connect and pull (read-only), and a guest uploader. Alpha targets: Justin's ASUS TUF Gaming A15 (Windows, NVIDIA) and
  his M1 Mac (16 GB). Windows alpha Fri Dec 4; Mac signed CPU Sun Dec 6; Metal Mon Dec 7.

## You own (may edit)
- `host/web/**` (static files in `host/web/static/`, tests in `host/web/tests/`, a mock server in `host/web/mock/`), `docs/host-app/progress/webui.md`

## You may NOT touch
`host/core/**`, `host/contracts/**` (CONTRACT CHANGE PR instead), `host/asiair/**`, `host/uploader/**`, `host/network/**`, `host/platform/**`, `packaging/**`, `backend/**` (read only), `mobile/**` (the existing Expo web export is served as is; do not rebuild it).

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
Build the **host page** served by core at `/host/` (DESIGN.md 3.6): a single static page (plain HTML + CSS + JS modules, **no bundler, no Node build step in CI, no CDN or external requests, no third-party fonts**; everything local so it works offline at a dark-sky site). It talks only to the host API of DESIGN.md 3.6, using `fetch` with the `sp_host` cookie. Code against the API contract with a mock server first; core lands the real routes.

### Page (mobile-friendly, dark theme suitable for night use, red-light-safe dimmable palette)
1. **Login:** on load, if the URL fragment has `#key=<host_key>`, POST it to `/host/api/session`, clear the fragment (`history.replaceState`), then show the page. Without a key or session show "Open this page with the link the Star Party Host console printed" and a field to paste the key.
2. **Header/status:** backend (`cpu|cuda|metal`, GPU name, reason if GPU is not in use), storage used/cap/free with a bar and the plain-words `full_reason`, party name/status/members, version. Poll `GET /host/api/status` every 2 s (back off to 10 s on errors; show "Reconnecting..." not a blank page).
3. **Connect to ASIAIR:** one big button calling `POST /host/api/asiair/connect` (no share paths, no folder setup); an "Advanced" disclosure with an optional address field (`manual_host`) and the folder fallback note. Live status block from `AsiairStatus`: state (searching/connected/reconnecting/error) as a colored badge, ASIAIR address + how it was found, active share, frames pulled / uploaded, last frame time (relative, "12 s ago"), current file with a progress bar, reconnect attempt and `next_retry_in_s` countdown, discovery steps list (collapsed), `last_error` in plain words, a Disconnect button.
4. **Invites:** "Create invite" (label, expiry minutes 5..10080 default 240, max uses 1..100 default 10) -> shows the link(s) (LAN and tunnel) with Copy and a **QR code** (fetched from `GET /host/api/qr?text=` as SVG), shows the token once with a "this is the only time you can see it" note; list with state, expires, uses; Revoke buttons.
5. **Network:** LAN toggle (shows chosen address, candidates dropdown, the address and a QR for `http://<ip>:8741`), tunnel toggle (`starting`/`up` with the URL, Copy, error text), the firewall/local-network hints from `network.hints` when present.
6. **Stacks viewer:** for each stack in `stacks[]` show the latest preview image (`preview_url`, refreshed on a timer and when `subs` increases) and a link "Open full viewer" to `/party/<party_id>` (the existing web viewer). The host creates/renames the party via `PUT /host/api/party` (name, target).
7. **Safety of the page itself:** no inline event handlers; a strict CSP header is core's job, so write the page CSP-friendly (external script/style files only); escape every server string (use `textContent`); never put the host key or invite token into a URL query; never `console.log` them; no `localStorage` of the key (cookie only).
8. **Accessibility:** large touch targets, labels, keyboard operable, works at 360 px width; status colors have text labels too.

### Acceptance criteria and tests
1. `host/web/mock/server.py`: a mock implementing every route the page uses with the exact JSON shapes of DESIGN.md 3.6 (including HostStatus and AsiairStatus with all fields), scriptable scenarios (searching -> connected -> frames ticking -> reconnecting -> error -> disk_full -> invite revoked) so the page can be developed and tested without core.
2. Browser tests with Playwright (Chromium) or, if Playwright cannot run, `pytest` + `jsdom`-free DOM tests of the JS modules via Node's built-in test runner (the repo already uses Node for mobile tests; do not add a bundler): login via fragment, status rendering for each state, plain-words errors displayed, invite create/revoke flow (token shown once), QR image present, LAN/tunnel toggles call the right endpoints with the right bodies, polling backoff on errors, fragment cleared after login.
3. A test that fails if the page loads any external URL (scan `index.html`, JS and CSS for `http://`/`https://` hosts other than relative paths) or uses inline handlers.
4. Screenshot artefacts (PNG, 360 px and 1280 px, for each scenario) saved as a CI artifact, not committed.
5. With `core` merged: a smoke test starts `python -m host.core.run --stubs` and loads `/host/` in the browser against it (skip cleanly if core is not on the branch yet).
6. Tests leave no files or processes; `git status` clean.


## When you finish
Open the PR into `host-app-alpha` with: what is done and what is not, how to run the tests and their results (paste the summary), measured numbers
(sizes, timings) where the brief asks, what still needs a real-hardware check (TUF GPU, M1 Metal, a real ASIAIR), open risks, and any
`CONTRACT CHANGE` you needed. Keep `docs/host-app/progress/<area>.md` current.
