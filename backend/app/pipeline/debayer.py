"""Bilinear debayer for the Bayer patterns ZWO writes in BAYERPAT."""

from __future__ import annotations

import numpy as np

# (row, col) of the red sample, then of the blue sample.
_PATTERNS = {
    "RGGB": ((0, 0), (1, 1)),
    "BGGR": ((1, 1), (0, 0)),
    "GRBG": ((0, 1), (1, 0)),
    "GBRG": ((1, 0), (0, 1)),
}


def _fill(channel: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Fill missing Bayer samples by averaging the known neighbors."""
    out = channel.copy()
    known = mask & np.isfinite(channel)
    # Two passes cover orthogonal then diagonal gaps.
    for radius in (1, 1):
        acc = np.zeros_like(out)
        weight = np.zeros_like(out)
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                if dx == 0 and dy == 0:
                    continue
                shifted = np.roll(np.roll(out, dy, axis=0), dx, axis=1)
                shifted_known = np.roll(np.roll(known, dy, axis=0), dx, axis=1)
                # Drop values that wrapped around the frame.
                if dy > 0:
                    shifted_known[:dy, :] = False
                elif dy < 0:
                    shifted_known[dy:, :] = False
                if dx > 0:
                    shifted_known[:, :dx] = False
                elif dx < 0:
                    shifted_known[:, dx:] = False
                acc += np.where(shifted_known, shifted, 0)
                weight += shifted_known
        fill = weight > 0
        missing = ~known & fill
        out[missing] = acc[missing] / weight[missing]
        known = known | missing
    return out


def debayer(raw: np.ndarray, pattern: str) -> np.ndarray:
    """Return float32 RGB with the same even dimensions as ``raw``."""
    key = (pattern or "RGGB").strip().upper()
    if key not in _PATTERNS:
        raise ValueError(f"unsupported BAYERPAT {pattern!r}")
    image = np.asarray(raw, dtype=np.float32)
    if image.ndim != 2:
        raise ValueError("debayer expects a 2-D mosaic")
    height, width = image.shape
    height -= height % 2
    width -= width % 2
    image = image[:height, :width]
    (ry, rx), (by, bx) = _PATTERNS[key]
    red = np.zeros_like(image)
    green = np.zeros_like(image)
    blue = np.zeros_like(image)
    red_mask = np.zeros(image.shape, dtype=bool)
    green_mask = np.zeros(image.shape, dtype=bool)
    blue_mask = np.zeros(image.shape, dtype=bool)
    red[ry::2, rx::2] = image[ry::2, rx::2]
    red_mask[ry::2, rx::2] = True
    blue[by::2, bx::2] = image[by::2, bx::2]
    blue_mask[by::2, bx::2] = True
    green_mask = ~(red_mask | blue_mask)
    green[green_mask] = image[green_mask]
    rgb = np.stack(
        [_fill(red, red_mask), _fill(green, green_mask), _fill(blue, blue_mask)],
        axis=-1,
    )
    return rgb.astype(np.float32)
