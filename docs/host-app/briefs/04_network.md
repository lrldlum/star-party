# Cloud agent brief 04: NETWORK: LAN bind, address + QR, cloudflared quick-tunnel manager

You are a Cursor cloud agent. This brief is self-contained. Do the work, open ONE pull request, and stop. Do not message anyone else;
write what you need to say in the PR description and in `docs/host-app/progress/network.md`.

- **Repo:** `lrldlum/star-party` (private) — https://github.com/lrldlum/star-party
- **Your branch:** `host-network`. Branch off `host-app-alpha`. Open the PR into `host-app-alpha`.
- **Design (normative):** `docs/host-app/DESIGN.md` (section 3 CONTRACTS is the interface; sections 5-10 give platform, ASIAIR, security, QA gate details)
- **Product:** the Star Party Host App, a program Justin runs on his own computer: local Star Party API in single-host mode, the
  existing stacker (CUDA with CPU fallback on Windows, Metal on Mac), local storage, web viewer, LAN or Cloudflare quick tunnel,
  ASIAIR auto-connect and pull (read-only), and a guest uploader. Alpha targets: Justin's ASUS TUF Gaming A15 (Windows, NVIDIA) and
  his M1 Mac (16 GB). Windows alpha Fri Dec 4; Mac signed CPU Sun Dec 6; Metal Mon Dec 7.

## You own (may edit)
- `host/network/**` (including `host/network/tests/**`), `docs/host-app/progress/network.md`

## You may NOT touch
`host/core/**`, `host/contracts/**` (CONTRACT CHANGE PR instead), `host/asiair/**`, `host/uploader/**`, `host/web/**`, `host/platform/**`, `packaging/**`, `backend/**`, `mobile/**`.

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
Implement `host.network.create_manager(config, platform, port) -> NetworkManager` (DESIGN.md 3.3, 3.4, 3.13): LAN mode, the address and
QR code for the start page, and the cloudflared quick-tunnel manager. You do NOT run the HTTP server (core does); you decide the
bind addresses and run the tunnel process.

### Behaviour
- **Bind addresses (exact, DESIGN.md 3.3):** `bind_addresses()` returns `[("127.0.0.1", port)]`, plus `[(<chosen LAN IPv4>, port)]` only
  when LAN mode is on. Never `0.0.0.0`, never IPv6, never a public address, same port. `set_lan_mode(True, address=None)` picks the
  first private address from `platform.lan_addresses()` (prefers 192.168/16, then 10/8, then 172.16/12; ignores 169.254 unless it is the
  only one and ignores loopback, virtual adapters named like `vEthernet`/`docker`/`utun`/`awdl` when a physical one exists); an
  explicit `address` must be in the candidate list or the call raises a `ValueError("...")` that core maps to 409. `core` rebinds
  the extra socket when the bind list changes; expose `on_change(callback)` for that (plain observer, documented in the module
  docstring and mirrored in `host/network/README.md`; if this needs a contract change, open a CONTRACT CHANGE PR).
- **Address and QR:** `lan_info()` gives candidates, chosen, url `http://<ip>:<port>`; `invite_links(token)` returns
  `{"lan": f"http://<ip>:<port>/join?invite=<token>" or None, "tunnel": f"{tunnel_url}/join?invite=<token>" or None}`; `qr_svg(text)`
  returns a self-contained SVG QR (write or vendor a small QR encoder; **no network call**, no Pillow requirement; if you vendor a library
  it must be MIT/Apache/BSD, pinned, with its licence file kept; a tiny pure-Python QR generator is acceptable). Test: decode the
  produced QR with a test-only decoder (`pyzbar`/`opencv-python-headless`/`zxing-cpp` in dev requirements, skipped if not installable)
  or compare against known-good matrices for fixed inputs.
- **Quick-tunnel manager:** runs `cloudflared tunnel --no-autoupdate --url http://127.0.0.1:<port> --metrics 127.0.0.1:20391` (binary
  from `platform.cloudflared_path()`; if None -> state `error` with "cloudflared is not installed. Run setup again." and no
  download at runtime), parses the public URL with `https://[a-z0-9-]+\.trycloudflare\.com` from its output, states
  `off -> starting -> up -> error`, `restarts` counter; **restarts on unexpected exit** with backoff 2, 4, 8, ... max 60 s and
  captures the new URL; `stop_tunnel()` terminates the process tree (Windows: `CTRL_BREAK_EVENT` / `terminate`, macOS: SIGTERM then
  SIGKILL after 5 s) and leaves no orphan; `start_tunnel()` is non-blocking. A tunnel that never prints a URL within 30 s -> `error`
  ("The tunnel did not start. Check the internet connection."). Never log more than the public URL.
- **No system changes:** no firewall commands, no router/UPnP calls, no registry. Provide `platform.firewall_hint(port)` text only
  through the status (core shows it).
- Only the origin (127.0.0.1:port) and metrics port 127.0.0.1:20391 are used locally by the tunnel.

### Acceptance criteria and tests
1. Unit tests for address selection with fake `Platform.lan_addresses()` (multiple adapters, virtual adapters, link-local only, none -> error text).
2. Bind-address tests: default list is exactly `[("127.0.0.1", port)]`; LAN on adds exactly one entry; off removes it; the list never contains `0.0.0.0` or `::`.
3. Tunnel manager tests with a **fake cloudflared executable** (a small Python script run via the fake platform's `cloudflared_path()`): prints a URL -> `up` with the URL parsed; prints nothing -> `error` after the (injectable) timeout; exits -> restart with the backoff sequence (inject clock) and a new URL; `stop_tunnel()` leaves no process (assert PID gone) and nothing listening; invite links built for LAN-only, tunnel-only and both.
4. QR: valid SVG (parseable XML, no external references), contains a module matrix whose decode equals the input for 5 fixed strings including a 100-char invite link; <= 512 chars supported.
5. A test asserts that nothing in `host/network` calls `netsh`, `New-NetFirewallRule`, `pfctl`, `socketfilterfw`, `reg`, `sc`, `launchctl` or UPnP libs (static grep test).
6. Real cloudflared check is NOT possible in your cloud VM unless you can download the pinned release over HTTPS; do not require it. QA runs the real quick tunnel on the box; note exactly which test commands QA should run in `host/network/README.md`.
7. Leaves no processes, files or open ports after tests.


## When you finish
Open the PR into `host-app-alpha` with: what is done and what is not, how to run the tests and their results (paste the summary), measured numbers
(sizes, timings) where the brief asks, what still needs a real-hardware check (TUF GPU, M1 Metal, a real ASIAIR), open risks, and any
`CONTRACT CHANGE` you needed. Keep `docs/host-app/progress/<area>.md` current.
