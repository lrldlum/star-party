"""Offline RGB, SHO, HOO and LRGB rendering from aligned split masters."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .outputs import _unique_tmp, publish_tmp, write_npy_atomic, write_png16
from .split_masters import SplitMasters

_PALETTES = {
    "RGB": ("R", "G", "B"),
    "SHO": ("SII", "Ha", "OIII"),
    "HOO": ("Ha", "OIII", "OIII"),
    "LRGB": ("R", "G", "B"),
}
_LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def _balance(plane: np.ndarray, covered: np.ndarray) -> np.ndarray:
    """Set the median sky to black and balance signal at the 99.5th percentile."""
    values = plane[covered]
    signal = np.zeros_like(plane)
    if values.size:
        sky, white = np.percentile(values, [50, 99.5])
        if white <= sky:
            white = values.max()  # retain sparse stars on a flat background
        if white > sky:
            signal[covered] = np.clip((values - sky) / (white - sky), 0, 1)
    return signal


def _asinh(signal: np.ndarray) -> np.ndarray:
    return np.arcsinh(10 * signal) / np.float32(np.arcsinh(10))


def _replace_luminance(rgb: np.ndarray, luminance: np.ndarray) -> np.ndarray:
    """Preserve the target luma by scaling chroma to fit the RGB gamut."""
    chroma = rgb - (rgb @ _LUMA)[..., None]
    low = chroma.min(axis=-1)
    high = chroma.max(axis=-1)
    scale = np.ones_like(luminance)
    np.divide(luminance, -low, out=scale, where=-low > luminance)
    hi_scale = np.ones_like(luminance)
    np.divide(1 - luminance, high, out=hi_scale, where=high > 1 - luminance)
    return np.clip(luminance[..., None] + chroma * np.minimum(scale, hi_scale)[..., None], 0, 1)


def render_composite(
    masters: SplitMasters,
    palette: str,
    *,
    gains: tuple[float, float, float] = (1.0, 1.0, 1.0),
) -> np.ndarray | None:
    """Return a stretched H x W x 3 float32 image in [0, 1].

    Gains are ordered by output R/G/B and range from 0 to 4. Missing color
    planes are black. LRGB falls back to RGB where L is uncovered and
    to grayscale where only L is covered. With no usable input for the
    selected palette, return None.
    """
    palette = palette.upper()
    if palette not in _PALETTES:
        raise ValueError(f"unknown composite palette {palette!r}")
    gains = np.asarray(gains, dtype=np.float32)
    if gains.shape != (3,) or not np.all(np.isfinite(gains) & (gains >= 0) & (gains <= 4)):
        raise ValueError("gains must be three finite numbers between 0 and 4")

    channels = _PALETTES[palette]
    balanced = {}
    has_color = False
    for channel in dict.fromkeys(channels):
        plane = masters.master(channel, uncovered=np.nan)
        covered = np.isfinite(plane)
        has_color |= bool(covered.any())
        balanced[channel] = _balance(plane, covered)

    rgb = np.stack([balanced[channel] for channel in channels], axis=-1)
    rgb *= gains
    # Apply one stretch factor per pixel so the RGB ratios survive the stretch.
    peak = rgb.max(axis=-1)
    factor = np.divide(
        _asinh(np.minimum(peak, 1)), peak, out=np.zeros_like(peak), where=peak > 0
    )
    rgb *= factor[..., None]

    if palette == "LRGB":
        plane = masters.master("L", uncovered=np.nan)
        covered = np.isfinite(plane)
        if covered.any():
            luminance = np.where(covered, _asinh(_balance(plane, covered)), rgb @ _LUMA)
            return _replace_luminance(rgb, luminance)
    return rgb if has_color else None


def write_composite(
    folder: str | Path,
    masters: SplitMasters,
    palette: str,
    *,
    gains: tuple[float, float, float] = (1.0, 1.0, 1.0),
) -> tuple[Path, Path] | None:
    """Write <palette>.png (16-bit RGB) and <palette>.npy (stretched float32)."""
    image = render_composite(masters, palette, gains=gains)
    if image is None:
        return None

    stem = Path(folder) / palette.lower()
    png = stem.with_suffix(".png")
    array = write_npy_atomic(stem.with_suffix(".npy"), image)
    tmp = _unique_tmp(png)
    try:
        write_png16(tmp, image)
        publish_tmp(tmp, png)
    finally:
        tmp.unlink(missing_ok=True)
    return png, array
