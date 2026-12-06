"""CPU vs Metal for 6 synthetic 6248x4176 frames.

One command, from the repo, with MLX installed (``pip install 'mlx==0.32.5'`` on the M1)::

    python backend/tools/metal_bench/benchmark.py

Prints JSON to stdout: seconds, float32 parity against the CPU path, and MLX memory.
``--quick`` uses a tiny shape so the script can be smoked on a machine without 16 GB free.
The full run is for Justin's M1. It does not write into the repo unless ``--out`` is set.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve()
BACKEND = HERE.parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.engine import gpu  # noqa: E402
from app.engine.align import Transform, warp  # noqa: E402
from app.engine.debayer import debayer  # noqa: E402
from app.engine.gpu_metal import (  # noqa: E402
    CATMULL_ROM_MAX_REL,
    CATMULL_ROM_MEAN_REL,
    PARITY_FLOAT32_MAX_REL,
    PARITY_FLOAT32_MEAN_REL,
    device_name,
    memory_bytes,
    recommended_max_concurrent_stacks,
)
from app.engine.integrate import IntegrationParams, integrate  # noqa: E402


FULL = (4176, 6248)  # ASI2600-class, height x width
N_FRAMES = 6


def _frame(h: int, w: int, index: int) -> np.ndarray:
    rng = np.random.default_rng(1000 + index)
    mosaic = rng.normal(1000, 30, (h, w)).astype(np.float32)
    yy, xx = np.mgrid[0:h, 0:w]
    for k in range(12):
        cy = int(rng.integers(8, h - 8))
        cx = int(rng.integers(8, w - 8))
        amp = float(rng.uniform(2000, 8000))
        mosaic += amp * np.exp(-((yy - cy) ** 2 + (xx - cx) ** 2) / (2.2 ** 2)).astype(np.float32)
    return mosaic


def _rel(got: np.ndarray, ref: np.ndarray) -> dict:
    both = np.isfinite(got) & np.isfinite(ref)
    if not both.any():
        return {"max_rel": None, "mean_rel": None, "nan_agree": float((np.isnan(got) == np.isnan(ref)).mean())}
    diff = np.abs(got[both].astype(np.float64) - ref[both].astype(np.float64))
    scale = float(np.ptp(ref[both].astype(np.float64))) or 1.0
    return {"max_rel": diff.max() / scale, "mean_rel": diff.mean() / scale,
            "nan_agree": float(np.array_equal(np.isnan(got), np.isnan(ref)))}


def _time(fn):
    t0 = time.perf_counter()
    value = fn()
    return value, time.perf_counter() - t0


def _run(mode: str, mosaics: list[np.ndarray], shape: tuple[int, int]) -> dict:
    os.environ["STACK_BACKEND"] = mode
    os.environ["STACK_GPU_STRICT"] = "1"
    gpu.reset()
    out: dict = {"backend": gpu.startup_check(), "reason": gpu.reason()}
    if mode == "metal":
        mods = gpu.get_metal()
        out["device"] = None if mods is None else device_name(mods[0])
        out["memory_before"] = None if mods is None else memory_bytes(mods[0])
    rgb, dt = _time(lambda: [debayer(m, "RGGB") for m in mosaics])
    out["debayer_s"] = dt
    transform = Transform(np.array([[0.999, -0.02, 6.0], [0.02, 0.999, -4.0]], np.float64), 0, 0.0)
    warped, dt = _time(lambda: [warp(frame, transform, shape) for frame in rgb[1:]])
    out["warp_s"] = dt
    weights = [1.0] * len(rgb)
    aligned = [rgb[0], *warped]
    stacked, dt = _time(lambda: integrate(aligned, weights, IntegrationParams(rejection="sigma", chunk_mb=64)))
    out["integrate_s"] = dt
    out["fallbacks"] = gpu.stats()["fallbacks"]
    out["gpu_calls"] = gpu.stats()["gpu_calls"]
    if mode == "metal":
        mods = gpu.get_metal()
        out["memory_after"] = None if mods is None else memory_bytes(mods[0])
    return out, rgb, warped, stacked


def main() -> int:
    parser = argparse.ArgumentParser(description="CPU vs Metal stacker benchmark")
    parser.add_argument("--quick", action="store_true", help="96x80, 2 frames, for a smoke run")
    parser.add_argument("--out", type=Path, default=None, help="also write the JSON here")
    args = parser.parse_args()
    if args.quick:
        shape = (80, 96)
        n = 2
    else:
        shape = FULL
        n = N_FRAMES
    h, w = shape
    mosaics = [_frame(h, w, i) for i in range(n)]
    report: dict = {
        "shape": [h, w],
        "frames": n,
        "spike_float32_max_rel": PARITY_FLOAT32_MAX_REL,
        "spike_float32_mean_rel": PARITY_FLOAT32_MEAN_REL,
        "rejected_catmull_rom_max_rel": CATMULL_ROM_MAX_REL,
        "rejected_catmull_rom_mean_rel": CATMULL_ROM_MEAN_REL,
        "recommended_max_concurrent_stacks_16gb": recommended_max_concurrent_stacks(16 * 1024 ** 3),
    }
    try:
        cpu, cpu_rgb, cpu_warp, cpu_stack = _run("cpu", mosaics, shape)
    except Exception as exc:
        print(json.dumps({"error": f"cpu failed: {exc.__class__.__name__}: {exc}"}))
        return 1
    report["cpu"] = cpu
    try:
        metal, metal_rgb, metal_warp, metal_stack = _run("metal", mosaics, shape)
        report["metal"] = metal
        report["metal_skipped"] = metal["backend"] != "metal"
        if metal["backend"] == "metal":
            report["parity"] = {
                "debayer": _rel(metal_rgb[0], cpu_rgb[0]),
                "warp": _rel(metal_warp[0], cpu_warp[0]),
                "integrate": _rel(metal_stack.image, cpu_stack.image),
            }
    except Exception as exc:
        report["metal_skipped"] = True
        report["metal_error"] = f"{exc.__class__.__name__}: {exc}"
    text = json.dumps(report, indent=2, default=float)
    print(text)
    if args.out is not None:
        args.out.write_text(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
