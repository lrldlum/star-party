"""Live View post-processing.

The running stack (``cache/live_running.npz``, ``outputs/master_linear.npy``) is
never written. Each step is a pure function on a copy. The runner reads the
party's toggles and writes a separate processed preview.

No new packages. NumPy, SciPy and the existing engine (including optional CuPy
through ``gpu.py``) are the only dependencies. Nothing here is copied from
BlurXTerminator, StarXTerminator, StarNet, PixInsight or GraXpert.
"""

from .runner import run_chain
from .settings import apply_patch, defaults, normalize

__all__ = ["apply_patch", "defaults", "normalize", "run_chain"]
