# mac-pkg progress

Last updated: 2026-11-29

## Goal

Mac alpha for Justin's M1: `Star Party Host.app` (PyInstaller, arm64, macOS 14), Developer ID
signing and notarization when six secrets are set, unsigned otherwise. CPU only until Metal lands.

## Done

- `host/platform/macos.py` implements Platform (DESIGN.md 3.4): Application Support root,
  `STARPARTY_HOME`, bundled cloudflared path, pinned 2026.11.2 darwin-arm64 download
  (`sha256 f6d58eeec91ad1ec5fd1f7e4a587303772929b2625be5d24068033851c36ff55`, member `cloudflared`),
  `caffeinate -i -w <pid>`, ifconfig / route / networksetup parsing, fcntl lock, `os.replace`,
  one stack at a time, backends `metal` then `cpu`. No system changes.
- `packaging/mac/`: spec, entitlements (unsigned executable memory + disable library validation,
  justified for PyInstaller hardened runtime), build script, portable `.command` fallback,
  Stop command, README (Gatekeeper including the macOS 15 Control-click change, Local Network,
  firewall, caffeinate and a closed lid, data folder, 16 GB, three network layouts, signed vs unsigned).
- Signing uses an App Store Connect API key: `xcrun notarytool submit --key --key-id --issuer`.
  The `.p8` is a temp file deleted on exit. Secret names: `MACOS_CERT_P12_BASE64`,
  `MACOS_CERT_PASSWORD`, `ASC_KEY_ID`, `ASC_ISSUER_ID`, `ASC_KEY_P8_BASE64`, `APPLE_TEAM_ID`.
  `set-mac-signing-secrets.sh` is what Justin runs on his Mac. It prints names only.
- `.github/workflows/mac.yml` on `macos-15` (GitHub no longer runs the `macos-14` label; the
  job is cancelled with "macos-14-arm64-us-xl is not supported"). The runner is still arm64.
  `LSMinimumSystemVersion` stays 14.0. Unit tests, unsigned `.app` + zip, CPU smoke,
  launch-agent and firewall before/after, signing dry run, then a sign job that skips cleanly
  when the secrets are absent.
- `host/contracts/` is not on `host-app-alpha` yet (core lands Mon Nov 30). `macos.py` imports
  `DownloadSpec` and `LanAddress` from contracts when that package exists, and uses the same
  dataclass shapes until then. `host/tests/test_platform_contract.py` is run by CI when it appears.

## Tried

- First macos-15 build (run 46215799913) died in `fetch_cloudflared.py` with
  `ModuleNotFoundError: No module named 'host'`. The script's parent is
  `packaging/mac`, so the repo root is one directory up, not two. A subprocess
  test with an empty `PYTHONPATH` failed before the fix and passes after it.
- GitHub `macos-14`: the job is cancelled in about two seconds with
  "The configuration 'macos-14-arm64-us-xl' is not supported". The image was retired.
  CI uses `macos-15` (arm64) instead. The app still declares macOS 14.0 as its minimum.
- Notarizing with an Apple ID and an app-specific password. Replaced, with Justin's approval, by
  the App Store Connect API key and the six secret names above. The brief's signing section,
  the README, and DESIGN.md section 6 use those names.

## Known

- `host.core` is not on this branch. Double-click logs that and exits. CI sets `STARPARTY_CI_SMOKE=1`
  so the built executable serves health, a party, an invite, two synthetic FITS, a CPU mean stack
  (numpy/astropy/Pillow) and a JPEG preview. When `host.core` imports, that stand-in is not used.
- Real signing cannot be executed here. The secrets are not in the repo. The dry run prints the
  codesign and notarytool commands with the values redacted. CI will skip notarization until Justin
  runs the secret script.
- Measured `.app` and zip sizes come from the manual `macos-15` job (this VM is Linux). The workflow is `workflow_dispatch` only. GitHub retired the `macos-14` image.
- cloudflared 2026.11.2 `cloudflared-darwin-arm64.tgz` is 19889939 bytes, one member `cloudflared`,
  Mach-O arm64 (`MH_MAGIC_64`, `CPU_TYPE_ARM64`).

## Metal pin (host-metal PR #6)

- `requirements-mac.txt` pins `mlx==0.32.5` and `mlx-metal==0.32.5` (the metallib, about 46 MB).
- The spec bundles `mlx/lib/libmlx.dylib` and `mlx/lib/mlx.metallib`. The build copies the
  metallib next to every `libmlx.dylib`. Signing signs `.so`/`.dylib` then `.metallib`, deepest
  path first, then the app.
- `STACK_BACKEND` defaults to `auto`. Concurrency stays 1. On the macos-15 runner, MLX's
  own probe selected Metal (the 8-element kernel returned the right total), so the live
  probe is allowed to be `metal` or a clean CPU fallback. The smoke always asserts
  `classify_probe(imported, no device)` is `cpu` / `no Metal device`, and the frames
  still stack on the CPU. `mlx_imported=yes` is required in the built app.
- The first PyInstaller run died in the stock astropy hook (`pytest.importorskip("matplotlib")`).
  `packaging/mac/hooks/hook-astropy.py` collects `astropy.io` only.

- Smoke on 63b850a reached the built app, then HTTP 500. The log said
  `mlx_imported=no` (`ImportError`) and `stack failed: FileNotFoundError`.
  `fix_mlx_links.py` rewrites `@rpath/libmlx.dylib` to `@loader_path/lib`, then the
  bundle is ad-hoc signed again. The astropy hook now ships the package data, not
  only `astropy.io`, which is what a frozen import looks up.

- Rebased onto host-app-alpha `a37d340` (core). `cloudflared_download()` uses
  `darwin_arm64_download_spec()`. The pin is the Mach-O sha256
  `8654fbdc9057f3e13e95f7892f417f8643113bee1b91ee2388fd0acb05210d55`, not the tarball.
  A normal launch calls `host.core.run`. CI smoke still sets `STARPARTY_CI_SMOKE=1`.

- Green run https://github.com/lrldlum/star-party/actions/runs/46219503147 (before the size cut)
  app_bytes=1731703031 (1.61 GiB) zip_bytes=413965753 (395 MiB). CPU smoke passed. The sign job
  ran and skipped: no Apple secrets. Bootloader minos 11.0, sdk 12.1. Plist minimum stays 14.0.
- Rebased onto host-app-alpha `844df03` (Metal PR #6). Slim build
  https://github.com/lrldlum/star-party/actions/runs/46221894021 imported mlx 0.32.5 and the
  probe logged `metal unavailable, CPU`. Prune left app_bytes=376820210 and zip_bytes=140464083.
  The stack then failed with `No module named 'astropy.tests'` because `astropy/__init__.py`
  imports `astropy.tests.runner` at startup. That package is kept; numpy, scipy, and nested
  astropy test data are still removed. The metallib kept is the copy beside `libmlx.dylib`.
- `build_info.json` `mac_signing` is `unsigned` after the build, `signed` inside the
  bundle (written before codesign and never changed after), and `notarized` only in
  the parent file outside the `.app`, after notarytool and stapler validate succeed.
  A failed notarization does not say `notarized`. GitHub Actions does not sign;
  `sign_notarize_local.sh` on the M1 does. `.github/workflows/mac.yml` is dispatch-only.
- `host/tests` and `host/network/tests` have `__init__.py` so their conftest modules are
  not the bare name `conftest`. `host/platform/tests` has no conftest: host-network removed
  it, and a package marker there imports `host.platform` before the Windows fcntl stand-in
  in `test_windows.py`. `host/conftest.py` still installs that stand-in for the host tree.
- Rebased onto host-app-alpha `6035c2f` (includes Metal `844df03` and host-network). The PR
  was dirty against `844df03`, so GitHub was not starting the pull_request Mac build.

## Next

- Confirm the next macos-15 run: smoke green, app under 600 MB, zip under 250 MB, probe line
  `mlx=0.32.5` / `metal unavailable, CPU`, sign job skipped.
- Justin builds and notarizes on his M1: `bash packaging/mac/build_local.sh`, then
  `bash packaging/mac/sign_notarize_local.sh`. GitHub Actions is dispatch-only and does not
  hold the certificate. `set-mac-signing-secrets.sh` is deprecated. Guide: `docs/MAC_LOCAL_BUILD.md`.
- Real-hardware check: M1 Gatekeeper, Local Network prompt, firewall prompt, closed-lid sleep, and
  a real ASIAIR. Metal is a later check (`pytest -m metal_real`).

## Never-touch

Live server, tunnels, user 4, party 3, stack fc32ed885bdb, App Store / TestFlight / Mac App Store,
and any secret value in the repo or the logs.
