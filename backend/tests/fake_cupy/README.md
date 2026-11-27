# fake_cupy: a numpy-backed stand-in for CuPy (tests only)

The box has no GPU, so the CUDA code path (backend/app/engine/gpu.py and the `xp=cupy` branches of debayer, warp and
integrate) is exercised with this shim. It is put on `sys.path` by `tests/conftest.py` when `STACK_FAKE_CUPY=1`
(run the suite with `STACK_FAKE_CUPY=1 STACK_BACKEND=cuda`), and by `tools/cuda_bench/benchmark.py --fake-cupy`.

It is deliberately strict, like real CuPy:
- "device" arrays are `FakeArray` wrappers, not numpy arrays; `np.asarray(device_array)` and
  `host_array[...] = device_array` raise `TypeError` (CuPy: "Implicit conversion to a NumPy array is not allowed"),
- `cupy.*` / `cupyx.scipy.ndimage.*` functions refuse host (numpy) arrays with ndim > 0,
- so a missing `cp.asarray` / `cp.asnumpy` fails here the same way it would on a GPU.

Extras for tests: `cupy._fake.fail_on = "affine_transform"` makes that call raise (fallback tests);
`FAKE_CUPY_MEM_LIMIT_MB` makes allocations past the limit raise `cupy.cuda.memory.OutOfMemoryError`
(`FAKE_CUPY_SHARED_DIR` shares that limit across processes); `FAKE_CUPY_CALL_LOG=file` appends call counts at exit;
`cupy._fake.calls` counts calls per function;
`cupy._fake.nan_on = "convolve"` (or `"ndarray.sum"`) poisons that call's float output with NaNs (bad-result tests);
`FAKE_CUPY_TOTAL_MB` sets the reported device size (VRAM-full / spill tests); the default memory pool reports live / peak "device" bytes.
It says nothing about real GPU speed or float rounding on a GPU.
