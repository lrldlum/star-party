# Cloud agent brief 08: MAC-PKG: Mac .app (PyInstaller), Developer ID signing + notarization (secrets-optional CI), darwin Platform implementation

You are a Cursor cloud agent. This brief is self-contained. Do the work, open ONE pull request, and stop. Do not message anyone else;
write what you need to say in the PR description and in `docs/host-app/progress/mac-pkg.md`.

- **Repo:** `lrldlum/star-party` (private) — https://github.com/lrldlum/star-party
- **Your branch:** `host-mac-pkg`. Branch off `host-app-alpha`. Open the PR into `host-app-alpha`.
- **Design (normative):** `docs/host-app/DESIGN.md` (section 3 CONTRACTS is the interface; sections 5-10 give platform, ASIAIR, security, QA gate details)
- **Product:** the Star Party Host App, a program Justin runs on his own computer: local Star Party API in single-host mode, the
  existing stacker (CUDA with CPU fallback on Windows, Metal on Mac), local storage, web viewer, LAN or Cloudflare quick tunnel,
  ASIAIR auto-connect and pull (read-only), and a guest uploader. Alpha targets: Justin's ASUS TUF Gaming A15 (Windows, NVIDIA) and
  his M1 Mac (16 GB). Windows alpha Fri Dec 4; Mac signed CPU Sun Dec 6; Metal Mon Dec 7.

## You own (may edit)
- `packaging/mac/**` (PyInstaller spec, entitlements, build scripts, README, tests), `.github/workflows/mac.yml`
- `host/platform/macos.py` and `host/platform/tests/test_macos.py`
- `docs/host-app/progress/mac-pkg.md`

## You may NOT touch
`host/core/**`, `host/contracts/**` (CONTRACT CHANGE PR instead), `host/asiair/**`, `host/uploader/**`, `host/network/**`, `host/web/**`, `host/platform/{__init__,fake,windows}.py`, `packaging/windows/**`, `.github/workflows/{ci,windows,metal-tests}.yml`, `backend/**` (the Metal backend is the `metal` agent's), `mobile/**`, `mac-launcher/**` (an older, unrelated Mac helper; do not reuse or edit).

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
Ship the Mac alpha for Justin's **M1 Mac, 16 GB unified memory** (macOS 14+, arm64): `Star Party Host.app` that runs the same host app
(`python -m host.core.run`) and the uploader mode, built with **PyInstaller**, with **Developer ID signing and notarization in CI when the
secrets exist**, unsigned otherwise. CPU backend first; Metal arrives from the `metal` agent (add its framework pin to the Mac
requirements when it lands; until then the `.app` is CPU-only and says so). Targets: **Mac signed CPU Sun Dec 6, Metal Mon Dec 7**.
Rebase on `host-app-alpha` daily; `core`'s skeleton lands Mon Nov 30.

### Deliverables
1. **`host/platform/macos.py`** implementing `Platform` (DESIGN.md 3.4): root `~/Library/Application Support/StarPartyHost` honouring `STARPARTY_HOME`;
   `cloudflared_path()` = `<app>/Contents/Resources/bin/cloudflared` (bundled in the `.app`) with `cloudflared_download()` = the pinned darwin-arm64 release asset
   (`cloudflared-darwin-arm64.tgz`, release 2026.11.2 or the latest at build time, with a recorded sha256 verified at build time; if the
   asset name differs, discover it from the release and document it); `prevent_sleep` = spawn `caffeinate -i -w <pid>` and terminate it on `release()`; `lan_addresses` (`ifaddr`/`psutil`
   pinned, or parse `ifconfig`), `default_gateway` (`route -n get default`), `wifi_ssid` (`/System/Library/PrivateFrameworks/Apple80211.framework` is NOT to be used; use `networksetup -getairportnetwork en0` or `system_profiler SPAirPortDataType`, returning None when macOS hides the SSID, as it does without Location permission); `firewall_hint` = text only ("macOS may ask whether Star Party Host may accept incoming network connections. Click Allow."); `local_network_hint` = "macOS asks for Local Network access so Star Party can find your ASIAIR. Click Allow; if you clicked Don't Allow, enable it in System Settings > Privacy & Security > Local Network."; `open_browser` (`open`); `free_disk_bytes`; `available_memory_bytes` (`vm_stat`/`sysctl hw.memsize` + pages free/inactive via `psutil`); `file_lock` (`fcntl.flock`); `atomic_replace` = `os.replace`; `default_max_concurrent_stacks() = 1`; `gpu_backends() = ["metal", "cpu"]`. Passes `host/tests/test_platform_contract.py` on `macos-14` in CI; pure-logic parts are unit-tested on Linux with mocked subprocess.
2. **The `.app`** (`packaging/mac/build_app.sh` + `StarPartyHost.spec`): Python 3.12 arm64, double-clicking the `.app` starts the host process (no Terminal window) and opens the browser to `/host/#key=...`; the app has no window of its own, so it logs to `<root>/logs/host.log`, shows its status on the browser host page, and must be stoppable: add a `Stop Star Party Host.command` to the zip (reads the pidfile in `<root>` and sends SIGTERM), and a Quit button on the host page is NOT in scope. The `Info.plist` has `NSLocalNetworkUsageDescription` (the Local Network permission text), `NSBonjourServices` = [`_smb._tcp`], `LSMinimumSystemVersion` 14.0, `LSUIElement` true, and NO other privacy keys. Bundle: the app code (`backend/app`, `host/`, the SPA export), `cloudflared` arm64, `zeroconf`, `smbprotocol`, numpy/scipy/astropy/sep arm64 wheels (pinned to the same versions as `backend/requirements.txt`), and later the metal framework. Report the measured `.app` and zip sizes. Also provide the portable fallback requested earlier: `setup.command` + `start_host.command` + `start_uploader.command` (arm64 Python 3.12 venv, no admin) in the zip next to the `.app`, for when PyInstaller trips on a dependency.
3. **Signing and notarization, secrets-optional.** In `mac.yml`, a `sign-notarize` job runs ONLY if these repository secrets exist (names fixed here; Justin adds them himself, with `packaging/mac/set-mac-signing-secrets.sh`, from his existing Apple Developer team POLAROY TECHNOLOGIES LLC; you never create, see or commit them): `MACOS_CERT_P12_BASE64` (Developer ID Application certificate, base64), `MACOS_CERT_PASSWORD`, `ASC_KEY_ID`, `ASC_ISSUER_ID`, `ASC_KEY_P8_BASE64` (App Store Connect API key `.p8`, base64), `APPLE_TEAM_ID`. Notarization uses an App Store Connect API key, not an Apple ID and not an app-specific password. Steps: import the certificate into a temporary keychain (`security create-keychain`, random password, deleted at the end even on failure), write the `.p8` to a temp file that is deleted on exit (including on failure), `codesign --force --options runtime --timestamp --entitlements packaging/mac/entitlements.plist --sign "Developer ID Application: ..."` over every Mach-O inside the bundle (deep sign inner binaries first: `cloudflared`, `.so`/`.dylib`, Python framework), then the app; `ditto -c -k --keepParent` to a zip, `xcrun notarytool submit --key <p8> --key-id <id> --issuer <issuer> --wait`, `xcrun stapler staple`, `spctl --assess --type execute -vv`, and a re-zip. Hardened-runtime entitlements limited to what PyInstaller needs (`com.apple.security.cs.allow-unsigned-executable-memory`/`disable-library-validation` only if required, justified in comments). When the secrets are absent the job is skipped with a clear log line "Signing skipped: no Apple secrets configured (alpha is unsigned)" and the unsigned artifact is still produced. No secret may appear in logs (mask them, never `echo` them, `set +x`). No App Store, no TestFlight, no Mac App Store certificates. Note in the README that signing/notarization uses Justin's existing Apple Developer team (no purchase) but is optional for the alpha; if Justin has not set the secrets, say exactly which six he must add: `MACOS_CERT_P12_BASE64`, `MACOS_CERT_PASSWORD`, `ASC_KEY_ID`, `ASC_ISSUER_ID`, `ASC_KEY_P8_BASE64`, `APPLE_TEAM_ID`.
4. **README (plain words)** inside the zip and in `packaging/mac/README.md`: (a) Gatekeeper/quarantine on a downloaded unsigned zip: first launch is blocked; open **System Settings > Privacy & Security**, scroll to the "was blocked" message and click **Open Anyway** (on macOS 15 Control-click > Open no longer bypasses Gatekeeper); alternative: `xattr -dr com.apple.quarantine "Star Party Host.app"`; (b) the **Local Network** permission prompt (needed for ASIAIR discovery and LAN mode; what to do if denied); (c) the **firewall** "accept incoming connections" prompt (the only system interaction; the app makes no system changes); (d) `caffeinate` keeps the Mac awake while a party is open (and note that closing the lid still sleeps a MacBook unless on power with a display); (e) where data lives (`~/Library/Application Support/StarPartyHost`); (f) 16 GB: one stack at a time by default; (g) the three network layouts as in the Windows README; (h) signed vs unsigned builds.
5. **`.github/workflows/mac.yml`** (`macos-14` arm64, triggers: PRs into `host-app-alpha`, pushes to `host-mac-pkg`, manual): build the unsigned `.app` + zip (artifact), run the **CPU smoke test** (launch the built app's executable with `STARPARTY_HOME` in a temp dir and `STACK_BACKEND=cpu`, `/host/api/health`, create party, redeem invite, upload 2 small synthetic FITS via the stream API, stack, preview, stop; assert no firewall/launch-agent/login-item added and zero leftovers), then the optional `sign-notarize` job above and re-run the smoke test against the signed/stapled app. GitHub-hosted runners have no usable Metal/MPS GPU: Metal is verified only by the fake shim in CI; the real Metal check runs on Justin's M1 (`pytest -m metal_real` from the `metal` agent). Keep jobs lean (macOS minutes cost 10x on private repos): the macOS job runs on PRs into `host-app-alpha` and manual dispatch only, with pip caching.

### Acceptance criteria
1. `macos-14` workflow green (unsigned path) with the CPU smoke test and artifacts; measured sizes in the PR.
2. `host/platform/macos.py` passes the contract test on `macos-14`; pure-logic tests on Linux.
3. Signing job: validated by a dry-run mode (`SIGN_DRY_RUN=1` prints the exact `codesign`/`notarytool` commands with secrets redacted and skips execution) and by a test that greps the workflow/scripts for any echo of the secret variables; it skips cleanly with no secrets. Report that real signing could not be tested without the secrets.
4. No-system-change check passes (script grep test for `socketfilterfw`, `pfctl`, `launchctl load`, `defaults write`, `spctl --add`, `sudo`, plus CI before/after of `launchctl list` and firewall rule count where readable).
5. README covers every item in deliverable 4, including the macOS 15 Control-click change and the `xattr` alternative.
6. A "known risks" list: PyInstaller + scipy/astropy arm64 hooks, Local Network permission attribution for a non-bundled interpreter (the `.command` fallback runs under Terminal's permission, the `.app` under its own), `caffeinate` with lid closed, notarization turnaround, size.


## When you finish
Open the PR into `host-app-alpha` with: what is done and what is not, how to run the tests and their results (paste the summary), measured numbers
(sizes, timings) where the brief asks, what still needs a real-hardware check (TUF GPU, M1 Metal, a real ASIAIR), open risks, and any
`CONTRACT CHANGE` you needed. Keep `docs/host-app/progress/<area>.md` current.
