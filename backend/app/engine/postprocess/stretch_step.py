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
        # One curve for every channel. A per-channel STF re-scales each channel
        # to the same sky and cancels the colour-calibration gains.
        curved, _report = _linked_stf(rgb)
        beta = None
        mode = "stf"
    if saturation != 1.0:
        curved = _saturate(curved, saturation)
    mixed = (1.0 - strength) * base + strength * np.clip(curved, 0, 1)
    mixed = np.clip(mixed, 0, 1).astype(np.float32)
    detail = {
        "mode": mode, "linked": True, "strength": strength,
        "saturation": saturation, "arcsinh_beta": beta,
    }
    if mono:
        return mixed[..., 0], detail
    return mixed, detail


def _as_rgb(src: np.ndarray) -> np.ndarray:
    if src.ndim == 2:
        return np.repeat(np.asarray(src, dtype=np.float32)[..., None], 3, axis=2)
    return np.array(src[..., :3], dtype=np.float32, copy=True)


def _linked_stf(rgb: np.ndarray) -> tuple[np.ndarray, dict]:
    """STF measured on luminance and applied to R, G and B together.

    A per-channel local sky is removed down to one pedestal first. Otherwise a
    residual of a few percent sits next to a single black point and the
    stretch turns it into colour blotches, or clips a channel to zero.
    Star excess, and so the colour-calibration gains, is left in place.
    """
    prepared = _grey_saturated(_neutralize_sky(rgb))
    prepared = _flatten_luminance(prepared)
    finite = np.isfinite(prepared).all(axis=2)
    lum = (0.2126 * prepared[..., 0] + 0.7152 * prepared[..., 1] + 0.0722 * prepared[..., 2]).astype(np.float32)
    if finite.any():
        lum = np.where(finite, lum, float(np.median(lum[finite])))
    else:
        lum = np.zeros(lum.shape, np.float32)
    shown, report = live_autostretch(lum, flatten=False)
    # Per-pixel scale keeps colour-calibration gains and faint contrast.
    # A single sky scale crushed detail that sat near the background.
    stretched = np.asarray(shown[..., 0], dtype=np.float32)
    scale = stretched / np.maximum(lum, np.float32(1e-6))
    out = prepared * scale[..., None]
    peak = np.max(out, axis=2, keepdims=True)
    out = np.where(peak > 1, out / np.maximum(peak, np.float32(1e-6)), out)
    out = np.clip(out, 0, 1).astype(np.float32)
    out[~finite] = np.nan
    report.pop("_models", None)
    report["linked"] = True
    report["neutralized"] = True
    return out, report


def _local_sky(plane: np.ndarray, tiles: int = 12, geom: dict | None = None) -> np.ndarray:
    """Smooth sky from the faint pixels of a coarse grid, upsampled."""
    from scipy.ndimage import zoom

    h, w = plane.shape
    gy = max(4, min(tiles, h // 8))
    gx = max(4, min(tiles, w // 8))
    meds = np.empty((gy, gx), np.float32)
    th = h / gy
    tw = w / gx
    for iy in range(gy):
        for ix in range(gx):
            y0, y1 = int(iy * th), int((iy + 1) * th)
            x0, x1 = int(ix * tw), int((ix + 1) * tw)
            if geom is not None:
                yc = 0.5 * (y0 + y1 - 1)
                xc = 0.5 * (x0 + x1 - 1)
                inside = ((yc - geom["cy"]) / geom["ry"]) ** 2 + ((xc - geom["cx"]) / geom["rx"]) ** 2
                if inside <= 1.0:
                    meds[iy, ix] = np.nan
                    continue
            tile = plane[y0:y1, x0:x1]
            finite = tile[np.isfinite(tile)]
            if finite.size < 9:
                meds[iy, ix] = np.nan
                continue
            # The faint quartile, so a coloured star in the block does not lift that channel's sky.
            meds[iy, ix] = float(np.percentile(finite, 25))
    if not np.isfinite(meds).any():
        return np.zeros((h, w), np.float32)
    fill = float(np.nanmedian(meds))
    meds = np.where(np.isfinite(meds), meds, fill).astype(np.float32)
    sky = zoom(meds, (h / gy, w / gx), order=1)
    return sky[:h, :w].astype(np.float32)


def _neutralize_sky(rgb: np.ndarray) -> np.ndarray:
    """Replace each channel's local sky with one shared sky map.

    A constant pedestal leaves a few ADU of channel residual, and the linked
    stretch sits so close to the sky that those ADU become a visible cast.
    Putting the same sky map back under every channel removes that residual
    and keeps the star excess, which is where the colour-calibration gains live.
    """
    lum = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]).astype(np.float32)
    geom = _fast_ellipse(lum)
    skies = [_local_sky(rgb[..., c], geom=geom) for c in range(3)]
    shared = _local_sky(lum, geom=geom)
    out = np.empty_like(rgb, dtype=np.float32)
    for c in range(3):
        out[..., c] = rgb[..., c] - skies[c] + shared
    bad = ~np.isfinite(rgb)
    if bad.any():
        out[bad] = np.nan
    return out


def _flatten_luminance(rgb: np.ndarray) -> np.ndarray:
    """Subtract the smooth luminance sky and put one pedestal back."""
    lum = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]).astype(np.float32)
    sky = _local_sky(lum, geom=_fast_ellipse(lum))
    finite = np.isfinite(sky)
    pedestal = float(np.median(sky[finite])) if finite.any() else 0.0
    out = rgb - (sky - np.float32(pedestal))[..., None]
    bad = ~np.isfinite(rgb)
    if bad.any():
        out = np.array(out, dtype=np.float32, copy=True)
        out[bad] = np.nan
    return out.astype(np.float32)


def _grey_saturated(rgb: np.ndarray) -> np.ndarray:
    """Grey linear cores at ≥0.98 of the frame maximum, feathered over 2 px."""
    from scipy.ndimage import gaussian_filter
    finite = np.isfinite(rgb)
    if not finite.any():
        return rgb
    peak = float(np.nanmax(rgb))
    if peak <= 0:
        return rgb
    hot = (np.max(np.where(finite, rgb, 0.0), axis=2) >= 0.98 * peak).astype(np.float32)
    if float(hot.max()) == 0.0:
        return rgb
    weight = np.clip(gaussian_filter(hot, 2.0), 0.0, 1.0)[..., None]
    lum = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]).astype(np.float32)
    lum = np.where(np.isfinite(lum), lum, 0.0)[..., None]
    out = np.where(finite, rgb * (1.0 - weight) + lum * weight, np.nan)
    return out.astype(np.float32)


def _fast_ellipse(lum: np.ndarray) -> dict | None:
    """Object ellipse on a coarse copy, so a 26 MP frame does not pay a full mask."""
    from .gradient import _object_masks
    h, w = lum.shape
    factor = 8 if min(h, w) >= 1600 else (4 if min(h, w) >= 600 else 1)
    small = np.asarray(lum[::factor, ::factor], dtype=np.float32)
    _stars, _obj, geom = _object_masks(small)
    if not geom:
        return None
    return {
        "cy": (geom["cy"] + 0.5) * factor - 0.5,
        "cx": (geom["cx"] + 0.5) * factor - 0.5,
        "ry": geom["ry"] * factor,
        "rx": geom["rx"] * factor,
    }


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
