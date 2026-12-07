"""Background / gradient extraction.

Grid samples, with star pixels rejected inside each tile, then a residual
sigma-clip and a low-order 2D polynomial (or a thin-plate RBF on the same
samples). The model is subtracted per channel. The input array is not written.

Large frames are evaluated in row strips so a 26 MP colour image does not need
a second full-frame model in memory. The subtract runs through ``gpu.run``
when CUDA is the active backend.
"""

from __future__ import annotations

import numpy as np

from ..gpu import backend_name, run

STRIP_ROWS = 256


def extract_background(image: np.ndarray, step: dict | None = None, context: dict | None = None):
    """Return ``(image_copy_minus_gradient, report)``. ``image`` is unchanged."""
    del context
    step = step or {}
    strength = float(step.get("strength", 1.0))
    order = int(step.get("order", 2))
    method = str(step.get("method", "polynomial"))
    src = np.asarray(image)
    mono = src.ndim == 2
    rgb = _as_rgb(src)
    report = {"method": method, "order": order, "strength": strength, "channels": []}
    if strength <= 0 or min(rgb.shape[:2]) < 16:
        out = rgb[..., 0] if mono else rgb
        report["skipped"] = True
        return out, report
    out = np.array(rgb, dtype=np.float32, copy=True)
    h, w = rgb.shape[:2]
    # One set of sky tiles, chosen on luminance, so a channel that is noisier
    # cannot keep a different spatial sample and leave a chromatic gradient.
    lum = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]).astype(np.float32)
    located = _sky_locations(lum)
    report["relaxed"] = False if located is None else bool(located["relaxed"])
    shared_keep = None if located is None else _shared_keep(lum, located, order)
    for c in range(3):
        plane = rgb[..., c]
        fit = None if shared_keep is None else _fit_channel(
            plane, order=order, method=method, strength=strength, located=located, shared_keep=shared_keep,
        )
        if fit is None:
            report["channels"].append({
                "fitted": False, "skipped": True, "reason": "too few sky samples",
                "relaxed": report["relaxed"],
            })
            continue
        coef, sky, samples, guard, relaxed, geom = fit
        report["channels"].append({
            "fitted": True,
            "sky": sky,
            "samples": samples,
            "relaxed": relaxed,
            "low_samples": samples < 48,
            "guard": None if guard is None else round(float(guard["factor"]), 4),
            "terms": int(coef.size) if isinstance(coef, np.ndarray) else 0,
        })
        for y0 in range(0, h, STRIP_ROWS):
            y1 = min(h, y0 + STRIP_ROWS)
            model = _evaluate(coef, y0, y1, h, w, order, method)
            delta = model - np.float32(sky)
            delta = _cap_delta_inside_object(delta, y0, y1, h, w, geom)
            if guard is not None and guard["factor"] < 0.999:
                delta = delta * _guard_atten(y0, y1, w, guard)
            updated = _subtract(plane[y0:y1], delta, strength)
            finite = np.isfinite(plane[y0:y1])
            updated = np.where(finite, updated, plane[y0:y1])
            out[y0:y1, :, c] = updated
    if report["channels"] and not any(ch.get("fitted") for ch in report["channels"]):
        report["skipped"] = True
        report["reason"] = "too few sky samples"
    elif any(ch.get("low_samples") for ch in report["channels"]):
        report["low_samples"] = True
    if mono:
        return out[..., 0], report
    return out, report


def _as_rgb(src: np.ndarray) -> np.ndarray:
    if src.ndim == 2:
        return np.repeat(np.asarray(src, dtype=np.float32)[..., None], 3, axis=2)
    return np.array(src[..., :3], dtype=np.float32, copy=True)


def _shared_keep(lum: np.ndarray, located: dict, order: int) -> np.ndarray | None:
    """Which sky tiles survive the luminance residual clip. Every channel uses them."""
    sigma = 8.0 if located["relaxed"] else 3.0
    xs, ys, vs = _values_at(lum, located["boxes"], sigma)
    finite = np.isfinite(vs)
    if int(finite.sum()) < 8:
        return None
    # A tight clip on a real gradient throws away the corners and leaves a
    # couple of dozen tiles. Order 3 then bulges through the unsampled middle.
    coef, keep = _clip_and_fit(xs[finite], ys[finite], vs[finite], order, sigma=3.5, rounds=2)
    if coef is None or int(keep.sum()) < 8:
        return None
    chosen = np.zeros(vs.shape, dtype=bool)
    chosen[np.flatnonzero(finite)[keep]] = True
    return chosen


def _fit_channel(plane: np.ndarray, *, order: int, method: str, strength: float,
                 located: dict, shared_keep: np.ndarray):
    sigma = 8.0 if located["relaxed"] else 3.0
    xs, ys, vs = _values_at(plane, located["boxes"], sigma)
    use = shared_keep & np.isfinite(vs)
    if int(use.sum()) < 8:
        return None
    coef = _lstsq(xs[use], ys[use], vs[use], order)
    if coef is None:
        return None
    sky = float(np.median(vs[use]))
    guard = _guard_factor(plane, coef, sky, order, located["geom"], strength)
    packed = ("rbf", xs[use], ys[use], vs[use]) if method == "rbf" else coef
    return packed, sky, int(use.sum()), guard, bool(located["relaxed"]), located["geom"]


def _sky_locations(plane: np.ndarray, tiles: int = 48, star_sigma: float = 3.0) -> dict | None:
    """Sky-tile locations from luminance.

    Stars are dilated by a few PSF pixels. The object's ellipse is excluded on
    both the strict pass and the relaxed pass. Relaxing only widens the star
    and object fraction cuts. Residuals are sigma-clipped per channel later.
    """
    h, w = plane.shape
    stars, obj, geom = _object_masks(plane)
    strict = _collect_boxes(
        plane, stars, obj, geom, tiles, star_sigma, star_cut=0.02, obj_cut=0.05,
    )
    if strict is not None:
        return {"boxes": strict, "geom": geom, "relaxed": False, "shape": (h, w)}
    relaxed = _collect_boxes(
        plane, stars, obj, geom, tiles, star_sigma=8.0, star_cut=0.35, obj_cut=0.6,
    )
    if relaxed is None:
        return None
    return {"boxes": relaxed, "geom": geom, "relaxed": True, "shape": (h, w)}


def _values_at(plane: np.ndarray, boxes: list, star_sigma: float):
    """One value per box, aligned with ``boxes``. Missing tiles are NaN."""
    h, w = plane.shape
    xs = np.empty(len(boxes), np.float64)
    ys = np.empty(len(boxes), np.float64)
    vs = np.empty(len(boxes), np.float64)
    for i, (y0, y1, x0, x1) in enumerate(boxes):
        yc = (y0 + y1 - 1) / 2.0
        xc = (x0 + x1 - 1) / 2.0
        ys[i] = _coord(yc, h)
        xs[i] = _coord(xc, w)
        value = _tile_sky(plane[y0:y1, x0:x1], star_sigma)
        vs[i] = np.nan if value is None else value
    return xs, ys, vs


def _tile_sky(tile: np.ndarray, star_sigma: float) -> float | None:
    finite = tile[np.isfinite(tile)]
    if finite.size < 9:
        return None
    med = float(np.median(finite))
    mad = float(np.median(np.abs(finite - med))) * 1.4826
    if mad > 0:
        bg = finite[finite <= med + star_sigma * mad]
        if bg.size >= 9:
            return float(np.median(bg))
        if float((finite > med + star_sigma * mad).mean()) > 0.05:
            return None
    return med


def _collect_boxes(plane, stars, obj, geom, tiles, star_sigma, star_cut, obj_cut):
    """Tile boxes that pass the mask. The object ellipse is always excluded."""
    h, w = plane.shape
    tiles_y = max(4, min(tiles, h // 8))
    tiles_x = max(4, min(tiles, w // 8))
    th = max(1, h // tiles_y)
    tw = max(1, w // tiles_x)
    boxes = []
    for iy in range(tiles_y):
        for ix in range(tiles_x):
            y0 = iy * th
            x0 = ix * tw
            y1 = h if iy == tiles_y - 1 else (iy + 1) * th
            x1 = w if ix == tiles_x - 1 else (ix + 1) * tw
            yc = (y0 + y1 - 1) / 2.0
            xc = (x0 + x1 - 1) / 2.0
            if geom is not None and _inside_object(yc, xc, geom):
                continue
            if stars is not None and float(stars[y0:y1, x0:x1].mean()) > star_cut:
                continue
            if obj is not None and float(obj[y0:y1, x0:x1].mean()) > obj_cut:
                continue
            if _tile_sky(plane[y0:y1, x0:x1], star_sigma) is None:
                continue
            boxes.append((y0, y1, x0, x1))
    if len(boxes) < 8:
        return None
    return boxes


# Star wings are a few pixels, not a fraction of the frame. A 26 MP frame used
# to dilate by min(h, w) // 80 (~52 px) and mask almost every tile.
STAR_DILATE_PX = 4


def _bin_factor(h: int, w: int) -> int:
    """4 or 8 on a large frame so the mask filters run on a small grid."""
    short = min(h, w)
    if short >= 2400:
        return 8
    if short >= 900:
        return 4
    return 1


def _bin_mean(plane: np.ndarray, factor: int) -> np.ndarray:
    if factor <= 1:
        return np.asarray(plane, dtype=np.float32)
    h, w = plane.shape
    h2, w2 = h // factor, w // factor
    block = np.asarray(plane[: h2 * factor, : w2 * factor], dtype=np.float32)
    return block.reshape(h2, factor, w2, factor).mean(axis=(1, 3), dtype=np.float32)


def _upsample_mask(mask: np.ndarray, factor: int, h: int, w: int) -> np.ndarray:
    if factor <= 1:
        return mask
    up = np.repeat(np.repeat(mask, factor, axis=0), factor, axis=1)
    out = np.zeros((h, w), dtype=bool)
    y = min(h, up.shape[0])
    x = min(w, up.shape[1])
    out[:y, :x] = up[:y, :x]
    return out


def _filled(plane: np.ndarray) -> np.ndarray | None:
    work = np.array(plane, dtype=np.float32, copy=True)
    finite = np.isfinite(work)
    if not finite.any():
        return None
    if not finite.all():
        work[~finite] = float(np.median(work[finite]))
    return work


def _object_masks(plane: np.ndarray):
    """Dilated star mask, extended-object mask, and the object's scaled ellipse.

    Stars are dilated by a fixed 4 px (a PSF wing). The extended-object model
    is the expensive smooth, so on a large frame it is built on a 4× or 8×
    binned copy and nearest-neighbour upsampled.
    """
    from scipy.ndimage import binary_dilation, binary_opening, gaussian_filter, label

    h, w = plane.shape
    star_factor = 2 if min(h, w) >= 1600 else 1
    star_work = _filled(_bin_mean(plane, star_factor))
    if star_work is None:
        return None, None, None
    hp = star_work - gaussian_filter(star_work, 2.0)
    hp_mad = 1.4826 * float(np.median(np.abs(hp - np.median(hp))))
    # Float32 dust on a smooth sky has a MAD of zero. Dilating it covers the frame.
    sky_scale = max(abs(float(np.median(star_work))), 1.0)
    stars = hp > 5.0 * max(hp_mad, 1e-4 * sky_scale)
    stars = binary_dilation(stars, iterations=max(1, STAR_DILATE_PX // star_factor))
    stars = _upsample_mask(stars, star_factor, h, w)

    factor = _bin_factor(h, w)
    work = _filled(_bin_mean(plane, factor))
    if work is None:
        return stars, None, None
    _sky, mad = _low_sky(work)
    mad = max(mad, 1e-6)
    bh, bw = work.shape
    # A gradient is in both smooths, so it cancels. A galaxy is in the medium
    # smooth and not in the wider one, so it remains. Sigma is in binned pixels,
    # which is the full-frame sigma divided by ``factor``.
    medium_sigma = max(1.5, min(bh, bw) / 40.0)
    wide_sigma = max(3.0, min(bh, bw) / 8.0)
    truncate = 2.0 if wide_sigma > 12 else 4.0
    bump = gaussian_filter(work, medium_sigma, truncate=truncate) - gaussian_filter(
        work, wide_sigma, truncate=truncate
    )
    bump_mad = 1.4826 * float(np.median(np.abs(bump - np.median(bump))))
    extended = bump > 3.0 * max(bump_mad, 1e-6)
    extended = binary_opening(extended, iterations=max(1, int(medium_sigma // 3)))
    labels, n = label(extended)
    min_area = max(12, int(0.004 * bh * bw))
    best = None
    best_area = 0
    for i in range(1, int(n) + 1):
        comp = labels == i
        area = int(comp.sum())
        if area > best_area:
            best_area = area
            best = comp
    obj = None
    geom = None
    if best is not None and best_area >= min_area:
        grow = max(1, int(medium_sigma // 3))
        obj = _upsample_mask(binary_dilation(best, iterations=grow), factor, h, w)
        ys, xs = np.nonzero(best)
        geom = {
            "cy": float(0.5 * (ys.min() + ys.max()) + 0.5) * factor - 0.5,
            "cx": float(0.5 * (xs.min() + xs.max()) + 0.5) * factor - 0.5,
            "ry": float(max(4.0, 0.5 * (ys.max() - ys.min() + 1) * factor * 1.2)),
            "rx": float(max(4.0, 0.5 * (xs.max() - xs.min() + 1) * factor * 1.2)),
            "mad": float(mad),
        }
    return stars, obj, geom


def _low_sky(plane: np.ndarray) -> tuple[float, float]:
    """Sky level from the faint quartile of block medians, so a galaxy does not set it."""
    h, w = plane.shape
    by = max(4, h // 12)
    bx = max(4, w // 12)
    meds = []
    for y0 in range(0, h - by + 1, by):
        for x0 in range(0, w - bx + 1, bx):
            tile = plane[y0:y0 + by, x0:x0 + bx]
            tile = tile[np.isfinite(tile)]
            if tile.size:
                meds.append(float(np.median(tile)))
    if not meds:
        med = float(np.median(plane))
        return med, 1.4826 * float(np.median(np.abs(plane - med)))
    meds = np.asarray(meds)
    sky = float(np.percentile(meds, 25))
    mad = 1.4826 * float(np.median(np.abs(meds - np.median(meds))))
    return sky, max(mad, 1e-6)


def _inside_object(y: float, x: float, geom: dict) -> bool:
    return ((y - geom["cy"]) / geom["ry"]) ** 2 + ((x - geom["cx"]) / geom["rx"]) ** 2 <= 1.0


def _guard_factor(plane, coef, sky: float, order: int, geom, strength: float) -> dict | None:
    """Scale the model near the target so the local background stays within ~1σ of the sky.

    ``factor`` is 1 when the fit is already safe. Lower means the subtraction
    around the object is reduced. The corners keep the full model.
    """
    if geom is None or coef is None:
        return None
    h, w = plane.shape
    step = 1 if min(h, w) <= 800 else max(2, int(min(h, w) / 400))
    ys = np.arange(0, h, step)
    xs = np.arange(0, w, step)
    yy, xx = np.meshgrid(ys, xs, indexing="ij")
    ell = ((yy - geom["cy"]) / geom["ry"]) ** 2 + ((xx - geom["cx"]) / geom["rx"]) ** 2
    halo = (ell > 1.0) & (ell < 2.2)
    outside = ell > 2.6
    if int(halo.sum()) < 30 or int(outside.sum()) < 30:
        return None
    hy = yy[halo].ravel()
    hx = xx[halo].ravel()
    oy = yy[outside].ravel()
    ox = xx[outside].ravel()
    if hy.size > 6000:
        hy = hy[:: hy.size // 6000]
        hx = hx[:: hx.size // 6000]
    if oy.size > 6000:
        oy = oy[:: oy.size // 6000]
        ox = ox[:: ox.size // 6000]
    model_h = _eval_points(coef, _coords(hx, w), _coords(hy, h), order)
    local_before = float(np.median(plane[hy, hx]))
    model_local = float(np.median(model_h))
    global_sky = float(np.median(plane[oy, ox]))
    sigma = 1.4826 * float(np.median(np.abs(plane[oy, ox] - global_sky)))
    sigma = max(sigma, 1e-6)
    excess = model_local - sky
    local_after = local_before - float(strength) * excess
    floor = global_sky - sigma
    if excess <= 0 or local_after >= floor:
        factor = 1.0
    else:
        allowed = max(0.0, local_before - floor)
        factor = float(np.clip(allowed / (float(strength) * excess), 0.0, 1.0))
    return {**geom, "factor": factor, "sigma": sigma}


def _coords(pixels, n: int) -> np.ndarray:
    return (np.asarray(pixels, dtype=np.float64) / max(n - 1, 1)) * 2.0 - 1.0


def _cap_delta_inside_object(delta: np.ndarray, y0: int, y1: int, h: int, w: int, geom: dict | None) -> np.ndarray:
    """Do not subtract more inside the object than on its rim.

    Samples stop at the ellipse, so a polynomial is free to rise in that hole
    and dig the centre darker than the corners.
    """
    if geom is None:
        return delta
    # A mask that covers the frame is the star field, not one galaxy. Capping
    # it would leave the gradient in place.
    if geom["ry"] > 0.45 * h or geom["rx"] > 0.45 * w:
        return delta
    ys = np.arange(y0, y1, dtype=np.float32)
    xs = np.arange(w, dtype=np.float32)
    ell = ((ys[:, None] - geom["cy"]) / geom["ry"]) ** 2 + ((xs[None, :] - geom["cx"]) / geom["rx"]) ** 2
    rim = (ell >= 0.8) & (ell <= 1.2)
    inside = ell <= 1.0
    if int(rim.sum()) < 8 or not np.any(inside):
        return delta
    cap = np.float32(np.median(delta[rim]))
    return np.where(inside, np.minimum(delta, cap), delta).astype(np.float32)


def _guard_atten(y0: int, y1: int, w: int, guard: dict) -> np.ndarray:
    """1 away from the target, ``factor`` on the target. Smooth in between."""
    ys = np.arange(y0, y1, dtype=np.float32)
    xs = np.arange(w, dtype=np.float32)
    ell = ((ys[:, None] - guard["cy"]) / guard["ry"]) ** 2 + ((xs[None, :] - guard["cx"]) / guard["rx"]) ** 2
    # soft is 1 inside the object ellipse and falls to 0 by 1.6 times that radius
    t = np.clip((1.6 - np.sqrt(ell)) / 0.6, 0.0, 1.0).astype(np.float32)
    soft = t * t * (3.0 - 2.0 * t)
    factor = np.float32(guard["factor"])
    return 1.0 - (1.0 - factor) * soft


def _coord(pixel: float, n: int) -> float:
    return (pixel / max(n - 1, 1)) * 2.0 - 1.0


def _design_points(xs: np.ndarray, ys: np.ndarray, order: int) -> np.ndarray:
    cols = []
    for i in range(order + 1):
        for j in range(order + 1 - i):
            cols.append((xs ** j) * (ys ** i))
    return np.stack(cols, axis=1)


def _lstsq(xs, ys, vs, order: int) -> np.ndarray | None:
    if vs.size < 6:
        return None
    design = _design_points(xs, ys, order)
    coef, *_ = np.linalg.lstsq(design, vs, rcond=None)
    return coef


def _eval_points(coef: np.ndarray, xs, ys, order: int) -> np.ndarray:
    return _design_points(np.asarray(xs), np.asarray(ys), order) @ coef


def _clip_and_fit(xs, ys, vs, order: int, sigma: float = 2.5, rounds: int = 3):
    """Sigma-clip residuals against a polynomial, not against the global median.

    A real gradient is smooth, so clipping the raw samples would throw away the
    corners. Residuals from a low-order fit leave the gradient and drop tiles
    that a star still lifted.
    """
    keep = np.ones(vs.size, dtype=bool)
    coef = None
    need = (order + 1) * (order + 2) // 2
    for _ in range(rounds):
        if int(keep.sum()) < max(need, 6):
            break
        coef = _lstsq(xs[keep], ys[keep], vs[keep], order)
        if coef is None:
            break
        resid = vs - _eval_points(coef, xs, ys, order)
        med = float(np.median(resid[keep]))
        mad = float(np.median(np.abs(resid[keep] - med))) * 1.4826
        if mad < 1e-6:
            break
        keep = keep & (np.abs(resid - med) <= sigma * mad)
    return coef, keep


def _eval_strip(coef: np.ndarray, y0: int, y1: int, h: int, w: int, order: int) -> np.ndarray:
    ys = (_arange(y0, y1) / max(h - 1, 1)) * 2.0 - 1.0
    xs = (_arange(0, w) / max(w - 1, 1)) * 2.0 - 1.0
    acc = np.zeros((ys.size, xs.size), np.float64)
    xpow = [np.ones_like(xs)]
    ypow = [np.ones_like(ys)]
    for _ in range(order):
        xpow.append(xpow[-1] * xs)
        ypow.append(ypow[-1] * ys)
    k = 0
    for i in range(order + 1):
        for j in range(order + 1 - i):
            acc += coef[k] * ypow[i][:, None] * xpow[j][None, :]
            k += 1
    return acc.astype(np.float32)


def _arange(a: int, b: int) -> np.ndarray:
    return np.arange(a, b, dtype=np.float64)


def _evaluate(coef, y0, y1, h, w, order: int, method: str) -> np.ndarray:
    if method == "rbf":
        return _eval_rbf_strip(coef, y0, y1, h, w)
    return _eval_strip(coef, y0, y1, h, w, order)


def _eval_rbf_strip(packed, y0: int, y1: int, h: int, w: int) -> np.ndarray:
    _tag, xs, ys, vs = packed
    grid = _rbf_grid(xs, ys, vs)
    gh, gw = grid.shape
    gy = (_arange(y0, y1) / max(h - 1, 1)) * (gh - 1)
    gx = (_arange(0, w) / max(w - 1, 1)) * (gw - 1)
    y_i = np.clip(np.floor(gy).astype(int), 0, gh - 2)
    x_i = np.clip(np.floor(gx).astype(int), 0, gw - 2)
    y_f = (gy - y_i).astype(np.float32)
    x_f = (gx - x_i).astype(np.float32)
    g00 = grid[y_i[:, None], x_i[None, :]]
    g01 = grid[y_i[:, None], x_i[None, :] + 1]
    g10 = grid[y_i[:, None] + 1, x_i[None, :]]
    g11 = grid[y_i[:, None] + 1, x_i[None, :] + 1]
    top = g00 * (1 - x_f)[None, :] + g01 * x_f[None, :]
    bot = g10 * (1 - x_f)[None, :] + g11 * x_f[None, :]
    return (top * (1 - y_f)[:, None] + bot * y_f[:, None]).astype(np.float32)


_rbf_cache: dict[tuple, np.ndarray] = {}


def _rbf_grid(xs, ys, vs, n: int = 48) -> np.ndarray:
    key = (xs.tobytes(), ys.tobytes(), vs.tobytes(), n)
    cached = _rbf_cache.get(key)
    if cached is not None:
        return cached
    from scipy.interpolate import RBFInterpolator
    pts = np.column_stack([xs, ys])
    smooth = float(np.std(vs) * 0.05) ** 2 or 1e-4
    try:
        interp = RBFInterpolator(pts, vs, kernel="thin_plate_spline", smoothing=smooth)
    except Exception:
        interp = None
    q = np.linspace(-1.0, 1.0, n)
    qy, qx = np.meshgrid(q, q, indexing="ij")
    query = np.column_stack([qx.ravel(), qy.ravel()])
    if interp is None:
        grid = np.full((n, n), float(np.median(vs)), np.float32)
    else:
        grid = interp(query).reshape(n, n).astype(np.float32)
    if len(_rbf_cache) > 8:
        _rbf_cache.clear()
    _rbf_cache[key] = grid
    return grid


def _subtract(plane: np.ndarray, delta: np.ndarray, strength: float) -> np.ndarray:
    scale = np.float32(strength)

    def cpu():
        return np.asarray(plane, dtype=np.float32) - scale * np.asarray(delta, dtype=np.float32)

    def gpu(cp, _nd):
        out = cp.asarray(plane, dtype=cp.float32) - cp.float32(scale) * cp.asarray(delta, dtype=cp.float32)
        return cp.asnumpy(out)

    # Metal raises inside gpu.run and logs a fallback on every strip.
    if backend_name() != "cuda":
        return cpu()
    return run("postprocess-gradient", gpu, cpu)
