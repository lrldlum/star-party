"""Decide whether a light belongs on the party's target.

The party stores the target coordinates and a match radius. The radius is half the
host rig's field-of-view diagonal, plus a margin, so a dithered frame of the same
object is kept and a frame of a different object is not stacked.

``TARGET_MATCH_SCALE`` (default 0.5) and ``TARGET_MATCH_MARGIN_DEG`` (default 0.25)
change that formula. With no rig field of view, the party uses ``TARGET_MATCH_RADIUS_DEG``
(default 1.5°) and the party payload says the default was used.
"""

from __future__ import annotations

import math
import os
import re

DEFAULT_SCALE = 0.5
DEFAULT_MARGIN_DEG = 0.25
DEFAULT_RADIUS_DEG = 1.5

DIFFERENT_TARGET = "this frame is of a different target"
# Stored on an accepted sub. It is a warning, not a flag, and the light is still stacked.
COORDINATES_MISSING = "coordinates_missing"
MISSING_COORDINATES = (
    "no plate-solve or FITS coordinates — this frame was not checked against the party target"
)
MOSAIC_OUTSIDE = "mosaic panel — this frame is outside the party field and was not stacked"


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if not math.isfinite(value) or value < 0:
        return default
    return value


def match_scale() -> float:
    return _env_float("TARGET_MATCH_SCALE", DEFAULT_SCALE)


def match_margin_deg() -> float:
    return _env_float("TARGET_MATCH_MARGIN_DEG", DEFAULT_MARGIN_DEG)


def default_radius_deg() -> float:
    return _env_float("TARGET_MATCH_RADIUS_DEG", DEFAULT_RADIUS_DEG)


def angular_separation_deg(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    """Great-circle separation in degrees. RA is in degrees, not hours."""
    r1, d1, r2, d2 = (math.radians(float(v)) for v in (ra1, dec1, ra2, dec2))
    cosine = math.sin(d1) * math.sin(d2) + math.cos(d1) * math.cos(d2) * math.cos(r1 - r2)
    cosine = min(1.0, max(-1.0, cosine))
    return math.degrees(math.acos(cosine))


def match_radius_deg(fov_width: float | None, fov_height: float | None,
                     scale: float | None = None, margin_deg: float | None = None) -> float | None:
    """0.5 × the field-of-view diagonal, plus a margin. None when the field is unknown."""
    if fov_width is None or fov_height is None:
        return None
    width, height = float(fov_width), float(fov_height)
    if not (math.isfinite(width) and math.isfinite(height) and width > 0 and height > 0):
        return None
    scale = match_scale() if scale is None else float(scale)
    margin = match_margin_deg() if margin_deg is None else float(margin_deg)
    return scale * math.hypot(width, height) + margin


def radius_for_fov(fov_width: float | None, fov_height: float | None) -> tuple[float, bool]:
    """(radius degrees, used the default because the rig field is missing)."""
    radius = match_radius_deg(fov_width, fov_height)
    if radius is None:
        return default_radius_deg(), True
    return radius, False


def is_mosaic(*texts: str | None) -> bool:
    return any(bool(text) and re.search(r"mosaic", str(text), re.I) for text in texts)


def classify_frame(guard: dict | None, ra: float | None, dec: float | None,
                   object_name: str | None = None, filename: str | None = None) -> dict | None:
    """``accept``, ``reject``, or ``flag``. None when this stack has no target to check."""
    if not isinstance(guard, dict) or guard.get("ra") is None or guard.get("dec") is None:
        return None
    try:
        radius = float(guard["radius_deg"])
    except (TypeError, ValueError, KeyError):
        return None
    if not math.isfinite(radius) or radius <= 0:
        return None
    label = str(guard.get("name") or "the party target")
    if ra is None or dec is None or not (math.isfinite(float(ra)) and math.isfinite(float(dec))):
        # No RA/Dec, OBJCTRA/OBJCTDEC, CRVAL, or OBJECT. Stack it and say so.
        return {
            "action": "accept",
            "reason": COORDINATES_MISSING,
            "warning": COORDINATES_MISSING,
            "message": MISSING_COORDINATES,
            "flags": [],
            "separation_deg": None,
        }
    separation = angular_separation_deg(float(ra), float(dec), float(guard["ra"]), float(guard["dec"]))
    inside = separation <= radius + 1e-9
    if inside:
        return {"action": "accept", "reason": None, "flags": [], "separation_deg": separation}
    if is_mosaic(object_name, filename):
        return {
            "action": "flag",
            "reason": MOSAIC_OUTSIDE,
            "flags": ["mosaic_panel"],
            "separation_deg": separation,
        }
    where = f"{separation:.2f}° from {label}; the party accepts {radius:.2f}°"
    return {
        "action": "reject",
        "reason": f"{DIFFERENT_TARGET} ({where})",
        "flags": ["different_target"],
        "separation_deg": separation,
    }
