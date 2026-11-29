# Cloud agent brief 07: METAL: STACK_BACKEND=metal for the stacker (MLX or PyTorch MPS, chosen by a quick spike)

You are a Cursor cloud agent. This brief is self-contained. Do the work, open ONE pull request, and stop. Do not message anyone else;
write what you need to say in the PR description and in `docs/host-app/progress/metal.md`.

- **Repo:** `lrldlum/star-party` (private) — https://github.com/lrldlum/star-party
- **Your branch:** `host-metal`. Branch off `cuda-stacker` at commit `0517182` (it exists on the remote as `cuda-stacker`; the QA-passed CUDA stacker). Open the PR into `host-app-alpha`.
- **Design (normative):** `docs/host-app/DESIGN.md` (section 3 CONTRACTS is the interface; sections 5-10 give platform, ASIAIR, security, QA gate details)
- **Product:** the Star Party Host App, a program Justin runs on his own computer: local Star Party API in single-host mode, the
  existing stacker (CUDA with CPU fallback on Windows, Metal on Mac), local storage, web viewer, LAN or Cloudflare quick tunnel,
  ASIAIR auto-connect and pull (read-only), and a guest uploader. Alpha targets: Justin's ASUS TUF Gaming A15 (Windows, NVIDIA) and
  his M1 Mac (16 GB). Windows alpha Fri Dec 4; Mac signed CPU Sun Dec 6; Metal Mon Dec 7.

## You own (may edit)
- `backend/app/engine/gpu.py`, `backend/app/engine/{align,debayer,integrate}.py` (backend dispatch only), new files `backend/app/engine/gpu_metal.py` and tests `backend/tests/test_metal_backend.py`, the fake shim `backend/tests/fake_metal/**`, `backend/tools/metal_bench/**` (a small Mac benchmark), `docs/host-app/progress/metal.md`
- NOTHING else.

## You may NOT touch
every other path: `host/**`, `packaging/**`, `.github/workflows/*` except you may add `.github/workflows/metal-tests.yml` (Linux, fake shim only), `backend/app/{main,db,storage,config,security}.py`, `engine/session.py`, `engine/heavy.py`, `mobile/**`, `deploy/**`, the CUDA code paths (do not change their behaviour or numerics; the CUDA tests must stay green unchanged).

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
Add `STACK_BACKEND=metal` (and make `auto` able to select it through `Platform.gpu_backends()`'s order cuda, then metal, then cpu; implement the selection inside `gpu.py` by probing, not by importing `host.*`) for the three heavy steps the CUDA backend already offloads: **debayer, warp and integrate** (`engine/gpu.py` docstring; `align.py:_warp_gpu`, `integrate.py`, `debayer.py`). Stars detection and normalization stay on the CPU as for CUDA. CPU fallback stays: a failing Metal step is logged and rerun on the CPU (as `gpu.run(step, gpu_fn, cpu_fn)` does), `STACK_GPU_STRICT=1` re-raises. Target: **Metal Mon Dec 7**; the first checkpoint, the spike result, is due **Mon Nov 30**.

### Step 1 (spike, 1 day, write the result in `docs/host-app/progress/metal.md` and the PR description): MLX vs PyTorch MPS
Candidates: `mlx` (Apple's array framework; no `scipy.ndimage`; custom kernels through `mx.fast.metal_kernel`) vs `torch` with the `mps` device (`torch.nn.functional.grid_sample`, `torch.sort`, `torch.median`/`nanmedian` coverage varies by version; float64 is NOT supported on MPS; some ops fall back to CPU with `PYTORCH_ENABLE_MPS_FALLBACK=1`). Judge on: (a) can it express what the code needs: warp = `scipy.ndimage.affine_transform` with `order=3` on spline-prefiltered coefficients (`spline_filter1d` per axis, then resample, `cval=0`, plus an `order=1` coverage pass), integrate = sort/`nanmedian0`/sigma-clip along axis 0 in bands of 256 rows (`integrate.py:nanmedian0`), debayer = the `engine/debayer.py` interpolation; (b) float32 parity with the CPU path; (c) memory behaviour on 16 GB unified memory (bands of `BAND_ROWS=256`, no full-frame float64 temporaries); (d) speed on a 6248x4176 colour frame (you have no Mac: estimate from op counts and document that real timing comes from Justin's M1); (e) wheels: arm64 macOS wheel size and whether it installs without Xcode; (f) PyInstaller friendliness (the Mac `.app` bundles it; report extra data/dylibs needed). **Pick ONE** and justify in 10 lines. Do not implement both. Note that spline prefiltering has no MPS/MLX equivalent: decide between implementing the recursive B-spline prefilter (a causal+anticausal IIR pass; on GPU as a scan or on the CPU with the resample on the GPU), or using the CPU `spline_filter1d` for the prefilter and only the resampling on the GPU. State the parity cost of each (grid_sample's `bicubic` is Catmull-Rom, NOT the cubic B-spline scipy uses, so it will NOT match; do not accept it silently).

### Step 2: implementation
- `gpu_metal.py` provides the same seam as the CuPy one: an `xp`-style module wrapper for the chosen framework with only the ops used (document them), `get_metal()` returning the backend or None, `startup_check()` extended (message names `metal`/framework/device), `device_name`, memory introspection where available, OOM classification (`is_oom`) for the chosen framework, and a pool/cache release (`free_pool`).
- `gpu.py`: `MODES = ("cpu", "cuda", "metal", "auto")`; `auto` tries cuda, then metal, then cpu; `requested_mode()`/`backend_name()`/`reason()` report `metal`; `STACK_BACKEND=metal` without a usable device raises `GpuUnavailable` at `startup_check()` like `cuda`. The host status shows `backend.active`/`reason` from these functions, so keep their return shapes.
- Numerics: all computation float32 (MPS has no float64): where the CUDA path uses float64 intermediates (`float64_coords=True`, `cp.float64` spline output) define the Metal equivalent and the tolerance. Non-finite coverage check (`GpuResultError`) applies to Metal too.
- No change to CUDA code paths or CPU numerics; the existing 60-file backend suite and `tests/test_cuda_backend.py` stay green unchanged.

### Step 3: tests (no GPU in your VM)
- A fake shim `backend/tests/fake_metal/` (numpy-backed, same pattern as `tests/fake_cupy`) selected by `STACK_FAKE_METAL=1` (`conftest.py` change is allowed ONLY to add the shim path, like `STACK_FAKE_CUPY`), so the Metal branches run on Linux CI.
- `backend/tests/test_metal_backend.py`: mode selection and `auto` order (cuda > metal > cpu) with each fake present/absent; `STACK_BACKEND=metal` without a device raises; strict vs fallback; OOM falls back; **float32 parity tests of debayer, warp (order 1 and 3, translation + rotation + scale), coverage mask and integrate (sigma-clip, NaN coverage) vs the CPU path** on synthetic data with explicit tolerances (state them: e.g. max abs diff <= 1e-3 of the dynamic range and mean abs diff <= 1e-5 for float32; justify any looser number); a full small stack through `engine/session.py` with `STACK_BACKEND=metal` + fake shim equals the CPU stack within the tolerance.
- Fail-before/pass-after for any bug you fix in shared stacker code.
- A real-framework test module `backend/tests/test_metal_real.py` marked `@pytest.mark.metal_real` and skipped unless the framework reports a Metal/MPS device (so the same tests run on Justin's M1: `pytest -m metal_real`); include the same parity tests against the real device. `backend/tools/metal_bench/` gives Justin a one-command benchmark (CPU vs Metal for 6 synthetic 6248x4176 frames, times and parity, memory) and instructions.
- A Linux workflow `.github/workflows/metal-tests.yml` running the fake-shim tests (and nothing else).

### Acceptance criteria
1. Spike decision written down with the evidence; one framework implemented.
2. All existing backend tests pass unchanged; the new fake-shim parity tests pass with documented tolerances.
3. `STACK_BACKEND=auto|metal|cpu` behave as specified, with the cuda > metal > cpu order, and CPU fallback on any Metal error.
4. Memory: warp and integrate stay band-bounded (assert via the same peak-memory style test as `tests/test_mem_bounded.py` on the fake shim where meaningful).
5. The PR lists exactly what still needs the real M1 (`pytest -m metal_real`, the benchmark) and the dependency pin (framework version, installable on macOS 14 arm64 Python 3.12) the `mac-pkg` agent must add to the Mac requirements.


## When you finish
Open the PR into `host-app-alpha` with: what is done and what is not, how to run the tests and their results (paste the summary), measured numbers
(sizes, timings) where the brief asks, what still needs a real-hardware check (TUF GPU, M1 Metal, a real ASIAIR), open risks, and any
`CONTRACT CHANGE` you needed. Keep `docs/host-app/progress/<area>.md` current.
