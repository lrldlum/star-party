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
        fit = _fit_channel(plane, order=order, method=method)
        if fit is None:
            report["channels"].append({"fitted": False})
            continue
        coef, sky, samples = fit
        report["channels"].append({
            "fitted": True,
            "sky": sky,
            "samples": samples,
            "terms": int(coef.size) if isinstance(coef, np.ndarray) else 0,
        })
        for y0 in range(0, h, STRIP_ROWS):
            y1 = min(h, y0 + STRIP_ROWS)
            model = _evaluate(coef, y0, y1, h, w, order, method)
            delta = model - np.float32(sky)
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


def _fit_channel(plane: np.ndarray, *, order: int, method: str):
    xs, ys, vs = _grid_samples(plane)
    if vs is None or vs.size < 8:
        return None
    coef, keep = _clip_and_fit(xs, ys, vs, order)
    if coef is None or int(keep.sum()) < 8:
        return None
    sky = float(np.median(vs[keep]))
    if method == "rbf":
        return ("rbf", xs[keep], ys[keep], vs[keep]), sky, int(keep.sum())
    return coef, sky, int(keep.sum())


def _grid_samples(plane: np.ndarray, tiles: int = 16, star_sigma: float = 3.0):
    h, w = plane.shape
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
            yc = (y0 + y1 - 1) / 2.0
            xc = (x0 + x1 - 1) / 2.0
            ys.append(_coord(yc, h))
            xs.append(_coord(xc, w))
            vs.append(float(np.median(bg)))
    if len(vs) < 8:
        return None, None, None
    return np.asarray(xs, np.float64), np.asarray(ys, np.float64), np.asarray(vs, np.float64)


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
