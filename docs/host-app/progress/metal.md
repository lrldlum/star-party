# Metal stacker (`STACK_BACKEND=metal`)

## Goal

`STACK_BACKEND=metal` for debayer, warp and integrate, with CPU fallback, float32 parity
against the CPU path, and one concurrent stack on 16 GB unified memory. `auto` tries CUDA,
then Metal, then CPU, probed inside `engine/gpu.py` (no `host` import).

## Spike (MLX vs PyTorch MPS)

Picked **MLX 0.32.5**. Not PyTorch MPS.

The warp has to reproduce SciPy `affine_transform(order=3)` on spline-prefiltered coefficients
(`spline_filter` / `spline_filter1d`, then resample, `cval=0`, `mode='constant'`) plus an
`order=1` coverage pass. Integrate is sort / nanmedian / sigma-clip along axis 0 in the same
row chunks as the CPU. Debayer is the existing 3×3 normalized convolution.

`torch.nn.functional.grid_sample(..., mode='bicubic')` is Catmull-Rom, not the cubic B-spline.
On a 256×1200 band of an 800×1200 frame (a star on noise, data range 2161) Catmull-Rom on the
samples versus SciPy `prefilter=True` was **max |diff| / range = 9.98e-2**, **mean / range =
1.70e-3**. That misses the brief's 1e-3 / 1e-5 budget. MPS also has no float64 and will silently
run some ops on the CPU when `PYTORCH_ENABLE_MPS_FALLBACK=1`. The macOS torch wheel is hundreds
of MB.

MLX has no `scipy.ndimage` either, but the resample is a gather plus the cubic weights, and MLX
runs those array ops on Metal. `mx.sort` / `mx.take_along_axis` cover the median. Debayer is a
mirror pad and a 3×3. Wheel: `mlx==0.32.5` (675,709 bytes, `cp312-macosx_14_0_arm64`) depends on
`mlx-metal==0.32.5` (45,802,982 bytes, `py3-none-macosx_14_0_arm64`). `pip install 'mlx==0.32.5'`
on macOS 14+ arm64, CPython 3.12, no Xcode. PyInstaller has to collect the `mlx` and `mlx_metal`
packages, including their `.metallib` and `.dylib` / `.so` files. That pin is for the mac-pkg agent.

### Prefilter: CPU SciPy, resample on device

Two options, measured against SciPy:

| approach | max \|diff\| / range | mean \|diff\| / range |
| --- | --- | --- |
| CPU `spline_filter(..., output=float32)` coefficients vs per-axis float64 then cast to float32 | 0 (max abs diff 0) | 0 |
| float64 cubic resample of those coefficients vs `affine_transform(..., prefilter=False)` | 0 (max abs diff 0) | 0 |
| **float32 coordinates and accumulation (what Metal runs)** | **1.50e-5** | **6.94e-7** |
| order-1 coverage mask, float32 | 0 disagreeing pixels | max abs diff of the mask field ≤ 6e-8 |
| Catmull-Rom / grid_sample bicubic on samples (rejected) | 9.98e-2 | 1.70e-3 |
| debayer 3×3 float32 vs SciPy `convolve(..., mode='mirror')` | 1.62e-7 | 2.38e-8 |

A float32 IIR on the GPU was not taken. The recursive filter is a scan, Metal has no float64,
and the CPU filter already matches the CPU warp's coefficients exactly (the same choice the CUDA
path makes: float64 per axis, stored as float32). The parity budget is spent only on the float32
resample, and that cost is the 1.50e-5 / 6.94e-7 row. Tests allow max/range ≤ 1e-3 and mean/range
≤ 1e-5 so a real M1 reduction order still passes. The shim runs this float32 math, so CI measures
it.

`mode='constant'` in SciPy is not "out-of-range taps are 0". A coordinate inside `[0, n-1]` uses
reflect taps (edge pixel not repeated); a coordinate outside that interval is 0. `grid-constant`
is the zero-tap version and does not match the CPU warp.

## Tried

- MLX 0.32.5 CPU build (Linux `mlx[cpu]`, not installed into the app env) to check the array API
  the device path calls: `sort` (NaN last, +inf before NaN), `remainder` of negatives matches
  Python, `clip` keeps NaN, `where` / `take` / `take_along_axis` / slice assignment.
  `mx.metal.is_available()` is false on that build, so `STACK_BACKEND=metal` still raises
  `GpuUnavailable` there. Running the same resample on those CPU arrays versus SciPy was
  max/range 6.82e-7 and mean/range 1.58e-8 (40×50 band). Debayer max abs diff 2.44e-4.
  Not shipped; CI uses the fake shim.
- Full backend suite before the core rebase: 616 passed, 7 skipped, 1 failed.
  `tests/test_pipeline.py::test_two_rigs_make_one_deeper_master` raised
  `FileNotFoundError: build-astrometry-index` because the binary is not installed here.
- Rebased onto `host-app-alpha` at `a37d340` (core PR #5). No conflicts. Core's edits are
  `engine/heavy.py` (platform memory) and `engine/session.py` (locks); they do not touch the
  Metal dispatch. After the rebase the same suite was 616 passed, 8 skipped. The astrometry
  test is skipped when `build-astrometry-index` is missing.
- Catmull-Rom resample. Rejected on the numbers above.

## Shim parity (this run, `pytest tests/test_metal_backend.py`)

Worst case on the 96×80 synthetic frames (max |diff| / CPU range, mean / range):

| step | max / range | mean / range |
| --- | --- | --- |
| debayer (four Bayer patterns) | 6.27e-8 | 3.57e-9 |
| warp order 3, translation | 1.81e-7 | 3.05e-8 |
| warp order 3, rotation | 6.08e-6 | 4.41e-7 |
| warp order 3, scale | 5.05e-6 | 4.15e-7 |
| warp order 1, rotation (worst order-1) | 6.78e-6 | 5.31e-7 |
| integrate sigma / winsorized / none | 0 | 0 |

Coverage masks matched exactly (NaN positions and integrate coverage counts). A 160×120 three-light `StackSession` matched the CPU master inside the same tolerance. These are tighter than the 800×1200 spike because the frames are smaller; the spike row above is the one to quote for the resample itself.

## Known

- Fake shim: `STACK_FAKE_METAL=1` and `backend/tests/fake_metal`. Same role as `STACK_FAKE_CUPY`.
- Bands of 256 rows for warp and debayer. Integrate keeps the CPU chunk size so the per-chunk
  noise floor does not move.
- `recommended_max_concurrent_stacks(16 GiB) == 1`. mac-pkg should use that (or hardcode 1) for
  the 16 GB M1. This agent does not edit `host/platform`.
- CUDA paths and CPU numerics are unchanged. `get_cupy` / `reason()` for `auto` without MLX still
  return the old CUDA strings (`test_cuda_backend.py`).

## Next

- Justin or QA, on the M1: `cd backend && pytest -m metal_real` and
  `python backend/tools/metal_bench/benchmark.py` (6×6248×4176). The numbers above are the shim
  and a numpy spike, not a timed Metal run.
- mac-pkg: add `mlx==0.32.5` (pulls `mlx-metal==0.32.5`) to the Mac requirements and collect
  both packages in the PyInstaller `.app`. Default `max_concurrent_stacks` = 1 on 16 GB.

## Never-touch

Live server, user 4, party 3, stack `fc32ed885bdb`, secrets, `deploy/`, `mobile/`, CUDA numerics.
