# Cloud agent brief 06: WIN-PKG: Windows portable zip, setup.bat/start_host.bat, CUDA wheels, windows-latest CI with CPU smoke test

You are a Cursor cloud agent. This brief is self-contained. Do the work, open ONE pull request, and stop. Do not message anyone else;
write what you need to say in the PR description and in `docs/host-app/progress/win-pkg.md`.

- **Repo:** `lrldlum/star-party` (private) — https://github.com/lrldlum/star-party
- **Your branch:** `host-win-pkg`. Branch off `host-app-alpha`. Open the PR into `host-app-alpha`.
- **Design (normative):** `docs/host-app/DESIGN.md` (section 3 CONTRACTS is the interface; sections 5-10 give platform, ASIAIR, security, QA gate details)
- **Product:** the Star Party Host App, a program Justin runs on his own computer: local Star Party API in single-host mode, the
  existing stacker (CUDA with CPU fallback on Windows, Metal on Mac), local storage, web viewer, LAN or Cloudflare quick tunnel,
  ASIAIR auto-connect and pull (read-only), and a guest uploader. Alpha targets: Justin's ASUS TUF Gaming A15 (Windows, NVIDIA) and
  his M1 Mac (16 GB). Windows alpha Fri Dec 4; Mac signed CPU Sun Dec 6; Metal Mon Dec 7.

## You own (may edit)
- `packaging/windows/**` (setup.bat, setup.ps1, start_host.bat, start_uploader.bat, requirements-host-win.txt, build script, README.txt, tests), `.github/workflows/windows.yml`
- `host/platform/windows.py` (the Windows `Platform` implementation) and `host/platform/tests/test_windows.py`
- `docs/host-app/progress/win-pkg.md`

## You may NOT touch
`host/core/**`, `host/contracts/**` (CONTRACT CHANGE PR instead), `host/asiair/**`, `host/uploader/**`, `host/network/**`, `host/web/**`, `host/platform/{__init__,fake,macos}.py`, `packaging/mac/**`, `.github/workflows/{ci,mac}.yml`, `backend/**`, `backend/tools/cuda_bench/**` (copy its approach; do not edit), `mobile/**`.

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
Ship the Windows alpha as a **portable zip** for Justin's **ASUS TUF Gaming A15 (64 GB RAM, NVIDIA laptop GPU)** only, like the benchmark kit
(`backend/tools/cuda_bench/{setup.bat,setup.ps1,run_benchmark.bat,requirements-win.txt,README.txt,build_zip.sh}`, which QA already passed):
no installer, no tray, no signing, no auto-update. Target: **Windows alpha Fri Dec 4** (rebase daily; `core`'s skeleton lands Mon Nov 30).
The 5090 PC and CUDA 12.8/sm_120 are out of scope.

### Deliverables
1. **`host/platform/windows.py`** implementing `Platform` (DESIGN.md 3.4): root `%LOCALAPPDATA%\StarPartyHost` honouring `STARPARTY_HOME`;
   `cloudflared_path()` = `<app>\bin\cloudflared.exe` if present; `cloudflared_download()` = the pinned release asset
   `cloudflared-windows-amd64.exe` (release 2026.11.2, 55.5 MB) with a recorded sha256 (compute it from the real asset when you
   can reach GitHub; the setup script verifies and refuses a mismatch); `prevent_sleep` via `SetThreadExecutionState`
   (`ES_CONTINUOUS|ES_SYSTEM_REQUIRED`, ctypes, released on `release()`); `lan_addresses` (ctypes `GetAdaptersAddresses` or `ipconfig` parse with a
   locale-safe approach; prefer a stdlib-only implementation, `psutil` allowed if pinned); `default_gateway`; `wifi_ssid` via `netsh wlan show interfaces` (read-only
   query; returns None if unavailable); `firewall_hint(port)` text only ("Windows may ask to allow Star Party Host on private networks. Click Allow access."); `local_network_hint` None;
   `open_browser`; `free_disk_bytes` (`shutil.disk_usage`); `available_memory_bytes` via `GlobalMemoryStatusEx`;
   `file_lock` via `msvcrt.locking` on a lock file; `atomic_replace` = `os.replace` retrying 5 x 100 ms on `PermissionError`;
   `default_max_concurrent_stacks() = 2`; `gpu_backends() = ["cuda", "cpu"]`. It must pass `host/tests/test_platform_contract.py` on `windows-latest`. Pure-logic parts are unit-tested on Linux with mocked ctypes/subprocess.
2. **Zip layout** (built by `packaging/windows/build_zip.py`, a Python script so it runs on `windows-latest` and Linux):
   `StarPartyHost-<shortsha>\{setup.bat, setup.ps1, start_host.bat, start_uploader.bat, README.txt, VERSION.txt, requirements-host-win.txt, app\ (backend/app, host/, bridge ideas not needed, the SPA export), bin\ (empty; setup fills it)}`. CRLF line endings on scripts/text. The zip contains code only (no venv, no wheels, no cloudflared); report the measured zip size.
3. **`setup.bat` -> `setup.ps1`** (same pattern as the bench kit: `powershell -NoProfile -ExecutionPolicy Bypass`, for this window only, no admin, no policy change; everything stays in the unzipped folder): check `nvidia-smi` (warn, do not fail, if absent -> CPU only), find 64-bit Python 3.12 (3.11/3.13 ok, 3.14 refused with the same message as the bench kit), create `venv`, `pip install -r requirements-host-win.txt` (pinned: the backend requirements MINUS `psycopg`, `boto3`; plus `smbprotocol`, `zeroconf`, `cupy-cuda12x[ctk]==14.2.0`, `cuda-toolkit==12.9.2`, numpy 2.1.3, scipy 1.18.1, astropy 8.0.2, sep 1.4.1, the same pins as `backend/requirements.txt` and `backend/tools/cuda_bench/requirements-win.txt`), download and sha256-verify `cloudflared.exe` into `bin\`, run the CUDA check as the bench kit does, print "CUDA OK: NVIDIA GeForce RTX ..." or the CPU-only notice, finish with "Setup finished". `setup.bat -CpuOnly` skips the CUDA wheels (used by CI).
4. **`start_host.bat`**: activates nothing global, runs `venv\Scripts\python.exe -m host.core.run`, keeps the console window open (`pause` on exit/error), opens the browser to the host page (core prints/opens `/host/#key=...`). **`start_uploader.bat`** runs `-m host.uploader.run`. Neither creates firewall rules, registry keys, services or scheduled tasks, or needs admin (a test greps the scripts for `netsh advfirewall`, `reg add`, `sc create`, `schtasks`, `New-NetFirewallRule`, `Set-ExecutionPolicy`, `Start-Process -Verb RunAs`).
5. **README.txt** for Justin (plain words, numbered steps like the bench kit's): Unblock the zip (right-click > Properties > Unblock) before unzipping; SmartScreen "Windows protected your PC" -> More info > Run anyway (unsigned in the alpha); Windows Defender Firewall prompt: choose **Private networks** and Allow access (the only interaction; the app changes nothing); Python 3.12 install steps; GPU Mode Ultimate/Standard (not Eco), charger plugged in, Armoury Crate Performance/Turbo; NVIDIA "CUDA - Sysmem Fallback Policy" note as in the bench README; the three network layouts (ASIAIR hotspot 10.0.0.1 with no internet/LAN unless Ethernet; ASIAIR in Wi-Fi Bridge mode; venue Wi-Fi) and which features work in each; where data lives (`%LOCALAPPDATA%\StarPartyHost`, how to move it with `data_dir`); disk cap in `config.json`; how to send logs.
6. **`.github/workflows/windows.yml`** (`windows-latest`). It runs only by manual dispatch (`workflow_dispatch`) or a tag `v*` / `host-alpha-*`. It does not run on push or on pull request. See `docs/CI.md`: a merge is gated on `pytest host backend` passing on the agent VM and on the box, plus the QA gate, with those results recorded in the PR. Windows itself is verified on Justin's laptop with `run_tests_windows.bat`. When the workflow is dispatched: checkout; Python 3.12; build the zip (artifact `StarPartyHost-win-<sha>.zip`); **install-and-smoke test (CPU)**: unzip into a temp dir, run `setup.bat -CpuOnly` (or the equivalent ps1 flags) offline-safe where possible, start `start_host.bat` equivalent with `STARPARTY_HOME` in a temp dir and `STACK_BACKEND=cpu`, call `/host/api/health`, create party, redeem an invite, upload 2 small synthetic FITS via the stream API, wait for the stack/preview, stop, assert no firewall rule / registry key / service was added (compare `netsh advfirewall firewall show rule name=all` rule count and `Get-Service` count before/after), assert zero leftover files outside the temp dir, upload logs (redacted) as an artifact. Cache pip wheels. No secrets needed. Keep the job under 20 minutes (private-repo Windows minutes cost 2x).
7. **CUDA path in CI** is exercised only through `STACK_FAKE_CUPY=1` (no GPU on runners). Add a `packaging/windows/check_gpu.py` that Justin/QA run on the TUF: prints driver, CUDA version, `cupy` device name and compute capability, free VRAM, `gpu.startup_check()`, and stacks 6 synthetic 6248x4176 frames on CPU and GPU printing times and max abs difference (reuse `backend/tools/cuda_bench/benchmark.py` helpers by import or copy the minimal bits; do not edit the bench kit).

### Acceptance criteria
1. The workflow is green on `windows-latest` with the CPU smoke test; the zip artifact exists with the measured size reported in the PR.
2. `host/platform/windows.py` passes the contract test on `windows-latest`; pure-logic tests pass on Linux.
3. The no-system-change checks (script grep test + CI before/after rule/service counts) pass.
4. `setup.ps1` handles: no NVIDIA driver (CPU-only message), Python 3.14 (refuse), missing Python (message with the python.org link), a second run (idempotent), a path with spaces and a non-ASCII user name, a failed sha256 (aborts, deletes the bad download).
5. `README.txt` reviewed against the bench kit README for tone and completeness; includes every item in deliverable 5.
6. A "known risks" list in the PR: `_anon_memmap` on Windows (TemporaryFile + np.memmap, delete-on-close while mapped), `os.replace` while a reader holds the file, long paths, antivirus scanning of large FITS writes, laptop thermal throttling. Report what you could test on `windows-latest` (they do run real Windows) and what must wait for the TUF.


## When you finish
Open the PR into `host-app-alpha` with: what is done and what is not, how to run the tests and their results (paste the summary), measured numbers
(sizes, timings) where the brief asks, what still needs a real-hardware check (TUF GPU, M1 Metal, a real ASIAIR), open risks, and any
`CONTRACT CHANGE` you needed. Keep `docs/host-app/progress/<area>.md` current.
