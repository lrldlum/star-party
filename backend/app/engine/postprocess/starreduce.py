"""Star reduction and a mild background noise reduction.

Stars are a soft mask. A morphological minimum filter (erosion) is blended
through that mask, so star cores shrink and the background is left alone.
Noise reduction is a small gaussian on the pixels the mask says are not stars.

Both functions return a new array. This is not StarXTerminator, StarNet or any
other trained model. No new package is imported.
"""

from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter, minimum_filter


def reduce_stars(image: np.ndarray, step: dict | None = None, context: dict | None = None):
    del context
    step = step or {}
    strength = float(step.get("strength", 0.5))
    rgb = _as_rgb(image)
    mono = np.asarray(image).ndim == 2
    if strength <= 0:
        return (rgb[..., 0] if mono else rgb), {"skipped": True}
    lum = _lum(rgb)
    mask = star_mask(lum)
    missing = ~np.isfinite(rgb).all(axis=2)
    eroded = np.empty_like(rgb)
    for c in range(3):
        # +inf so a missing pixel cannot win the minimum and paint its neighbours.
        plane = np.where(np.isfinite(rgb[..., c]), rgb[..., c], np.inf)
        eroded[..., c] = minimum_filter(plane, size=3)
    blend = (mask * np.float32(strength))[..., None]
    base = np.where(np.isfinite(rgb), rgb, np.float32(0))
    eroded = np.where(np.isfinite(eroded), eroded, np.float32(0))
    out = base * (1.0 - blend) + eroded * blend
    out[missing] = np.nan
    detail = {"strength": strength, "star_fraction": float(np.mean(mask > 0.2))}
    if mono:
        return out[..., 0].astype(np.float32), detail
    return out.astype(np.float32), detail


def reduce_noise(image: np.ndarray, step: dict | None = None, context: dict | None = None):
    del context
    step = step or {}
    strength = float(step.get("strength", 0.3))
    rgb = _as_rgb(image)
    mono = np.asarray(image).ndim == 2
    if strength <= 0:
        return (rgb[..., 0] if mono else rgb), {"skipped": True}
    lum = _lum(rgb)
    stars = star_mask(lum)
    missing = ~np.isfinite(rgb).all(axis=2)
    blurred = np.empty_like(rgb)
    for c in range(3):
        plane = np.array(rgb[..., c], dtype=np.float32, copy=True)
        bad = ~np.isfinite(plane)
        if bad.any():
            fill = float(np.median(plane[~bad])) if np.any(~bad) else 0.0
            plane[bad] = fill
        blurred[..., c] = gaussian_filter(plane, 0.8)
    # Stars keep their pixels. The background only moves part of the way.
    amount = (np.float32(strength) * 0.7 * (1.0 - stars))[..., None]
    base = np.where(np.isfinite(rgb), rgb, np.float32(0))
    out = base * (1.0 - amount) + blurred * amount
    out[missing] = np.nan
    detail = {"strength": strength}
    if mono:
        return out[..., 0].astype(np.float32), detail
    return out.astype(np.float32), detail


def star_mask(lum: np.ndarray) -> np.ndarray:
    """Soft mask in 0..1. Stars are high, sky and a smooth galaxy are zero.

    Built on a high-pass with an absolute floor. After the sky scale, display
    noise is tiny, and ``median + 4 sigma`` then marks most of the frame,
    including the galaxy.
    """
    finite = np.isfinite(lum)
    if not finite.any():
        return np.zeros(lum.shape, np.float32)
    work = np.array(lum, dtype=np.float32, copy=True)
    work[~finite] = float(np.median(lum[finite]))
    hp = work - gaussian_filter(work, 2.0)
    # Divide by the local noise so a steep stretch, which makes the bottom
    # noisier than the top, does not mark the sky. A smooth galaxy stays
    # under this bar; a star does not.
    from scipy.ndimage import uniform_filter
    local = uniform_filter(np.abs(hp), size=48)
    local = np.maximum(local, 1e-4)
    hard = finite & (hp > 8.0 * local)
    from scipy.ndimage import maximum_filter
    grown = maximum_filter(hard, size=3)
    soft = gaussian_filter(grown.astype(np.float32), 0.7)
    return np.clip(soft, 0, 1).astype(np.float32)


def _lum(rgb: np.ndarray) -> np.ndarray:
    return (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]).astype(np.float32)


def _as_rgb(src: np.ndarray) -> np.ndarray:
    arr = np.asarray(src)
    if arr.ndim == 2:
        return np.repeat(np.asarray(arr, dtype=np.float32)[..., None], 3, axis=2)
    return np.array(arr[..., :3], dtype=np.float32, copy=True)
