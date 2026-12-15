"""Auto stretch for the processed preview.

Two looks, blended by ``strength``:

* the current Live STF (``live_autostretch`` with its own gradient flatten off,
  because background extraction is a separate step)
* an arcsinh stretch that scales luminance and keeps each pixel's colour ratios

A mild saturation boost runs after the curve. The input array is not written.
"""

from __future__ import annotations

import numpy as np

from ..stretch import live_autostretch, normalize01


def autostretch(image: np.ndarray, step: dict | None = None, context: dict | None = None):
    del context
    step = step or {}
    strength = float(step.get("strength", 1.0))
    arcsinh = bool(step.get("arcsinh", False))
    saturation = float(step.get("saturation", 1.0))
    src = np.asarray(image)
    mono = src.ndim == 2
    rgb = _as_rgb(src)
    base, _lo, _span = normalize01(rgb)
    if arcsinh:
        curved, beta = _arcsinh_color(rgb)
        mode = "arcsinh"
    else:
        curved, report = live_autostretch(rgb, flatten=False)
        curved = np.asarray(curved, dtype=np.float32)
        beta = None
        mode = "stf"
        report.pop("_models", None)
    if saturation != 1.0:
        curved = _saturate(curved, saturation)
    mixed = (1.0 - strength) * base + strength * np.clip(curved, 0, 1)
    mixed = np.clip(mixed, 0, 1).astype(np.float32)
    detail = {"mode": mode, "strength": strength, "saturation": saturation, "arcsinh_beta": beta}
    if mono:
        return mixed[..., 0], detail
    return mixed, detail


def _as_rgb(src: np.ndarray) -> np.ndarray:
    if src.ndim == 2:
        return np.repeat(np.asarray(src, dtype=np.float32)[..., None], 3, axis=2)
    return np.array(src[..., :3], dtype=np.float32, copy=True)


def _arcsinh_color(rgb: np.ndarray, target: float = 0.18) -> tuple[np.ndarray, float]:
    """Colour-preserving arcsinh: stretch luminance, keep each pixel's channel ratios.

    A pure scale (no black-point subtract) is what keeps R:G:B. If a channel would
    clip, the whole pixel is scaled down so the ratios still hold.
    """
    lum = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]).astype(np.float32)
    finite = np.isfinite(lum)
    hi = float(np.percentile(lum[finite], 99.9)) if finite.any() else 1.0
    hi = max(hi, 1e-6)
    lum_n = np.clip(lum / hi, 0, None)
    rgb_n = np.clip(np.asarray(rgb, dtype=np.float32) / np.float32(hi), 0, None)
    bg = float(np.median(lum_n[finite])) if finite.any() else 0.1
    bg = float(np.clip(bg, 1e-4, 0.9))
    beta = _beta_for_background(bg, target)
    stretched = np.arcsinh(beta * lum_n) / np.arcsinh(beta)
    scale = stretched / np.maximum(lum_n, 1e-6)
    out = rgb_n * scale[..., None]
    peak = np.max(out, axis=2, keepdims=True)
    out = np.where(peak > 1, out / np.maximum(peak, 1e-6), out)
    return np.clip(out, 0, 1).astype(np.float32), float(beta)


def _beta_for_background(bg: float, target: float) -> float:
    """Pick beta so arcsinh(beta * bg) / arcsinh(beta) ~= target."""
    lo, hi = 1e-3, 1e6
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        landed = float(np.arcsinh(mid * bg) / np.arcsinh(mid))
        if landed < target:
            lo = mid
        else:
            hi = mid
    return float(0.5 * (lo + hi))


def _saturate(rgb: np.ndarray, amount: float) -> np.ndarray:
    lum = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2])[..., None]
    return np.clip(lum + (rgb - lum) * np.float32(amount), 0, 1).astype(np.float32)
