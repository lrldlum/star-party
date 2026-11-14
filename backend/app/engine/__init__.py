"""StackTogether core stacking engine.

Self-contained (no database, no plate solver) pipeline that turns FITS lights
from one or many rigs into a shared, weighted, sigma-clipped master:

    read header -> calibrate (bias/dark/flat) -> debayer -> detect stars
    -> quality + weight -> register (triangle asterism match) -> normalize
    -> reject + integrate -> linear FITS + stretched TIFF/PNG/JPEG

``StackSession`` wraps that in a live, multi-member party stack with
per-member contribution tracking and the leave policy (subs stay by default,
the member may opt to pull them out).
"""

from .session import StackSession, SessionError  # noqa: F401
from .stretch import StretchParams, apply_stretch  # noqa: F401
from .integrate import IntegrationParams  # noqa: F401
from .channels import CHANNELS, blend_ha, classify_sub, normalize_filter  # noqa: F401
