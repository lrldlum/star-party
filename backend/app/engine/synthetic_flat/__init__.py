"""Physically constrained synthetic CFA flats (GitHub issue #86).

Detector model, in raw ADU::

    L_i(p) = A_i(p) + F(p) * [S_i(T_i(p)) + B_i(p)] + noise

``A`` is electronic bias plus dark current. ``F`` is positive dimensionless
throughput (vignetting, dust, pixel response). ``T`` maps detector pixels onto
the sky. ``S`` is the sky-fixed scene. ``B`` is a low-order illumination term.

A throughput estimated here is already dimensionless. Do not subtract a dark
flat from it. Real flats still go through ``CalibrationSet``: subtract a dark
flat matched in exposure, gain, offset and temperature, then normalize each
CFA cell. Live stacking does not import this package. ``enabled()`` stays
false unless ``SYNTHETIC_FLAT_ENABLED`` is set.
"""

from __future__ import annotations

import os

ALGORITHM_VERSION = "issue86-1"
SCHEMA_VERSION = 1

__all__ = ["ALGORITHM_VERSION", "SCHEMA_VERSION", "enabled", "apply_if_enabled"]


def enabled() -> bool:
    """True only when a caller explicitly opts in. Default is off."""
    return os.environ.get("SYNTHETIC_FLAT_ENABLED", "0").strip().lower() in {"1", "true", "yes", "on"}


def apply_if_enabled(light, additive, flat):
    """Apply a dimensionless flat only when the flag is on.

    Returns ``(image, info)``. When the flag is off the light is returned
    unchanged and nothing is divided.
    """
    import numpy as np

    image = np.asarray(light, dtype=np.float32)
    if not enabled():
        return image, {"applied": False, "reason": "SYNTHETIC_FLAT_ENABLED is off"}
    from .validate import apply_throughput

    return apply_throughput(image, additive, flat), {"applied": True, "reason": "synthetic throughput"}
