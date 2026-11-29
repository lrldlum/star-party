# win-pkg progress

Last updated: 2026-11-29

## Goal
Portable unsigned Windows zip for Justin's ASUS TUF Gaming A15 (x64, NVIDIA CUDA laptop GPU):
`setup.bat` / `start_host.bat` / `start_uploader.bat`, no system changes, `windows-latest` CI that
builds the zip and runs a CPU install plus smoke. Reuse the CUDA bench kit (Python 3.12.10,
`cupy-cuda12x[ctk]==14.2.0`, `cuda-toolkit==12.9.2`).

## Tried
- Rebased onto host-app-alpha a37d340 (core PR #5). setup.ps1 CloudflaredSha stays
  `555b46c8…`, the pin in `host/platform/cloudflared.py`. HTTP smoke now starts
  `host.core.run` (health, party, invite, redeem, two FITS through the stream API).
  `session.py` still imports `fcntl` at load time, so setup copies `fcntl_compat.py`
  into the venv as `fcntl.py`. The host then locks with `Platform.file_lock`.

- windows-latest unit tests, 2026-11-29: 30 passed, 1 failed. `Get-FileHash` was not a loaded
  cmdlet in Windows PowerShell on that runner, so the cloudflared check always saw an empty hash.
  setup.ps1 now hashes with `System.Security.Cryptography.SHA256` instead.
- `host-app-alpha` has no `host/contracts` or `host/core` yet (core skeleton is scheduled after this).
  `host/platform/windows.py` imports the contract types when they exist and otherwise uses the same
  dataclasses from DESIGN.md 3.4.
- cloudflared `2026.11.2` `cloudflared-windows-amd64.exe` was downloaded and hashed:
  55,470,800 bytes, sha256 `555b46c85582461d189cac30d14ad05480d612613801be9f110b8ce08c5b2113`.
  That is the "55.5 MB" figure (decimal). The same hash is in the GitHub release notes.
- The bench kit's `benchmark.py` is copied into the zip (not edited) so `check_gpu.py` can import it.
  Engine modules are imported without running `engine/__init__.py`, because that file imports
  `session.py`, which imports `fcntl` and does not load on Windows until core replaces the lock.

## Known
- Zip is about 3.72 MB compressed (249 entries, about 7.3 MB uncompressed). The SPA export is
  157 files, about 6.1 MB uncompressed. No venv, wheels, or cloudflared. The workflow log prints
  the exact `bytes` count for the artifact.
- Zip layout: `StarPartyHost-<sha>\{setup.bat, setup.ps1, start_host.bat, start_uploader.bat, README.txt, VERSION.txt, requirements-host-win.txt, check_gpu.py, cuda_check.py, engine_loader.py, app\backend\app, app\host, app\backend\tools\cuda_bench\benchmark.py, bin\}`.
  Scripts and text files are CRLF.
- Local fake-CuPy check (`check_gpu.py --fake-cupy --frames 2 --width 640 --height 480`): startup_check cuda,
  device "FakeCuPy (numpy shim, no GPU)", CPU stack 0.373 s, GPU stack 0.369 s, MAX_ABS_DIFF 0.0.
- Linux unit tests: 26 passed, 5 skipped (the skipped ones run setup.ps1 on Windows).
- `setup.bat -CpuOnly` (and a missing `nvidia-smi`) skips the CUDA wheels and still prints `Setup finished`.
  Python 3.14 and a missing Python stop with the bench kit's python.org message. A bad cloudflared
  sha256 deletes the download and stops.
- CI smoke (`packaging/windows/smoke_test.py`) installs with `-CpuOnly`, checks the platform object,
  runs `check_gpu.py --fake-cupy` at 640x480 (the CUDA path, no GPU), and compares firewall-rule count,
  service count, and `HKCU/HKLM\Software\StarPartyHost` before and after.
- HTTP smoke (health, party, invite redeem, two FITS, preview) runs only when `host.core` imports.
  On this commit it is skipped: core is not on `host-app-alpha` yet. The steps are in `smoke_test.py`.

## Next
- Rebase onto `host-app-alpha` once core lands, drop the local contract dataclasses, and let the HTTP
  smoke run for real.
- Justin or QA runs `check_gpu.py` with no flags on the TUF (6 x 6248x4176, real CUDA).

## Never-touch
Live server, `app.polaroystarparty.com`, tunnels, secrets, `backend/**` (including the bench kit),
`mobile/**`, and every host-app path this brief does not own.
