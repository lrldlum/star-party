"""Fast bilinear CFA demosaic for RGGB/BGGR/GRBG/GBRG sensors."""

from __future__ import annotations

import numpy as np
from scipy.ndimage import convolve

from .fitsio import BAYER_PATTERNS

_K_RB = np.array([[1, 2, 1], [2, 4, 2], [1, 2, 1]], dtype=np.float32)
_K_G = np.array([[0, 1, 0], [1, 4, 1], [0, 1, 0]], dtype=np.float32)


def cfa_masks(shape: tuple[int, int], pattern: str) -> dict[str, np.ndarray]:
    pattern = pattern.upper()
    if pattern not in BAYER_PATTERNS:
        raise ValueError(f"unsupported Bayer pattern {pattern!r}")
    masks = {c: np.zeros(shape, dtype=bool) for c in "RGB"}
    for index, color in enumerate(pattern):
        r, c = divmod(index, 2)
        masks[color][r::2, c::2] = True
    return masks


def debayer(raw: np.ndarray, pattern: str) -> np.ndarray:
    """Demosaic a 2-D CFA frame into float32 (H, W, 3) RGB.

    Normalized convolution: each channel is the convolution of its known samples
    divided by the convolution of its sample mask, so edges are handled exactly
    and NaN (bad) pixels are filled from neighbours.
    """
    image = np.asarray(raw, dtype=np.float32)
    if image.ndim != 2:
        raise ValueError("debayer expects a 2-D CFA mosaic")
    masks = cfa_masks(image.shape, pattern)
    finite = np.isfinite(image)
    clean = np.where(finite, image, 0.0).astype(np.float32)
    planes = []
    for color in "RGB":
        mask = (masks[color] & finite).astype(np.float32)
        kernel = _K_G if color == "G" else _K_RB
        num = convolve(clean * mask, kernel, mode="mirror")
        den = convolve(mask, kernel, mode="mirror")
        plane = np.where(den > 0, num / np.maximum(den, 1e-12), np.nan)
        # Keep measured samples exactly.
        plane = np.where(mask > 0, clean, plane)
        planes.append(plane.astype(np.float32))
    return np.stack(planes, axis=-1)


def mosaic(rgb: np.ndarray, pattern: str) -> np.ndarray:
    """Inverse of debayer: sample an RGB image through a CFA (used by synthetic tests)."""
    height, width = rgb.shape[:2]
    masks = cfa_masks((height, width), pattern)
    out = np.zeros((height, width), dtype=np.float32)
    for index, color in enumerate("RGB"):
        out[masks[color]] = rgb[..., index][masks[color]]
    return out
