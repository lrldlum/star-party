"""Normalization, pixel rejection and weighted integration of registered frames."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import warnings

import numpy as np

from . import gpu
from .preempt import check as preempt_check


@dataclass
class IntegrationParams:
    rejection: str = "winsorized"  # "sigma" | "winsorized" | "none"
    kappa_low: float = 4.0
    kappa_high: float = 3.0
    iterations: int = 3
    weighting: str = "noise"  # "noise" | "equal" | "exposure"
    normalize: bool = True  # additive + scaling normalization to the reference
    min_frames_for_rejection: int = 3
    chunk_mb: int = 256

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "IntegrationParams":
        base = cls()
        for k, v in (d or {}).items():
            if hasattr(base, k):
                setattr(base, k, type(getattr(base, k))(v))
        return base


def robust_stats(image: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per-channel (location, scale) = (median, 1.4826*MAD) over finite pixels."""
    planes = image[..., None] if image.ndim == 2 else image
    loc, scl = [], []
    for c in range(planes.shape[-1]):
        v = planes[..., c]
        v = v[np.isfinite(v)]
        if v.size > 2_000_000:
            v = v[:: v.size // 2_000_000 + 1]
        if v.size == 0:
            loc.append(0.0)
            scl.append(1.0)
            continue
        m = float(np.median(v))
        s = float(np.median(np.abs(v - m))) * 1.4826
        loc.append(m)
        scl.append(max(s, 1e-9))
    return np.array(loc), np.array(scl)


def robust_stats_banded(image: np.ndarray, rows: int = 256) -> tuple[np.ndarray, np.ndarray]:
    """robust_stats() with the same result, reading the frame in row bands (a memory map stays a memory map): the
    finite samples kept are exactly v[::step] of the full-frame version, gathered band by band, so no full-frame
    copy per channel is made (QA 44e5528 P3-6)."""
    planes_nd = image.ndim
    nch = 1 if planes_nd == 2 else image.shape[-1]
    h = image.shape[0]
    counts = np.zeros(nch, dtype=np.int64)
    for y0 in range(0, h, rows):
        band = np.asarray(image[y0:y0 + rows])
        band = band[..., None] if planes_nd == 2 else band
        counts += np.isfinite(band).reshape(-1, nch).sum(axis=0)
    steps = [int(n // 2_000_000 + 1) if n > 2_000_000 else 1 for n in counts]
    pieces: list[list[np.ndarray]] = [[] for _ in range(nch)]
    pos = [0] * nch
    for y0 in range(0, h, rows):
        band = np.asarray(image[y0:y0 + rows])
        band = band[..., None] if planes_nd == 2 else band
        for c in range(nch):
            v = band[..., c]
            v = v[np.isfinite(v)]
            first = (-pos[c]) % steps[c]
            pieces[c].append(np.array(v[first::steps[c]]))
            pos[c] += v.size
    loc, scl = [], []
    for c in range(nch):
        if counts[c] == 0:
            loc.append(0.0)
            scl.append(1.0)
            continue
        v = np.concatenate(pieces[c])
        m = float(np.median(v))
        s = float(np.median(np.abs(v - m))) * 1.4826
        loc.append(m)
        scl.append(max(s, 1e-9))
    return np.array(loc), np.array(scl)


@dataclass
class Normalization:
    """frame' = (frame - loc) * k + ref_loc, per channel."""

    loc: list[float]
    k: list[float]
    ref_loc: list[float]
    noise: float  # luminance noise after normalization (reference units)

    def apply(self, frame: np.ndarray) -> np.ndarray:
        loc = np.asarray(self.loc, np.float32)
        k = np.asarray(self.k, np.float32)
        ref = np.asarray(self.ref_loc, np.float32)
        return ((frame - loc) * k + ref).astype(np.float32)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Normalization":
        return cls(**d)


def compute_normalization(frame: np.ndarray, ref_loc, ref_scale, star_ratio: float | None = None,
                          noise_px: float | None = None, stats=None) -> Normalization:
    """Match a registered frame to the reference.

    Location: per-channel background median. Scale: the ratio of star fluxes
    when known (photometric, robust across cameras/gains) else the ratio of
    background dispersion.
    """
    loc, scale = stats if stats is not None else robust_stats(frame)
    if star_ratio and np.isfinite(star_ratio) and star_ratio > 0:
        k = np.full_like(loc, 1.0 / star_ratio)
    else:
        k = np.asarray(ref_scale) / np.maximum(scale, 1e-9)
    # noise of the normalized frame (luminance)
    noise = float(np.mean(scale * k)) if noise_px is None else float(noise_px * np.mean(k))
    return Normalization(loc.tolist(), k.tolist(), list(map(float, ref_loc)), noise)


@dataclass
class IntegrationResult:
    image: np.ndarray  # (H, W, 3) or (H, W)
    coverage: np.ndarray  # number of frames contributing per pixel
    weights: list[float]
    rejected_fraction: list[float]  # per input frame, low+high rejected / covered
    params: dict = field(default_factory=dict)


def noise_floor(cube: np.ndarray, xp=np) -> np.ndarray | float:
    """Typical per-pixel scatter between frames (per channel).

    The per-pixel spread estimated from a handful of frames is very noisy and
    often far too small, which over-clips good data. The median of the
    per-pixel standard deviations over a chunk is a stable estimate of the
    background noise and is used as a lower bound on sigma.
    """
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        sd = xp.nanstd(cube, axis=0, ddof=1)
    if xp is not np:  # QA e6ff72b N4: the per-pixel spread must be finite where >= 2 samples exist (GPU only)
        n = xp.isfinite(cube).sum(axis=0)
        if bool(((n >= 2) & ~xp.isfinite(sd)).any()):
            raise gpu.GpuResultError("integrate: non-finite per-pixel spread (noise floor) where samples exist")
    if sd.ndim == 3:
        floor = xp.nanmedian(sd.reshape(-1, sd.shape[-1]), axis=0)
        return xp.where(xp.isfinite(floor), floor, 0.0)
    f = float(xp.nanmedian(sd))
    return f if np.isfinite(f) else 0.0


def nanmedian0(a: np.ndarray, xp=np) -> np.ndarray:
    """np.nanmedian(a, axis=0), same result, without numpy's masked-array path.

    For a few frames (axis 0 small) numpy falls back to a masked-array median that took ~2/3 of every integration
    (15 s for 4 preview-size frames on the box). Sorting along axis 0 puts NaNs last; the median of the n valid
    samples is then the mean of the elements at (n-1)//2 and n//2. All-NaN columns give NaN, like numpy.
    """
    a = xp.asarray(a)
    s = xp.sort(a, axis=0)
    n = (~xp.isnan(a)).sum(axis=0)
    lo = xp.maximum((n - 1) // 2, 0)[None]
    hi = xp.maximum(n // 2, 0)[None]
    vlo = xp.take_along_axis(s, lo, axis=0)[0]
    vhi = xp.take_along_axis(s, hi, axis=0)[0]
    out = (vlo + vhi) / xp.asarray(2, dtype=s.dtype)
    return xp.where(n > 0, out, np.nan).astype(s.dtype if np.issubdtype(s.dtype, np.floating) else np.float64, copy=False)


def _clip(cube: np.ndarray, params: IntegrationParams, xp=np) -> np.ndarray:
    """Return a boolean "keep" mask for cube (N, ...). ``xp`` is numpy, or cupy for the CUDA backend."""
    with warnings.catch_warnings():
        # All-NaN columns (pixels outside every frame) are expected at mosaic edges.
        warnings.simplefilter("ignore", RuntimeWarning)
        return _clip_impl(cube, params, xp)


def _check_stats_gpu(xp, keep, center, sigma, floor) -> None:
    """QA e6ff72b N4: on the GPU the clip statistics must be finite wherever samples exist (center where >= 1 kept
    sample, sigma where >= 2), else a silent device fault would change rejection. The CPU path never calls this."""
    cnt = keep.sum(axis=0)
    bad = ((cnt >= 1) & ~xp.isfinite(center)) | ((cnt >= 2) & ~xp.isfinite(sigma))
    if bool(bad.any()) or not bool(xp.all(xp.isfinite(xp.asarray(floor)))):
        raise gpu.GpuResultError("integrate: non-finite rejection statistics (center/sigma/noise floor) where "
                                 "samples exist")


def _clip_impl(cube: np.ndarray, params: IntegrationParams, xp=np) -> np.ndarray:
    valid = xp.isfinite(cube)
    floor = noise_floor(cube, xp) if cube.shape[0] >= 2 else 0.0
    if params.rejection == "none" or cube.shape[0] < params.min_frames_for_rejection:
        return valid
    keep = valid.copy()
    data = cube
    for _ in range(params.iterations):
        work = xp.where(keep, data, np.nan)
        with np.errstate(all="ignore"):
            center = nanmedian0(work, xp)
            # Robust spread: with few frames the plain std is inflated by the
            # very outlier we want to remove, so start from MAD.
            sigma = 1.4826 * nanmedian0(xp.abs(work - center), xp)
            if params.rejection == "winsorized":
                # Winsorize: clamp to center +/- 1.5 sigma, recompute sigma.
                for _w in range(3):
                    lo = center - 1.5 * sigma
                    hi = center + 1.5 * sigma
                    wins = xp.clip(work, lo, hi)
                    center = xp.nanmean(wins, axis=0)
                    sigma = 1.134 * xp.nanstd(wins, axis=0)
        if xp is not np:
            _check_stats_gpu(xp, keep, center, sigma, floor)
        sigma = xp.maximum(sigma, floor)
        sigma = xp.where(xp.isfinite(sigma), sigma, np.inf)
        new_keep = keep & (data >= center - params.kappa_low * sigma) & (data <= center + params.kappa_high * sigma)
        count = new_keep.sum(axis=0)
        # Never reject down to fewer than 2 samples.
        new_keep = xp.where(count[None] >= 2, new_keep, keep)
        if (new_keep == keep).all():
            break
        keep = new_keep
    return keep


def integrate(frames, weights, params: IntegrationParams | None = None) -> IntegrationResult:
    """Integrate registered, normalized frames.

    ``frames`` is a sequence of arrays (or np.memmap / lazily loaded arrays) of
    identical shape (H, W, C). Processed in row chunks to bound memory.
    """
    params = params or IntegrationParams()
    frames = list(frames)
    if not frames:
        raise ValueError("no frames to integrate")
    w = np.asarray(weights, dtype=np.float64)
    if w.shape[0] != len(frames):
        raise ValueError("weights do not match frames")
    w = np.maximum(w, 0)
    if w.sum() <= 0:
        w = np.ones_like(w)
    shape = frames[0].shape
    h = shape[0]
    per_row = len(frames) * int(np.prod(shape[1:])) * 4 * 6  # cube + temporaries
    rows = max(8, int(params.chunk_mb * 1024 * 1024 / max(per_row, 1)))
    out = np.full(shape, np.nan, dtype=np.float32)
    coverage = np.zeros(shape[:2], dtype=np.int32)
    rejected = np.zeros(len(frames), dtype=np.float64)
    covered = np.zeros(len(frames), dtype=np.float64)
    wv = w.reshape((-1,) + (1,) * len(shape)).astype(np.float32)
    kind, _mods = gpu.accelerator()
    cpu_fn = lambda: _integrate_cpu(frames, w, wv, params, shape, rows, out, coverage, rejected, covered)
    if kind == "cuda":
        def gpu_fn(cp, cnd):
            o, cv, rj, cvd = _integrate_gpu(cp, frames, wv, params, shape, rows)
            return IntegrationResult(o, cv, w.tolist(), (rj / np.maximum(cvd, 1)).tolist(), params.to_dict())
        return gpu.run("integrate", gpu_fn, cpu_fn)
    if kind == "mps":
        from . import gpu_mps

        def mps_fn(torch, _nd):
            o, cv, rj, cvd = gpu_mps.integrate_device(torch, frames, wv, params, shape, rows)
            return IntegrationResult(o, cv, w.tolist(), (rj / np.maximum(cvd, 1)).tolist(), params.to_dict())
        return gpu.run("integrate", mps_fn, cpu_fn)
    if kind == "metal":
        from . import gpu_metal

        def metal_fn(mx, _nd):
            o, cv, rj, cvd = gpu_metal.integrate_device(mx, frames, wv, params, shape, rows)
            return IntegrationResult(o, cv, w.tolist(), (rj / np.maximum(cvd, 1)).tolist(), params.to_dict())
        return gpu.run("integrate", metal_fn, cpu_fn)
    return cpu_fn()


def _integrate_gpu(cp, frames, wv, params, shape, rows):
    """CUDA variant of _integrate_cpu: same row chunks (noise_floor is per chunk, so the same chunks give the same
    rejection), with the cube, the clip and the weighted mean on the device."""
    h = shape[0]
    out = np.full(shape, np.nan, dtype=np.float32)
    coverage = np.zeros(shape[:2], dtype=np.int32)
    rejected = np.zeros(len(frames), dtype=np.float64)
    covered = np.zeros(len(frames), dtype=np.float64)
    dwv = cp.asarray(wv)
    all_pos = bool((wv > 0).all())
    for y0 in range(0, h, rows):
        preempt_check()
        y1 = min(h, y0 + rows)
        cube = cp.asarray(np.stack([np.asarray(f[y0:y1], dtype=np.float32) for f in frames], axis=0))
        valid = cp.isfinite(cube)
        keep = _clip(cube, params, cp)
        axes = tuple(range(1, cube.ndim))
        covered += cp.asnumpy(valid.sum(axis=axes))
        rejected += cp.asnumpy((valid & ~keep).sum(axis=axes))
        ww = cp.where(keep, dwv, 0.0)
        num = cp.where(keep, cube, 0.0) * ww
        den = ww.sum(axis=0)
        chunk = num.sum(axis=0) / den
        chunk[den <= 0] = np.nan
        # QA 90334e1 P3-1: the mean is finite exactly where some frame has data (rejection never drops a pixel's
        # last 2 samples); with zero-weight frames only "no data -> no value" can be required.
        expect = valid.any(axis=0)
        fin = cp.isfinite(chunk)
        bad = (fin != expect) if all_pos else (fin & ~expect)
        if bool(bad.any()):
            raise gpu.GpuResultError(f"integrate rows {y0}-{y1}: result does not match the frame coverage")
        out[y0:y1] = cp.asnumpy(chunk)
        cov = valid.any(axis=-1) if cube.ndim == 4 else valid
        coverage[y0:y1] = cp.asnumpy(cov.sum(axis=0))
        del cube, valid, keep, ww, num, den, chunk, cov, expect, fin, bad
    return out, coverage, rejected, covered


def _integrate_cpu(frames, w, wv, params, shape, rows, out, coverage, rejected, covered):
    h = shape[0]
    for y0 in range(0, h, rows):
        preempt_check()  # background integration gives way to a waiting light between row chunks
        y1 = min(h, y0 + rows)
        cube = np.stack([np.asarray(f[y0:y1], dtype=np.float32) for f in frames], axis=0)
        valid = np.isfinite(cube)
        keep = _clip(cube, params)
        axes = tuple(range(1, cube.ndim))
        covered += valid.sum(axis=axes)
        rejected += (valid & ~keep).sum(axis=axes)
        ww = np.where(keep, wv, 0.0)
        num = np.where(keep, cube, 0.0) * ww
        den = ww.sum(axis=0)
        with np.errstate(all="ignore"):
            chunk = num.sum(axis=0) / den
        chunk[den <= 0] = np.nan
        out[y0:y1] = chunk
        cov = valid.any(axis=-1) if cube.ndim == 4 else valid
        coverage[y0:y1] = cov.sum(axis=0)
    frac = (rejected / np.maximum(covered, 1)).tolist()
    return IntegrationResult(out, coverage, w.tolist(), frac, params.to_dict())


class RunningStack:
    """Incremental weighted mean/variance with localized transient rejection for Live previews.

    Compares only the high-pass residual (``delta - lowpass(delta)``) against a floored
    running sigma and rejects jointly across RGB channels. That rejects sharp localized
    transients (satellites, planes, cosmic rays, hot pixels) while staying immune to slow
    large-scale sky-gradient drift, meridian-flip vignetting shifts, and shifted dust motes
    that otherwise caused per-channel lockout contours over long sessions.
    """

    def __init__(self, shape, kappa: float = 4.0, warmup: int = 3, kappa_low: float = 5.0):
        self.shape = tuple(shape)
        self.kappa = kappa
        self.kappa_low = kappa_low
        self.warmup = warmup
        self.sum_w = np.zeros(shape, np.float64)
        self.sum_wx = np.zeros(shape, np.float64)
        self.sum_wxx = np.zeros(shape, np.float64)
        self.count = 0

    def _hf_outliers(self, dc: np.ndarray, sig_c: np.ndarray, ok_c: np.ndarray) -> np.ndarray:
        from scipy.ndimage import gaussian_filter

        h, w = dc.shape
        n_ok = int(ok_c.sum())
        if n_ok == 0:
            return np.zeros((h, w), dtype=bool)
        # Tight ~2.5 px local baseline tracks slow sky gradients AND 15-40 px meridian-flipped
        # dust motes, while 1-3 px satellite/plane trails & hot pixels stay in the high-pass residual.
        low = gaussian_filter(dc, sigma=2.5, mode="nearest")
        hf = dc - low
        step = max(1, n_ok // 20000)
        sig_floor = float(np.median(sig_c[ok_c][::step])) * 0.75
        eff_sig = np.maximum(sig_c, sig_floor)
        return ok_c & ((hf > self.kappa * eff_sig) | (hf < -self.kappa_low * eff_sig))

    def add(self, frame: np.ndarray, weight: float) -> float:
        valid = np.isfinite(frame)
        x = np.where(valid, frame, 0.0)
        accept = valid.copy()
        if self.count >= self.warmup:
            with np.errstate(all="ignore"):
                mean = self.sum_wx / self.sum_w
                var = self.sum_wxx / self.sum_w - mean**2
                sigma = np.sqrt(np.maximum(var, 0))
            ok_stats = valid & np.isfinite(mean) & (sigma > 0)
            delta = np.where(ok_stats, x - np.nan_to_num(mean), 0.0)
            if frame.ndim == 3:
                outlier_any = np.zeros(frame.shape[:2], dtype=bool)
                for c in range(frame.shape[2]):
                    outlier_any |= self._hf_outliers(delta[..., c], sigma[..., c], ok_stats[..., c])
                accept &= ~outlier_any[..., None]
            else:
                accept &= ~self._hf_outliers(delta, sigma, ok_stats)
        wmask = np.where(accept, weight, 0.0)
        self.sum_w += wmask
        self.sum_wx += wmask * x
        self.sum_wxx += wmask * x * x
        self.count += 1
        return float(1.0 - accept.sum() / max(valid.sum(), 1))

    def mean(self) -> np.ndarray:
        with np.errstate(all="ignore"):
            m = self.sum_wx / self.sum_w
        m[self.sum_w <= 0] = np.nan
        return m.astype(np.float32)
