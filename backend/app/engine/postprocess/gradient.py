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

from ..gpu import run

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
    for c in range(3):
        plane = rgb[..., c]
        fit = _fit_channel(plane, order=order, method=method, strength=strength)
        if fit is None:
            report["channels"].append({"fitted": False})
            continue
        coef, sky, samples, guard = fit
        report["channels"].append({
            "fitted": True,
            "sky": sky,
            "samples": samples,
            "guard": None if guard is None else round(float(guard["factor"]), 4),
            "terms": int(coef.size) if isinstance(coef, np.ndarray) else 0,
        })
        for y0 in range(0, h, STRIP_ROWS):
            y1 = min(h, y0 + STRIP_ROWS)
            model = _evaluate(coef, y0, y1, h, w, order, method)
            delta = model - np.float32(sky)
            if guard is not None and guard["factor"] < 0.999:
                delta = delta * _guard_atten(y0, y1, w, guard)
            updated = _subtract(plane[y0:y1], delta, strength)
            finite = np.isfinite(plane[y0:y1])
            updated = np.where(finite, updated, plane[y0:y1])
            out[y0:y1, :, c] = updated
    if mono:
        return out[..., 0], report
    return out, report


def _as_rgb(src: np.ndarray) -> np.ndarray:
    if src.ndim == 2:
        return np.repeat(np.asarray(src, dtype=np.float32)[..., None], 3, axis=2)
    return np.array(src[..., :3], dtype=np.float32, copy=True)


def _fit_channel(plane: np.ndarray, *, order: int, method: str, strength: float):
    sampled = _grid_samples(plane)
    if sampled is None:
        return None
    xs, ys, vs, geom = sampled
    if vs.size < 8:
        return None
    coef, keep = _clip_and_fit(xs, ys, vs, order)
    if coef is None or int(keep.sum()) < 8:
        return None
    sky = float(np.median(vs[keep]))
    guard = _guard_factor(plane, coef, sky, order, geom, strength)
    packed = ("rbf", xs[keep], ys[keep], vs[keep]) if method == "rbf" else coef
    return packed, sky, int(keep.sum()), guard


def _grid_samples(plane: np.ndarray, tiles: int = 24, star_sigma: float = 3.0):
    """Sky samples on a grid.

    A tile is kept only when it is not a star and not part of an extended
    object. Stars come from a high-pass map, dilated. The object comes from a
    smoothed detection map; its bounding ellipse, scaled to that extent, is
    excluded so faint outer light cannot enter the fit. Residuals of the
    polynomial are sigma-clipped afterwards.
    """
    h, w = plane.shape
    stars, obj, geom = _object_masks(plane)
    tiles_y = max(4, min(tiles, h // 8))
    tiles_x = max(4, min(tiles, w // 8))
    th = max(1, h // tiles_y)
    tw = max(1, w // tiles_x)
    xs, ys, vs = [], [], []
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
            if stars is not None and float(stars[y0:y1, x0:x1].mean()) > 0.02:
                continue
            if obj is not None and float(obj[y0:y1, x0:x1].mean()) > 0.05:
                continue
            tile = plane[y0:y1, x0:x1]
            finite = tile[np.isfinite(tile)]
            if finite.size < 9:
                continue
            med = float(np.median(finite))
            mad = float(np.median(np.abs(finite - med))) * 1.4826
            bg = finite
            if mad > 0:
                star = finite > med + star_sigma * mad
                keep = ~star
                if int(keep.sum()) >= 9:
                    bg = finite[keep]
                elif float(star.mean()) > 0.05:
                    continue
            ys.append(_coord(yc, h))
            xs.append(_coord(xc, w))
            vs.append(float(np.median(bg)))
    if len(vs) < 8:
        return None
    return np.asarray(xs, np.float64), np.asarray(ys, np.float64), np.asarray(vs, np.float64), geom


def _object_masks(plane: np.ndarray):
    """Dilated star mask, extended-object mask, and the object's scaled ellipse."""
    from scipy.ndimage import binary_dilation, binary_opening, gaussian_filter, label

    h, w = plane.shape
    work = np.array(plane, dtype=np.float32, copy=True)
    finite = np.isfinite(work)
    if not finite.any():
        return None, None, None
    if not finite.all():
        work[~finite] = float(np.median(work[finite]))
    _sky, mad = _low_sky(work)
    mad = max(mad, 1e-6)
    hp = work - gaussian_filter(work, 2.0)
    hp_mad = 1.4826 * float(np.median(np.abs(hp - np.median(hp))))
    stars = hp > 5.0 * max(hp_mad, 1e-6)
    stars = binary_dilation(stars, iterations=max(2, min(h, w) // 80))
    # A gradient is in both smooths, so it cancels. A galaxy is in the medium
    # smooth and not in the wider one, so it remains.
    medium_sigma = max(2.0, min(h, w) / 40.0)
    wide_sigma = max(6.0, min(h, w) / 8.0)
    bump = gaussian_filter(work, medium_sigma) - gaussian_filter(work, wide_sigma)
    bump_mad = 1.4826 * float(np.median(np.abs(bump - np.median(bump))))
    extended = bump > 3.0 * max(bump_mad, 1e-6)
    extended = binary_opening(extended, iterations=max(1, int(medium_sigma // 3)))
    sigma = medium_sigma
    labels, n = label(extended)
    min_area = max(48, int(0.004 * h * w))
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
        obj = binary_dilation(best, iterations=max(2, int(sigma // 3)))
        ys, xs = np.nonzero(best)
        geom = {
            "cy": float(0.5 * (ys.min() + ys.max())),
            "cx": float(0.5 * (xs.min() + xs.max())),
            "ry": float(max(4.0, 0.5 * (ys.max() - ys.min()) * 1.2)),
            "rx": float(max(4.0, 0.5 * (xs.max() - xs.min()) * 1.2)),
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
    yy, xx = np.mgrid[0:h, 0:w]
    ell = ((yy - geom["cy"]) / geom["ry"]) ** 2 + ((xx - geom["cx"]) / geom["rx"]) ** 2
    halo = (ell > 1.0) & (ell < 2.2)
    outside = ell > 2.6
    if int(halo.sum()) < 30 or int(outside.sum()) < 30:
        return None
    # Subsample so a 26 MP frame does not build a second full model here.
    halo_i = np.flatnonzero(halo)
    out_i = np.flatnonzero(outside)
    if halo_i.size > 6000:
        halo_i = halo_i[:: halo_i.size // 6000]
    if out_i.size > 6000:
        out_i = out_i[:: out_i.size // 6000]
    hy, hx = np.unravel_index(halo_i, (h, w))
    oy, ox = np.unravel_index(out_i, (h, w))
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

    return run("postprocess-gradient", gpu, cpu)
