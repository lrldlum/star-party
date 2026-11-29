# Metal benchmark (Justin's M1)

CPU against `STACK_BACKEND=metal` for 6 synthetic 6248×4176 RGGB frames: debayer, a
rotation/translation warp, and a sigma-clipped integrate. Prints seconds, float32 parity
(max and mean absolute difference over the CPU data range) and MLX memory.

From the repo, with the pin from `docs/host-app/progress/metal.md` already installed
(`pip install 'mlx==0.32.5'`, macOS 14 arm64, Python 3.12, no Xcode):

```bash
python backend/tools/metal_bench/benchmark.py
```

`--quick` uses a 96×80 pair of frames so the script can be imported and timed on a machine
that is not the M1. `--out path.json` also writes the report; the default is stdout only.

Real-device parity is the same check as `cd backend && pytest -m metal_real`. GitHub's
Linux runners have no Metal GPU; CI runs `tests/test_metal_backend.py` with `STACK_FAKE_METAL=1`.
