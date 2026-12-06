"""GPU check for Justin's ASUS TUF Gaming A15. Run after setup.bat, from this folder:

    venv\\Scripts\\python.exe check_gpu.py

Prints the driver, CUDA version, CuPy device, compute capability, free VRAM,
gpu.startup_check(), then stacks 6 synthetic 6248x4176 frames on the CPU and on
the GPU and prints the times and the max absolute difference.

The stack helpers are imported from backend/tools/cuda_bench/benchmark.py (copied
into the zip). That file is not modified. CI passes --fake-cupy and a small size:
there is no GPU on the runner, and STACK_FAKE_CUPY exercises the CUDA code path.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Star Party Host GPU check for the ASUS TUF Gaming A15")
    parser.add_argument("--frames", type=int, default=6, help="synthetic frames (default 6)")
    parser.add_argument("--width", type=int, default=6248, help="frame width (default 6248, ASI2600MC)")
    parser.add_argument("--height", type=int, default=4176, help="frame height (default 4176, ASI2600MC)")
    parser.add_argument("--fake-cupy", action="store_true", help="use the numpy CuPy shim (CI, no GPU)")
    return parser


def _enable_fake_cupy(here: Path) -> None:
    candidates = []
    env = os.environ.get("STARPARTY_FAKE_CUPY_PATH")
    if env:
        candidates.append(Path(env))
    if len(here.parents) > 1:
        candidates.append(here.parents[1] / "backend" / "tests" / "fake_cupy")
    for candidate in candidates:
        if (candidate / "cupy" / "__init__.py").is_file():
            os.environ["STARPARTY_FAKE_CUPY_PATH"] = str(candidate)
            if str(candidate) not in sys.path:
                sys.path.insert(0, str(candidate))
            return
    raise SystemExit("fake CuPy shim not found (backend/tests/fake_cupy or STARPARTY_FAKE_CUPY_PATH)")


def _load_benchmark(here: Path):
    candidates = []
    if len(here.parents) > 1:
        candidates.append(here.parents[1] / "backend" / "tools" / "cuda_bench" / "benchmark.py")
    candidates.append(here / "app" / "backend" / "tools" / "cuda_bench" / "benchmark.py")
    for path in candidates:
        if path.is_file():
            spec = importlib.util.spec_from_file_location("starparty_cuda_benchmark", path)
            if spec is None or spec.loader is None:
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise SystemExit("benchmark.py not found (repo cuda bench, or app/backend/tools/cuda_bench in the zip)")


def _print_nvidia() -> None:
    exe = shutil.which("nvidia-smi")
    if not exe:
        print("NVIDIA driver: not found (nvidia-smi is not on PATH)")
        print("CUDA version (driver): n/a")
        return
    query = subprocess.run(
        [exe, "--query-gpu=name,driver_version,memory.total,memory.free", "--format=csv,noheader"],
        capture_output=True, text=True, timeout=15, check=False,
    )
    print("NVIDIA driver:", (query.stdout or query.stderr or "").strip() or "(no query output)")
    header = subprocess.run([exe], capture_output=True, text=True, timeout=15, check=False)
    text = header.stdout or ""
    version = "unknown"
    for line in text.splitlines():
        if "CUDA Version" in line:
            version = line.strip()
            break
    print("CUDA version (driver):", version)


def _print_cupy(gpu) -> str:
    os.environ["STACK_BACKEND"] = "auto"
    gpu.reset()
    active = gpu.startup_check()
    print("startup_check:", active)
    if active != "cuda":
        print("CuPy device: n/a")
        print("compute capability: n/a")
        print("VRAM free / total: n/a")
        print("reason:", gpu.reason())
        return active
    cp = gpu.get_cupy()[0]
    print("cupy:", getattr(cp, "__version__", "?"))
    print("device:", gpu.device_name(cp))
    dev = cp.cuda.Device()
    cc = getattr(dev, "compute_capability", None)
    if cc is None:
        cc = "n/a"
    print("compute capability:", cc)
    try:
        free, total = cp.cuda.runtime.memGetInfo()
        print(f"VRAM free / total: {int(free)} / {int(total)} bytes")
    except Exception as exc:
        print(f"VRAM free / total: n/a ({exc.__class__.__name__})")
    return active


def _max_abs(cpu_path: Path, gpu_path: Path) -> float:
    import numpy as np
    cpu = np.load(cpu_path)
    gpu = np.load(gpu_path)
    mask = np.isfinite(cpu) & np.isfinite(gpu)
    if not mask.any():
        return float("nan")
    return float(np.max(np.abs(cpu[mask] - gpu[mask])))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    here = Path(__file__).resolve().parent
    if str(here) not in sys.path:
        sys.path.insert(0, str(here))
    _print_nvidia()
    if args.fake_cupy:
        _enable_fake_cupy(here)
        os.environ["STACK_FAKE_CUPY"] = "1"
    from engine_loader import find_backend_root, prepare_engine
    prepare_engine(find_backend_root(here))
    import app.engine.gpu as gpu
    active = _print_cupy(gpu)
    bench = _load_benchmark(here)
    work = Path(tempfile.mkdtemp(prefix="starparty-gpu-check-"))
    try:
        frames_dir = work / "frames"
        frames_dir.mkdir()
        print(f"Making {args.frames} synthetic frames ({args.width}x{args.height}) ...")
        frames = bench.make_frames(frames_dir, args.frames, args.width, args.height, log=print)
        cpu_final = work / "cpu.npy"
        gpu_final = work / "gpu.npy"

        def one(backend: str, final: Path) -> dict:
            return bench.run_stack({
                "backend": backend,
                "frames": [str(p) for p in frames],
                "work": str(work / backend),
                "label": backend,
                "save_final": str(final),
            })

        cpu = one("cpu", cpu_final)
        print(f"CPU stack: {cpu.get('total_s')} s  ok={cpu.get('ok')}  error={cpu.get('error')}")
        if active == "cuda":
            gpu_res = one("cuda", gpu_final)
            print(f"GPU stack: {gpu_res.get('total_s')} s  ok={gpu_res.get('ok')}  error={gpu_res.get('error')}")
        else:
            gpu_res = {"ok": False, "error": "CUDA not available"}
            print("GPU stack: skipped (CUDA not available)")
        if cpu.get("ok") and gpu_res.get("ok"):
            diff = _max_abs(cpu_final, gpu_final)
            print(f"MAX_ABS_DIFF {diff}")
        else:
            print("MAX_ABS_DIFF n/a")
            return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
