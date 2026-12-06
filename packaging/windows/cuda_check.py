"""CUDA probe used by setup.ps1. Prints ``CUDA OK: ...`` or a CPU-only line. Exit 0 either way.

The host still runs on the CPU when CUDA is missing, so a missing driver is not a setup failure.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def main() -> int:
    here = Path(__file__).resolve().parent
    if str(here) not in sys.path:
        sys.path.insert(0, str(here))
    from engine_loader import find_backend_root, prepare_engine

    os.environ.setdefault("STACK_BACKEND", "auto")
    try:
        prepare_engine(find_backend_root(here))
        import app.engine.gpu as gpu
    except Exception as exc:
        print(f"CPU only: could not load the stacker ({exc.__class__.__name__}: {exc})")
        return 0
    gpu.reset()
    try:
        active = gpu.startup_check()
    except Exception as exc:
        print(f"CPU only: CUDA check failed ({exc.__class__.__name__}: {exc})")
        return 0
    if active == "cuda":
        mods = gpu.get_cupy()
        print(f"CUDA OK: {gpu.device_name(mods[0])}")
        return 0
    print(f"CPU only: {gpu.reason()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
