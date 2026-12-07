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
    gains = None if context is None else context.get("color_gains")
    clip = _clip_from_header(context)
    step = step or {}
    strength = float(step.get("strength", 1.0))
    arcsinh = bool(step.get("arcsinh", False))
    local_flatten = bool(step.get("local_flatten", False))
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
        curved, _report = _linked_stf(rgb, gains=gains, clip=clip, local_flatten=local_flatten)
        beta = None
        mode = "stf"
        local_flatten = bool(_report.get("local_flatten", False))
    if saturation != 1.0:
        curved = _saturate(curved, saturation)
    mixed = (1.0 - strength) * base + strength * np.clip(curved, 0, 1)
    mixed = np.clip(mixed, 0, 1).astype(np.float32)
    detail = {
        "mode": mode, "linked": True, "strength": strength,
        "saturation": saturation, "arcsinh_beta": beta,
        "local_flatten": local_flatten,
    }
    if mono:
        return mixed[..., 0], detail
    return mixed, detail


def _as_rgb(src: np.ndarray) -> np.ndarray:
    if src.ndim == 2:
        return np.repeat(np.asarray(src, dtype=np.float32)[..., None], 3, axis=2)
    return np.array(src[..., :3], dtype=np.float32, copy=True)


def _remove_large_scale(rgb: np.ndarray) -> np.ndarray:
    """Subtract only a slow sky gradient. Stars and the galaxy stay.

    Tiles cover the frame through the last row, and the border tiles are
    anchored so an order-2 fit cannot extrapolate a bright band off the
    bottom. The correction never lifts a pixel above the sky median.
    """
    from .gradient import _lstsq

    src = np.asarray(rgb, dtype=np.float32)
    h, w = src.shape[:2]
    if min(h, w) < 48:
        return src
    gy, gx = 18, 24
    if min(h, w) < 200:
        gy, gx = 10, 12
    planes = [src[..., c] for c in range(3)]
    tiles = [_border_tiles(plane, gy, gx) for plane in planes]
    ys = ((np.arange(gy) + 0.5) * h / gy)
    xs = ((np.arange(gx) + 0.5) * w / gx)
    yy, xx = np.meshgrid(ys, xs, indexing="ij")
    border = np.zeros((gy, gx), dtype=bool)
    border[0, :] = border[-1, :] = border[:, 0] = border[:, -1] = True
    finite = np.isfinite(tiles[0]) & np.isfinite(tiles[1]) & np.isfinite(tiles[2])
    if int(finite.sum()) < 12:
        return src
    cy = np.array([_coord_fast(float(p), h) for p in yy[finite]])
    cx = np.array([_coord_fast(float(p), w) for p in xx[finite]])
    design = _poly_design(cx, cy)
    values = [tiles[c][finite] for c in range(3)]
    border_flat = border[finite]
    keep = np.ones(cy.shape[0], dtype=bool)
    for _ in range(3):
        resid = np.zeros(cy.shape[0], dtype=np.float64)
        for c in range(3):
            coef = _lstsq(cx[keep], cy[keep], values[c][keep], 2)
            if coef is None:
                return src
            resid = np.maximum(resid, values[c] - design @ coef)
        centre = resid[keep & ~border_flat]
        if centre.size < 8:
            break
        mad = 1.4826 * float(np.median(np.abs(centre - np.median(centre)))) + 1e-6
        # Objects sit above the sky. The border stays, so the edge cannot be
        # clipped away and then extrapolated.
        dropped = (resid > 3.0 * mad) & ~border_flat
        new = keep & ~dropped
        if int(new.sum()) < 12 or np.array_equal(new, keep):
            keep = new
            break
        keep = new
    models = []
    for c in range(3):
        coef = _lstsq(cx[keep], cy[keep], values[c][keep], 2)
        if coef is None:
            return src
        models.append(_poly2(coef, h, w))
    lum_model = 0.2126 * models[0] + 0.7152 * models[1] + 0.0722 * models[2]
    pedestal = float(np.median(lum_model))
    lum = (0.2126 * src[..., 0] + 0.7152 * src[..., 1] + 0.0722 * src[..., 2]).astype(np.float32)
    # Positive delta subtracts. Nothing is allowed to push a pixel above the
    # sky median: a dark centre can be lifted up to that median, a bright
    # edge cannot be lifted further.
    delta = lum_model - np.float32(pedestal)
    lifted = lum - delta
    cap = np.maximum(lum, np.float32(pedestal))
    lifted = np.minimum(lifted, cap)
    applied = lum - lifted
    out = src - applied[..., None]
    bad = ~np.isfinite(src)
    if bad.any():
        out = np.array(out, dtype=np.float32, copy=True)
        out[bad] = np.nan
    return out.astype(np.float32)


def _border_tiles(plane: np.ndarray, gy: int, gx: int) -> np.ndarray:
    """Sky level of every tile, including the tiles that touch the frame edge."""
    h, w = plane.shape
    ys = np.linspace(0, h, gy + 1).astype(int)
    xs = np.linspace(0, w, gx + 1).astype(int)
    out = np.empty((gy, gx), np.float64)
    for i in range(gy):
        for j in range(gx):
            tile = plane[ys[i]:ys[i + 1], xs[j]:xs[j + 1]]
            tile = tile[np.isfinite(tile)]
            if tile.size < 16:
                out[i, j] = np.nan
                continue
            med = float(np.median(tile))
            mad = 1.4826 * float(np.median(np.abs(tile - med))) + 1e-6
            sky = tile[tile <= med + 2.0 * mad]
            out[i, j] = float(np.median(sky)) if sky.size else med
    return out


def _coord_fast(pixel: float, n: int) -> float:
    return (pixel / max(n - 1, 1)) * 2.0 - 1.0


def _poly_design(xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    return np.stack([np.ones_like(xs), xs, xs * xs, ys, xs * ys, ys * ys], axis=1)


def _lstsq_kept(xs, ys, vs, keep) -> np.ndarray | None:
    from .gradient import _lstsq
    return _lstsq(xs[keep], ys[keep], vs[keep], 2)


def _poly2(coef: np.ndarray, h: int, w: int) -> np.ndarray:
    """Order-2 polynomial. Terms match ``_design_points``: 1, x, x², y, xy, y²."""
    y = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
    x = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
    a, b, c, d, e, f = (np.float32(v) for v in coef)
    return (a + b * x + c * x * x + d * y + e * x * y + f * y * y).astype(np.float32)


def _linked_stf(rgb: np.ndarray, gains=None, clip: float | None = None, local_flatten: bool = False) -> tuple[np.ndarray, dict]:
    """STF measured on luminance and applied to R, G and B together.

    The default is the global curve. ``local_flatten`` opts into removing each
    channel's local sky first; that pass is what dug halos around faint stars.
    Saturated cores are greyed either way.
    """
    if local_flatten:
        prepared = _grey_saturated(_neutralize_sky(rgb), gains=gains, clip=clip)
        prepared = _flatten_luminance(prepared)
    else:
        prepared = _remove_large_scale(_grey_saturated(rgb, gains=gains, clip=clip))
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
    if not local_flatten:
        scale = _equalize_sky_scale(scale, lum)
    out = prepared * scale[..., None]
    peak = np.max(out, axis=2, keepdims=True)
    out = np.where(peak > 1, out / np.maximum(peak, np.float32(1e-6)), out)
    out = np.clip(out, 0, 1).astype(np.float32)
    out[~finite] = np.nan
    report.pop("_models", None)
    report["linked"] = True
    report["local_flatten"] = bool(local_flatten)
    report["neutralized"] = bool(local_flatten)
    return out, report


def _star_halo(plane: np.ndarray, radius: float = 10.0) -> np.ndarray:
    """Pixels within ``radius`` of a peak that clears the sky by 8 MAD."""
    from scipy.ndimage import distance_transform_edt, maximum_filter

    finite = np.isfinite(plane)
    if int(finite.sum()) < 16:
        return np.zeros(plane.shape, dtype=bool)
    sample = plane[finite]
    faint = sample[sample <= np.percentile(sample, 40)]
    med = float(np.median(faint))
    mad = 1.4826 * float(np.median(np.abs(faint - med))) + 1e-6
    filled = np.where(finite, plane, med).astype(np.float32)
    local = maximum_filter(filled, size=9)
    peaks = (filled == local) & (filled > med + 8.0 * mad)
    if not np.any(peaks):
        return np.zeros(plane.shape, dtype=bool)
    return distance_transform_edt(~peaks) <= float(radius)


def _finite_percentile(samples: np.ndarray, pct: float) -> np.ndarray:
    """Percentile along the last axis, ignoring NaN. Too few samples → NaN."""
    finite = np.isfinite(samples)
    count = finite.sum(axis=-1)
    order = np.argsort(np.where(finite, samples, np.inf), axis=-1)
    idx = np.clip((count * (pct / 100.0)).astype(int), 0, samples.shape[-1] - 1)
    picked = np.take_along_axis(np.take_along_axis(samples, order, axis=-1), idx[..., None], axis=-1)[..., 0]
    picked = picked.astype(np.float32)
    picked[count < 8] = np.nan
    return picked


def _local_sky(plane: np.ndarray, tiles: int = 48, geom: dict | None = None) -> np.ndarray:
    """Star-masked sky on a fine grid, with the corners pinned.

    Each block contributes its faint percentile, so a compact star does not
    move it. Blocks a halo still lifts are dropped by a low-order residual
    clip and filled from the nearest clean block, which keeps a real gradient
    and does not paint a disc around the star. The four corners are the
    polynomial at the corner when the corner block itself was a star.
    """
    from scipy.ndimage import distance_transform_edt, gaussian_filter, zoom

    from .gradient import _clip_and_fit, _coord, _eval_points

    h, w = plane.shape
    factor = max(8, int(min(h, w) / tiles))
    h2, w2 = h // factor, w // factor
    if h2 < 4 or w2 < 4:
        finite = plane[np.isfinite(plane)]
        level = float(np.median(finite)) if finite.size else 0.0
        return np.full((h, w), level, np.float32)
    # An 8–12 px halo around every 8-MAD peak. Without it the faint percentile
    # of a block is the wing, and r = 4–8 is subtracted below the true sky.
    masked = np.array(plane, dtype=np.float32, copy=True)
    masked[_star_halo(plane, radius=10.0)] = np.nan
    view = masked[:h2 * factor, :w2 * factor]
    view = view.reshape(h2, factor, w2, factor).transpose(0, 2, 1, 3).reshape(h2, w2, factor * factor)
    coarse = _finite_percentile(view, 20)
    # A block that is mostly halo has only the wing left. Drop it.
    coarse[np.isfinite(view).mean(axis=-1) < 0.5] = np.nan
    if geom is not None and geom["ry"] <= 0.45 * h and geom["rx"] <= 0.45 * w:
        # The fitted ellipse stops at the bright core. The wings outside it
        # would otherwise be read as sky and lift the whole model.
        yy = (np.arange(h2) + 0.5) * factor
        xx = (np.arange(w2) + 0.5) * factor
        grow = 1.8 if min(float(geom["ry"]), float(geom["rx"])) > 24.0 else 1.0
        ry = max(float(geom["ry"]), 1.0) * grow
        rx = max(float(geom["rx"]), 1.0) * grow
        ell = ((yy[:, None] - geom["cy"]) / ry) ** 2 + ((xx[None, :] - geom["cx"]) / rx) ** 2
        coarse = np.where(ell <= 1.0, np.nan, coarse)
    finite = np.isfinite(coarse)
    if int(finite.sum()) < 8:
        level = float(np.nanmedian(plane)) if np.isfinite(plane).any() else 0.0
        return np.full((h, w), level, np.float32)
    ys = (np.arange(h2) + 0.5) * factor
    xs = (np.arange(w2) + 0.5) * factor
    yy, xx = np.meshgrid(ys, xs, indexing="ij")
    flat_y = np.array([_coord(p, h) for p in yy.ravel()])
    flat_x = np.array([_coord(p, w) for p in xx.ravel()])
    values = coarse.ravel()
    good = np.isfinite(values)
    _coef, keep = _clip_and_fit(flat_x[good], flat_y[good], values[good], order=2, sigma=4.0, rounds=3)
    chosen = np.zeros(values.shape, dtype=bool)
    if keep is not None:
        chosen[np.flatnonzero(good)[keep]] = True
    # Corners stay even when a smooth gradient makes them the residual, unless
    # the corner block is a star sitting well above the fit.
    corner_ids = (0, w2 - 1, (h2 - 1) * w2, h2 * w2 - 1)
    if _coef is not None:
        fitted = _eval_points(_coef, flat_x, flat_y, 2)
        for index in corner_ids:
            if not np.isfinite(values[index]):
                values[index] = float(fitted[index])
                chosen[index] = True
                continue
            if values[index] <= float(fitted[index]) + 0.01 * max(abs(float(fitted[index])), 1.0):
                chosen[index] = True
            else:
                values[index] = float(fitted[index])
                chosen[index] = True
    cleaned = values.reshape(h2, w2)
    bad = ~chosen.reshape(h2, w2)
    if bad.any() and (~bad).any():
        _dist, (iy, ix) = distance_transform_edt(bad, return_indices=True)
        cleaned = cleaned[iy, ix]
    cleaned = gaussian_filter(cleaned.astype(np.float32), 0.6)
    sky = zoom(cleaned, (h / h2, w / w2), order=1)
    # Drop structure finer than the vignette, so an 8 px texture is not subtracted.
    sky = gaussian_filter(sky[:h, :w].astype(np.float32), 8.0)
    return sky.astype(np.float32)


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
    lum_out = lum - sky + np.float32(pedestal)
    diff = lum_out[:, 1:] - lum_out[:, :-1]
    finite_d = np.isfinite(diff)
    if finite_d.any():
        abs_d = np.abs(diff[finite_d])
        quiet = abs_d[abs_d <= np.percentile(abs_d, 60)]
        noise = 1.4826 * float(np.median(quiet)) / np.sqrt(2.0)
    else:
        noise = 0.0
    # A sky estimate that still includes the wing must not push the annulus
    # more than one sigma under the pre-flatten background.
    floor = np.float32(pedestal - max(noise, 0.0))
    deficit = np.zeros(lum.shape, np.float32)
    ok = np.isfinite(lum_out)
    deficit[ok] = np.maximum(floor - lum_out[ok], 0.0)
    out = out + deficit[..., None]
    bad = ~np.isfinite(rgb)
    if bad.any():
        out = np.array(out, dtype=np.float32, copy=True)
        out[bad] = np.nan
    return out.astype(np.float32)


# 16-bit well, short of the 65535 rail. A core at the sensor clip sits near
# 0.74 of 0.98× the gained frame maximum, so a frame-max threshold misses it.
SENSOR_CLIP = 65135.0


def _clip_from_header(context) -> float:
    """Sensor clip from SATURATE or DATAMAX. 65135 is the fallback."""
    header = None if context is None else context.get("header")
    if header is not None:
        for key in ("SATURATE", "DATAMAX"):
            try:
                value = float(header[key])
            except (KeyError, TypeError, ValueError, IndexError):
                continue
            if np.isfinite(value) and value > 1000.0:
                return value
    return float(SENSOR_CLIP)


def _equalize_sky_scale(scale: np.ndarray, lum: np.ndarray) -> np.ndarray:
    """One scale on the smooth sky. High-pass texture keeps its own scale."""
    from scipy.ndimage import gaussian_filter

    finite = np.isfinite(lum) & np.isfinite(scale)
    if int(finite.sum()) < 32:
        return scale
    sample = lum[finite]
    faint = sample[sample <= np.percentile(sample, 40)]
    med = float(np.median(faint))
    filled = np.where(np.isfinite(lum), lum, med).astype(np.float32)
    smooth = gaussian_filter(filled, 12.0)
    hp = filled - smooth
    hp_mad = 1.4826 * float(np.median(np.abs(hp[finite]))) + 1e-3
    band = max(4.0 * hp_mad, 0.012 * abs(med))
    sky = finite & (np.abs(smooth - med) <= band) & (np.abs(hp) <= 2.0 * hp_mad)
    if int(sky.sum()) < 16:
        return scale
    out = np.array(scale, dtype=np.float32, copy=True)
    out[sky] = np.float32(np.median(scale[sky]))
    return out


def _grey_saturated(rgb: np.ndarray, gains=None, clip: float | None = None) -> np.ndarray:
    """Grey the whole core when any channel hits the sensor clip.

    The clip is 0.95× the FITS saturation (65135 if the header has none) times
    that channel's colour gain. The mask is dilated by 2 px and feathered.
    Blending only the clipped channel leaves the other two coloured.
    """
    from scipy.ndimage import binary_dilation, gaussian_filter

    finite = np.isfinite(rgb)
    if not finite.any():
        return rgb
    if gains is None:
        applied = np.ones(3, np.float32)
    else:
        applied = np.asarray(gains, dtype=np.float32).reshape(3)
    level = float(SENSOR_CLIP if clip is None else clip)
    threshold = np.float32(0.95 * level) * applied
    hot = np.any(np.where(finite, rgb, -np.inf) >= threshold, axis=2)
    if not np.any(hot):
        return rgb
    grown = binary_dilation(hot, iterations=2)
    weight = np.clip(gaussian_filter(grown.astype(np.float32), 1.0), 0.0, 1.0)[..., None]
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
