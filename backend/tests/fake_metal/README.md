# fake_metal

Numpy-backed MLX (`mlx.core`) for the Metal stacker path when no Apple GPU is present.
`STACK_FAKE_METAL=1` puts this directory on `sys.path` (see `tests/conftest.py`), the same way
`STACK_FAKE_CUPY=1` selects `tests/fake_cupy`.

The shim runs the same array ops `gpu_metal.py` sends to real MLX, so the parity tests measure
that math against SciPy. It is not a Metal device: `STACK_BACKEND=metal` still requires
`FAKE_METAL_DEVICES` (default 1). Set it to `0` to exercise "no device".

Knobs (process-local, tests reset them):

- `FAKE_METAL_DEVICES` — device count the probe sees (default 1).
- `FAKE_METAL_MEM_LIMIT_MB` — allocation cap; exceeding it raises `MemoryError` with "out of memory".
- `mlx.core._fake.fail_on` — name passed to `_check` that raises `RuntimeError`.
- `mlx.core._fake.nan_on` — name passed to `_poison` that writes NaNs into a float result.
- `mlx.core.metal.get_peak_memory()` — high-water mark of arrays allocated through the shim.
