"""Load the stacker without running ``backend/app/engine/__init__.py``.

That package init imports ``session.py``, which imports ``fcntl``. Windows has no
``fcntl``; core replaces the lock. Setup and the TUF GPU check only need ``gpu.py``
and the same stacker modules the CUDA bench kit vendors.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path


def find_backend_root(start: Path | None = None) -> Path:
    """Directory that contains ``app/engine/gpu.py`` (the repo's ``backend/``, or the zip's ``app/backend``)."""
    here = (start or Path(__file__).resolve().parent).resolve()
    candidates = [
        here / "app" / "backend",
        here.parents[1] / "backend" if len(here.parents) > 1 else None,
        here.parent / "backend",
    ]
    for candidate in candidates:
        if candidate is not None and (candidate / "app" / "engine" / "gpu.py").is_file():
            return candidate
    raise FileNotFoundError(f"app/engine/gpu.py not found from {here}")


def prepare_engine(backend_root: Path) -> None:
    """Put ``backend_root`` on ``sys.path`` and register ``app`` / ``app.engine`` without running ``__init__.py``."""
    backend_root = Path(backend_root).resolve()
    root_s = str(backend_root)
    if root_s not in sys.path:
        sys.path.insert(0, root_s)
    app_dir = str(backend_root / "app")
    engine_dir = str(backend_root / "app" / "engine")
    app_mod = sys.modules.get("app")
    if app_mod is None:
        app_mod = types.ModuleType("app")
        app_mod.__path__ = [app_dir]  # type: ignore[attr-defined]
        app_mod.__package__ = "app"
        sys.modules["app"] = app_mod
    elif not hasattr(app_mod, "__path__"):
        app_mod.__path__ = [app_dir]  # type: ignore[attr-defined]
    engine = sys.modules.get("app.engine")
    if engine is None or not hasattr(engine, "__path__"):
        engine = types.ModuleType("app.engine")
        engine.__path__ = [engine_dir]  # type: ignore[attr-defined]
        engine.__package__ = "app.engine"
        sys.modules["app.engine"] = engine
