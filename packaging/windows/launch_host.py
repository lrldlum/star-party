"""Start the host from the unzipped Windows folder.

CuPy is optional. A failed import, or a cpu-only.flag from setup.bat -CpuOnly,
selects the CPU stacker. host.core.run overwrites STACK_BACKEND from config, so
the override is applied to the loaded config.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def cupy_imports() -> bool:
    done = subprocess.run(
        [sys.executable, "-c", "import cupy"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return done.returncode == 0


def force_cpu() -> bool:
    if (ROOT / "cpu-only.flag").is_file():
        return True
    if os.environ.get("STARPARTY_CPU_ONLY") == "1":
        return True
    return not cupy_imports()


def main() -> int:
    os.environ.setdefault("STARPARTY_APP", str(ROOT))
    os.environ.setdefault("PYTHONNOUSERSITE", "1")
    if force_cpu():
        print("CuPy did not import. Using the CPU stacker.", flush=True)
        os.environ["STACK_BACKEND"] = "cpu"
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
    return int(run.main())


if __name__ == "__main__":
    sys.exit(main())
