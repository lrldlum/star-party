"""Star-based registration: triangle asterism matching + least-squares affine.

Works across rigs: invariants are ratios of triangle side lengths, so the match
is independent of rotation, plate scale (different focal lengths / pixel sizes),
translation and mirror flips (e.g. a Newtonian vs. a refractor with a diagonal).
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

import numpy as np
from scipy.ndimage import affine_transform
from scipy.spatial import cKDTree

from . import gpu


class AlignmentError(RuntimeError):
    pass


@dataclass
class Transform:
    matrix: np.ndarray  # 2x3, maps source (x, y) -> reference (x, y)
    inliers: int
    rms: float

    @property
    def scale(self) -> float:
        return float(np.sqrt(abs(np.linalg.det(self.matrix[:, :2]))))

    @property
    def rotation_deg(self) -> float:
        m = self.matrix[:, :2]
        return float(np.degrees(np.arctan2(m[1, 0], m[0, 0])))

    @property
    def flipped(self) -> bool:
        return bool(np.linalg.det(self.matrix[:, :2]) < 0)

    def apply(self, pts: np.ndarray) -> np.ndarray:
        return pts @ self.matrix[:, :2].T + self.matrix[:, 2]

    def to_dict(self) -> dict:
        return {
            "matrix": self.matrix.tolist(),
            "inliers": self.inliers,
            "rms_px": round(self.rms, 4),
            "scale": round(self.scale, 5),
            "rotation_deg": round(self.rotation_deg, 3),
            "flipped": self.flipped,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Transform":
        return cls(np.array(d["matrix"], dtype=float), int(d.get("inliers", 0)), float(d.get("rms_px", 0)))

    @classmethod
    def identity(cls) -> "Transform":
        return cls(np.array([[1.0, 0, 0], [0, 1.0, 0]]), 0, 0.0)


def _triangles(pts: np.ndarray, k: int = 6):
    """Triangles from each star and its k nearest neighbours.

    Returns (invariants Nx2, vertex index triplets Nx3) with vertices ordered
    canonically (by the length of the opposite side) so correspondences align.
    """
    n = len(pts)
    if n < 3:
        return np.zeros((0, 2)), np.zeros((0, 3), dtype=int)
    tree = cKDTree(pts)
    kk = min(k + 1, n)
    _, nbrs = tree.query(pts, kk)
    seen = set()
    invs, tris = [], []
    for row in np.atleast_2d(nbrs):
        for tri in combinations(row, 3):
            key = tuple(sorted(tri))
            if key in seen:
                continue
            seen.add(key)
            p = pts[list(key)]
            # side opposite vertex i
            sides = np.array([
                np.linalg.norm(p[1] - p[2]),
                np.linalg.norm(p[0] - p[2]),
                np.linalg.norm(p[0] - p[1]),
            ])
            if sides.min() < 3.0:
                continue
            order = np.argsort(sides)  # vertex opposite shortest side first
            s = sides[order]
            invs.append((s[2] / s[1], s[1] / s[0]))
            tris.append(np.array(key)[order])
    if not invs:
        return np.zeros((0, 2)), np.zeros((0, 3), dtype=int)
    return np.asarray(invs), np.asarray(tris, dtype=int)


def _affine_from(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    a = np.column_stack([src, np.ones(len(src))])
    sol, *_ = np.linalg.lstsq(a, dst, rcond=None)
    return sol.T  # 2x3


def _similarity_from(src: np.ndarray, dst: np.ndarray, allow_flip: bool = True) -> np.ndarray:
    """Least-squares similarity (Umeyama), optionally allowing reflection."""
    mu_s, mu_d = src.mean(0), dst.mean(0)
    s0, d0 = src - mu_s, dst - mu_d
    cov = d0.T @ s0 / len(src)
    u, sv, vt = np.linalg.svd(cov)
    d = np.eye(2)
    if not allow_flip and np.linalg.det(u @ vt) < 0:
        d[1, 1] = -1
    r = u @ d @ vt
    var = (s0**2).sum() / len(src)
    scale = np.trace(np.diag(sv) @ d) / max(var, 1e-12)
    m = scale * r
    t = mu_d - m @ mu_s
    return np.column_stack([m, t])


def find_transform(
    src_pts: np.ndarray,
    ref_pts: np.ndarray,
    max_stars: int = 50,
    tol_px: float = 2.5,
    model: str = "affine",
) -> Transform:
    src = np.asarray(src_pts, float)[:max_stars]
    ref = np.asarray(ref_pts, float)[:max_stars]
    if len(src) < 4 or len(ref) < 4:
        raise AlignmentError("not enough stars to align")
    inv_s, tri_s = _triangles(src)
    inv_r, tri_r = _triangles(ref)
    if len(inv_s) == 0 or len(inv_r) == 0:
        raise AlignmentError("could not build star triangles")
    tree = cKDTree(inv_r)
    dist, idx = tree.query(inv_s, k=3, distance_upper_bound=0.02)
    ref_tree = cKDTree(ref)
    best = None
    best_count = 0
    candidates = []
    for i in range(len(inv_s)):
        for d, j in zip(np.atleast_1d(dist[i]), np.atleast_1d(idx[i])):
            if np.isfinite(d) and j < len(inv_r):
                candidates.append((d, i, j))
    if not candidates:
        raise AlignmentError("no matching star patterns")
    candidates.sort()
    for _, i, j in candidates[:3000]:
        m = _affine_from(src[tri_s[i]], ref[tri_r[j]])
        # Reject wildly non-similar maps (shear) early.
        sv = np.linalg.svd(m[:, :2], compute_uv=False)
        if sv[1] <= 0 or sv[0] / sv[1] > 1.25:
            continue
        mapped = src @ m[:, :2].T + m[:, 2]
        dd, _ = ref_tree.query(mapped, distance_upper_bound=tol_px)
        count = int(np.isfinite(dd).sum())
        if count > best_count:
            best_count, best = count, m
            if count >= 0.8 * min(len(src), len(ref)):
                break
    need = max(6, int(0.25 * min(len(src), len(ref))))
    if best is None or best_count < need:
        raise AlignmentError(f"star match too weak ({best_count} of {min(len(src), len(ref))} stars, need {need})")
    # Refine on all matched stars (use full lists for more support).
    src_all = np.asarray(src_pts, float)
    ref_all = np.asarray(ref_pts, float)
    ref_tree = cKDTree(ref_all)
    m = best
    for _ in range(3):
        mapped = src_all @ m[:, :2].T + m[:, 2]
        dd, jj = ref_tree.query(mapped, distance_upper_bound=tol_px)
        ok = np.isfinite(dd)
        if ok.sum() < 4:
            break
        s_ok, r_ok = src_all[ok], ref_all[jj[ok]]
        m = _affine_from(s_ok, r_ok) if (model == "affine" and ok.sum() >= 6) else _similarity_from(s_ok, r_ok)
    mapped = src_all @ m[:, :2].T + m[:, 2]
    dd, jj = ref_tree.query(mapped, distance_upper_bound=tol_px)
    ok = np.isfinite(dd)
    rms = float(np.sqrt(np.mean(dd[ok] ** 2))) if ok.any() else float("inf")
    return Transform(m, int(ok.sum()), rms)


WARP_BAND_ROWS = 256
WARP_THREADS = 4
GPU_WARP_BAND_ROWS = 1024  # CUDA backend: output rows per kernel call (bounds GPU temporaries)


def warp(image: np.ndarray, transform: Transform, out_shape: tuple[int, int], order: int = 3,
         out: np.ndarray | None = None, band_rows: int | None = None) -> np.ndarray:
    """Resample ``image`` onto the reference grid. Uncovered pixels are NaN.

    Bounded memory (QA 44e5528 P3-6; a 26 MP colour frame took ~1.5 GB over the frame, mostly scipy's float64
    spline coefficients for 3 planes at once): one colour plane at a time is spline-prefiltered into float32
    coefficients, then resampled in output row bands on a few threads (scipy.ndimage releases the GIL).
    Same as one affine_transform(prefilter=True) per plane to float32 rounding of the coefficients.
    ``out`` may be a preallocated float32 array / memory map of the output shape (x3 planes for colour).
    With the CUDA or Metal backend (engine/gpu.py) and no explicit ``band_rows``, the same steps run on the GPU.
    """
    m = np.vstack([transform.matrix, [0, 0, 1]])
    inv = np.linalg.inv(m)
    # scipy works in (row, col) = (y, x); convert x/y matrix to row/col.
    a = inv[:2, :2]
    t = inv[:2, 2]
    matrix_rc = np.array([[a[1, 1], a[1, 0]], [a[0, 1], a[0, 0]]])
    offset_rc = np.array([t[1], t[0]])
    planes = image[..., None] if image.ndim == 2 else image
    h, w = planes.shape[:2]
    oh, ow = int(out_shape[0]), int(out_shape[1])
    nplanes = planes.shape[2]
    if out is None:
        out = np.empty((oh, ow) if image.ndim == 2 else (oh, ow, nplanes), dtype=np.float32)
    out3 = out[..., None] if image.ndim == 2 else out
    rows = max(8, band_rows or WARP_BAND_ROWS)
    bands = [(y0, min(oh, y0 + rows)) for y0 in range(0, oh, rows)]

    def band_offset(y0):  # output row y0 is row 0 of the band
        return offset_rc + matrix_rc @ np.array([y0, 0.0])

    if band_rows is None:
        kind, _mods = gpu.accelerator()
        cpu_fn = lambda: _warp_cpu(planes, matrix_rc, band_offset, h, w, oh, ow, nplanes, order, out3, out, bands)
        if kind == "cuda":
            return gpu.run("warp", lambda cp, cnd: _warp_gpu(cp, cnd, planes, matrix_rc, band_offset, h, w, oh, ow,
                                                             nplanes, order, out3, out),
                           cpu_fn)
        if kind == "mps":
            from . import gpu_mps
            return gpu.run("warp", lambda torch, _nd: gpu_mps.warp_device(
                torch, planes, matrix_rc, band_offset, h, w, oh, ow, nplanes, order, out3, out), cpu_fn)
        if kind == "metal":
            from . import gpu_metal
            return gpu.run("warp", lambda mx, _nd: gpu_metal.warp_device(
                mx, planes, matrix_rc, band_offset, h, w, oh, ow, nplanes, order, out3, out), cpu_fn)
    return _warp_cpu(planes, matrix_rc, band_offset, h, w, oh, ow, nplanes, order, out3, out, bands)


def _warp_gpu(cp, cnd, planes, matrix_rc, band_offset, h, w, oh, ow, nplanes, order, out3, out):
    """CUDA variant of the warp below: same spline prefilter (float32 coefficients) and per-band affine maps,
    computed with cupyx.scipy.ndimage in float64 coordinates like scipy."""
    rows = max(8, GPU_WARP_BAND_ROWS)
    bands = [(y0, min(oh, y0 + rows)) for y0 in range(0, oh, rows)]
    mat = cp.asarray(matrix_rc, dtype=cp.float64)
    ones = cp.ones((h, w), dtype=cp.float32)
    valid = []
    for y0, y1 in bands:
        cov = cnd.affine_transform(ones, mat, offset=tuple(map(float, band_offset(y0))),
                                   output_shape=(y1 - y0, ow), order=1, cval=0.0, float64_coords=True)
        if not bool(cp.all(cp.isfinite(cov))):  # QA P3-1: a map of ones with cval 0 is finite everywhere
            raise gpu.GpuResultError(f"warp coverage rows {y0}-{y1}: non-finite values")
        valid.append(cov > 0.999)
        del cov
    del ones
    nan32 = cp.float32(np.nan)
    for c in range(nplanes):
        plane = np.asarray(planes[..., c], dtype=np.float32)
        if not np.isfinite(plane).all():
            plane = np.nan_to_num(plane, nan=float(np.nanmedian(plane)))
        dplane = cp.asarray(plane)
        del plane
        if order > 1:
            # QA 90334e1 P3-2: cupyx runs the recursive prefilter in the output dtype, scipy in float64 per axis and
            # then stores to the float32 output between axes. Do the same: float64 per axis, cast to float32 after
            # each axis, so the coefficients match the CPU path.
            coef = dplane
            for ax in range(coef.ndim):
                coef = cnd.spline_filter1d(coef, order, axis=ax, output=cp.float64, mode="constant").astype(cp.float32)
        else:
            coef = dplane
        del dplane
        for (y0, y1), ok in zip(bands, valid):
            res = cnd.affine_transform(coef, mat, offset=tuple(map(float, band_offset(y0))),
                                       output_shape=(y1 - y0, ow), order=order, cval=0.0, prefilter=False,
                                       mode="constant", float64_coords=True)
            if not bool(cp.all(cp.isfinite(res) | ~ok)):  # QA P3-1: data must be finite wherever the frame covers
                raise gpu.GpuResultError(f"warp plane {c} rows {y0}-{y1}: non-finite pixels inside the coverage")
            out3[y0:y1, :, c] = cp.asnumpy(cp.where(ok, res, nan32))
            del res
        del coef
    return out


def _warp_cpu(planes, matrix_rc, band_offset, h, w, oh, ow, nplanes, order, out3, out, bands):
    from concurrent.futures import ThreadPoolExecutor
    from scipy.ndimage import spline_filter

    ones = np.ones((h, w), dtype=np.float32)
    valid = np.empty((oh, ow), dtype=bool)

    def cover(b):
        y0, y1 = b
        valid[y0:y1] = affine_transform(ones, matrix_rc, offset=band_offset(y0), output_shape=(y1 - y0, ow),
                                        order=1, cval=0.0) > 0.999

    with ThreadPoolExecutor(max_workers=WARP_THREADS) as pool:
        list(pool.map(cover, bands))
        del ones
        for c in range(nplanes):
            plane = np.asarray(planes[..., c], dtype=np.float32)
            if not np.isfinite(plane).all():
                plane = np.nan_to_num(plane, nan=float(np.nanmedian(plane)))
            coef = spline_filter(plane, order, output=np.float32, mode="constant") if order > 1 else plane
            del plane

            def one(b, c=c, coef=coef):
                y0, y1 = b
                res = affine_transform(coef, matrix_rc, offset=band_offset(y0), output_shape=(y1 - y0, ow),
                                       order=order, cval=0.0, prefilter=False, mode="constant")
                out3[y0:y1, :, c] = np.where(valid[y0:y1], res, np.float32(np.nan))

            list(pool.map(one, bands))
            del coef
    return out


def phase_correlate(image: np.ndarray, ref: np.ndarray, smooth: float = 1.5) -> Transform:
    """Translation-only registration by FFT phase correlation (few-star fallback).

    Only valid for frames from the same rig/geometry as the reference (same
    scale and rotation), e.g. very short or narrowband subs with too few stars
    for the triangle matcher. Returns a Transform with inliers=0.
    """
    from scipy.ndimage import gaussian_filter

    if image.shape != ref.shape:
        raise AlignmentError("phase correlation needs the same frame size as the reference")

    def prep(a):
        a = np.nan_to_num(np.asarray(a, np.float64), nan=float(np.nanmedian(a)))
        a = gaussian_filter(a, smooth) - gaussian_filter(a, 25)
        hy = np.hanning(a.shape[0])[:, None]
        hx = np.hanning(a.shape[1])[None, :]
        return a * hy * hx

    fa, fb = np.fft.fft2(prep(image)), np.fft.fft2(prep(ref))
    cross = fb * np.conj(fa)
    cross /= np.maximum(np.abs(cross), 1e-12)
    corr = np.fft.ifft2(cross).real
    py, px = np.unravel_index(np.argmax(corr), corr.shape)
    h, w = corr.shape

    def sub(c_m, c_0, c_p):
        den = c_m - 2 * c_0 + c_p
        return 0.0 if den == 0 else 0.5 * (c_m - c_p) / den

    dy = py + sub(corr[(py - 1) % h, px], corr[py, px], corr[(py + 1) % h, px])
    dx = px + sub(corr[py, (px - 1) % w], corr[py, px], corr[py, (px + 1) % w])
    if dy > h / 2:
        dy -= h
    if dx > w / 2:
        dx -= w
    peak = float(corr[py, px])
    noise = float(np.std(corr))
    if noise > 0 and peak / noise < 6:
        raise AlignmentError(f"phase correlation peak too weak ({peak / noise:.1f} sigma)")
    return Transform(np.array([[1.0, 0, dx], [0, 1.0, dy]]), 0, 0.0)
