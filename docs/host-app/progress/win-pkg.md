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
- Core PR #5 is on `host-app-alpha` (`a37d340`). `host/platform/windows.py` imports the
  contract types from `host/contracts`.
- cloudflared `2026.11.2` `cloudflared-windows-amd64.exe` was downloaded and hashed:
  55,470,800 bytes, sha256 `555b46c85582461d189cac30d14ad05480d612613801be9f110b8ce08c5b2113`.
  That is the "55.5 MB" figure (decimal). The same hash is in the GitHub release notes.
- The bench kit's `benchmark.py` is copied into the zip (not edited) so `check_gpu.py` can import it.
  Engine modules are imported without running `engine/__init__.py`, because that file imports
  `session.py`, which imports `fcntl` and does not load on Windows until core replaces the lock.

## Known
- Windows artifact is 3,764,167 bytes (`bytes 3764167`). No venv, wheels, or cloudflared.
  `VERSION.txt` embeds the checkout's short sha, so a pull-request merge commit can change the
  zip name without changing that byte count.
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
- HTTP smoke ran on windows-latest against `host.core.run`: health, party, invite, redeem, engine
  stack, two FITS (`stack counts={'accepted': 2}`). The 8x8 live JPEG was 404; the smoke logs that
  and does not fail. Guest invite tokens are not engine members, so the upload uses a JWT for a
  user row the smoke inserts.
- Windows CI green: https://github.com/lrldlum/star-party/actions/runs/46219442783 (PR) and
  https://github.com/lrldlum/star-party/actions/runs/46220262896 (push of the conftest fix).
  Both logs print `bytes 3764167` (3,764,167). PR #1 merged as e2dab66.
- `host/platform/tests/conftest.py` shadowed `backend/tests/conftest.py` under `pytest host backend`
  (`import conftest` lost `SESSION_TMP`). That failed Linux CI on the merge
  (https://github.com/lrldlum/star-party/actions/runs/46220062411, 2 failed). The stand-in now
  lives at the top of `test_windows.py`. There is no `host/platform/tests/conftest.py`.

- Linux build `packaging/windows/build_zip_linux.sh` vendors Python 3.12.10 embeddable
  (`4acbed6d…`), win_amd64 wheels including cupy-cuda12x 14.2.0, and cloudflared
  `555b46c8…`. The zip is offline after unzip. `start_host.bat` uses the CPU stacker
  when CuPy does not import. GitHub Actions is not used.

## Next
- Justin unzips the Linux-built zip on the TUF and runs `run_tests_windows.bat`.
  That file runs the busy-port test, the job-object and console-close checks, and
  `check_gpu.py` (6 x 6248x4176). Send back `windows-test-results.txt`.

## Never-touch
Live server, `app.polaroystarparty.com`, tunnels, secrets, `backend/**` (including the bench kit),
`mobile/**`, and every host-app path this brief does not own.
