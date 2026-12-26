"""Start the bundled host with no browser and no Terminal window.

STACK_BACKEND=auto uses MLX Metal when that device answers, then PyTorch MPS,
then the CPU. CUDA is never required. SIGTERM stops the host cleanly.
"""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _prepare_path() -> None:
    app = ROOT / "app"
    for entry in (app, app / "backend", ROOT):
        text = str(entry)
        if text not in sys.path:
            sys.path.insert(0, text)


def choose_backend() -> str:
    requested = (os.environ.get("STACK_BACKEND") or "auto").strip().lower() or "auto"
    if requested == "cpu":
        return "cpu"
    try:
        from app.engine.gpu_metal import probe as metal_probe

        mx, _reason = metal_probe()
        if mx is not None and requested in {"auto", "metal"}:
            return requested
    except Exception:
        pass
    try:
        from app.engine.gpu_mps import probe as mps_probe

        runtime, _reason = mps_probe()
        if runtime is not None and requested in {"auto", "mps"}:
            return "mps" if requested == "mps" else "auto"
    except Exception:
        pass
    if requested in {"mps", "metal", "cuda"}:
        return "cpu"
    return "auto"


def main() -> int:
    _prepare_path()
    os.environ.setdefault("STARPARTY_APP", str(ROOT))
    os.environ.setdefault("PYTHONNOUSERSITE", "1")
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    os.environ.setdefault("STARPARTY_PLATFORM", "macos")
    os.environ.setdefault("HOST_MODE", "1")
    backend = choose_backend()
    os.environ["STACK_BACKEND"] = backend
    if backend == "cpu":
        import host.core.config as config
        import host.core.run as run

        original = config.load_config

        def load_config(path):
            cfg = original(path)
            cfg["stack_backend"] = "cpu"
            return cfg

        config.load_config = load_config
        run.load_config = load_config
    else:
        import host.core.run as run

    def _stop(signum: int, _frame: object) -> None:
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    argv = [item for item in sys.argv[1:] if item]
    if "--no-browser" not in argv:
        argv.append("--no-browser")
    return int(run.main(argv))


if __name__ == "__main__":
    sys.exit(main())
