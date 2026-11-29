# Cloud agent brief 02: ASIAIR: read-only discovery, share pick, watch, pull and reconnect (Python port of mobile/src/asiair)

You are a Cursor cloud agent. This brief is self-contained. Do the work, open ONE pull request, and stop. Do not message anyone else;
write what you need to say in the PR description and in `docs/host-app/progress/asiair.md`.

- **Repo:** `lrldlum/star-party` (private) — https://github.com/lrldlum/star-party
- **Your branch:** `host-asiair`. Branch off `host-app-alpha`. Open the PR into `host-app-alpha`.
- **Design (normative):** `docs/host-app/DESIGN.md` (section 3 CONTRACTS is the interface; sections 5-10 give platform, ASIAIR, security, QA gate details)
- **Product:** the Star Party Host App, a program Justin runs on his own computer: local Star Party API in single-host mode, the
  existing stacker (CUDA with CPU fallback on Windows, Metal on Mac), local storage, web viewer, LAN or Cloudflare quick tunnel,
  ASIAIR auto-connect and pull (read-only), and a guest uploader. Alpha targets: Justin's ASUS TUF Gaming A15 (Windows, NVIDIA) and
  his M1 Mac (16 GB). Windows alpha Fri Dec 4; Mac signed CPU Sun Dec 6; Metal Mon Dec 7.

## You own (may edit)
- `host/asiair/**` (including `host/asiair/tests/**`), `docs/host-app/progress/asiair.md`
- test helpers you add under `host/asiair/tests/` (sim harness wrappers, a recording SMB server hook)

## You may NOT touch
`host/core/**`, `host/contracts/**` (open a CONTRACT CHANGE PR instead), `host/uploader/**`, `host/network/**`, `host/web/**`, `host/platform/**`, `packaging/**`, `backend/**` except reading, `bridge/**` (reference only, copy ideas, do not edit), `scripts/asiair_sim.py` and `scripts/smb_write_sim.py` (reference; add wrappers in your own tests).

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
Implement `host.asiair.create_source(config, platform, data_dir, root) -> AsiairSource` (DESIGN.md 3.4, 3.13): the "Connect to ASIAIR"
engine used by BOTH the host (sink = core's `LocalIngest`) and the guest uploader (sink = the uploader's `HttpUploader`). Port
the logic of `mobile/src/asiair/discovery.ts, sync.ts, watch.ts, uploadQueue.ts` (+ `names.ts`, `listing.ts`, `fits.ts`, `connection.ts`,
`readTuner.ts`) to Python on top of `bridge/stacktogether_bridge` ideas and the **`smbprotocol`/`smbclient`** stack (NOT the Windows SMB
client, no `net use`, no `mount_smbfs`, no Windows or macOS setting changes; guest login with `username="guest", password=""`,
`require_signing=False`, as `bridge/.../watch.py:_smb`). Behavioural specs to port as pytest cases: `mobile/test/asiair.unit.test.ts`,
`asiair.e2e.test.ts`, `asiairNetwork.unit.test.ts`, `smbResilience.unit.test.ts`, `v5Sync.unit.test.ts`.

### Behaviour (all normative in DESIGN.md 3.8-3.10 and 7)
- **Discovery order:** typed address (advanced, `manual_host`, `manualOnly`), `10.0.0.1` when `platform.wifi_ssid()` matches
  `^ASIAIR[_-]?` or the local IP is in `10.0.0.0/24`, Bonjour `_smb._tcp` via `zeroconf` (ASIAIR-named first) and `asiair.local`, the
  gateway (`platform.default_gateway()`), then a /24 sweep of TCP 445 (32 concurrent, 800 ms probe). Each step is recorded in
  `AsiairStatus.steps`.
- **A host counts only** when a guest SMB login succeeds AND one share of `["EMMC Images","Udisk Images","Images","Samba"]` answers.
  A NAS-like host with other shares is never picked.
- **Active share:** per DESIGN.md section 7 item 3.
- **Watch and pull:** scan every `scan_interval_s` (12) the light roots (`Autorun/Light` first, `Plan/Light`, `Plan`); identify lights per 3.9
  (header peek of the first 5,760 bytes with a read-only open, then fallback name/folder rules, header wins on conflict, derived
  products skipped, calibration counted not pulled); partial-file rule per 3.10 (3 polls x 2.0 s unchanged, 2,880-byte multiple, header-promised
  size, post-copy stat unchanged, 120 s max wait, baseline with `backfill_minutes` 10); copy into `<data_dir>/spool/asiair/`
  streaming while hashing sha256; call `sink.accept(PulledFrame)`; delete the spool file only after `accept` returned; honour
  `pause()/resume()`.
- **Dedupe** per 3.8: prefilter key `(share,path,size,mtime_ns)`, content sha256 decides, seen-store `<root>/asiair-seen.json` written atomically.
- **Reconnect:** on any SMB error or timeout: `reconnecting`, backoff `[1,2,4,8,16,30,60]` s then every 60 s, full re-discovery after 3
  failed reconnects to the same address, resume a partial file from the held bytes when remote size+mtime are unchanged, never
  duplicate. No thread leaks; `stop()` returns within 2 s.
- **Sink errors:** `SinkRetryable` -> keep the frame in the spool and retry with backoff (do not mark seen); `SinkRejected` -> mark
  seen, record `last_error` in plain words.
- **Status:** fill every field of `AsiairStatus` (plain-words `last_error`, e.g. "Cannot see an ASIAIR on this network. Join its Wi-Fi
  (ASIAIR_...) or check the address.").
- **Advanced fallback:** `folder_fallback` ingests a local directory/USB drive through the same pipeline (read-only).
- **Strictly read-only.** Expose a tiny facade (`ReadOnlyShare`) with only `stat`, `scandir`, `open_rb`/`read`; no other SMB call exists
  in the package. No marker files, no writes to the share, no settings or firmware calls (the phone app's "Send to ASIAIR" feature,
  `mobile/src/asiair/sendToAsiair.ts`, is NOT ported).

### Acceptance criteria and tests (all must pass on Linux CI; real SMB tests run against the sims when Samba/impacket are available, else use an in-process fake with the same API and mark the real-sim variants `@pytest.mark.sim`; QA runs the sims)
1. Discovery against `scripts/asiair_sim.py` on the fake hotspot address `10.0.0.1` and on a LAN address (`127.0.0.23`), and a NAS-like SMB host (the `127.0.0.22` decoy) that must NOT be picked, plus a host with SMB but no ASIAIR share. (In CI without Samba: a fake SMB layer implementing the same calls.)
2. Discovery order unit tests (mock transport) mirroring `discovery.ts` tests: manualOnly, hotspot first, bonjour then mdns, gateway, sweep; steps recorded.
3. Light identification table tests for 3.9 including every conflict case (header Light in `Dark/`, header Dark in `Light/`, `Preview` folder, `Master*`, missing header).
4. Partial-file rule: a file growing in place is not pulled until stable; the exact numbers (3 polls, 2.0 s); a file whose header promises more than its size is not pulled; baseline vs backfill window.
5. Mid-pull drop: kill/restart the share (or the fake layer) during a 52 MB pull; state goes `reconnecting`, backoff observed (inject clock), resumes, the sink receives each sha256 exactly once; the spool is empty afterwards.
6. Dedupe: same content under a new name/mtime is skipped (`frames_skipped_duplicate`); same name with new content is pulled; seen-store survives restart.
7. **Read-only tripwire (QA also writes one):** run the whole pipeline against `scripts/smb_write_sim.py` (writable) with a hook that logs every SMB2 command, and against a monkeypatched `smbclient` that raises on any call except `stat/scandir/open_file(mode="rb")`; fail on any write/delete/rename/mkdir/set-info/append/delete-on-close or any open with write access; tree hash and mtimes identical before and after; plus a static test that greps `host/asiair` for forbidden calls (`remove, unlink, rename, mkdir, rmdir, open_file` with a non-`rb` mode, `write`, `utime`, `chmod`).
8. Status fields all populated across searching/connected/reconnecting/error.
9. Real-size frames: pull `Light_M42_60.0s_Bin1_gain100_20261121-213012_-10.0C_0013.fit`-sized files (52,188,480 bytes; generate synthetic 6248x4176 16-bit FITS in tests, do not commit frames) over a throttled link (use `qa/throttle_proxy.py` in front of the sim when available). Memory stays bounded (stream in 1 MiB chunks; never `read()` the whole file).
10. No temp files left; `git status` clean after tests.

### Interfaces you depend on
`FrameSink`, `PulledFrame`, `AsiairStatus`, `Platform` (`wifi_ssid`, `default_gateway`, `lan_addresses`) from `host.contracts`. Until `core` lands them, use the verbatim copies from DESIGN.md.


## When you finish
Open the PR into `host-app-alpha` with: what is done and what is not, how to run the tests and their results (paste the summary), measured numbers
(sizes, timings) where the brief asks, what still needs a real-hardware check (TUF GPU, M1 Metal, a real ASIAIR), open risks, and any
`CONTRACT CHANGE` you needed. Keep `docs/host-app/progress/<area>.md` current.
