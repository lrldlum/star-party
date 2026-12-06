"""Luminance Richardson-Lucy deconvolution.

The PSF is the median of unsaturated star cutouts, or a Moffat profile when
there are not enough stars. A few iterations run on the luminance only, with a
little total-variation damping and a ring around each star blended back toward
the original so dark rings do not form. Colour ratios are put back afterwards.

Large frames are split into overlapping tiles so a 26 MP image stays inside a
6 GB GPU. ``gpu.run`` uses CuPy when CUDA is the active backend and NumPy
otherwise. Nothing here comes from BlurXTerminator or any other commercial tool.
"""

from __future__ import annotations

import numpy as np
from scipy.ndimage import maximum_filter
from scipy.signal import fftconvolve

from ..gpu import run
from ..stars import detect_stars

TILE = 512
OVERLAP = 32


def deconvolve(image: np.ndarray, step: dict | None = None, context: dict | None = None):
    del context
    step = step or {}
    strength = float(step.get("strength", 0.6))
    iterations = int(step.get("iterations", 6))
    rgb = _as_rgb(image)
    mono = np.asarray(image).ndim == 2
    if strength <= 0 or iterations < 1:
        return (rgb[..., 0] if mono else rgb), {"skipped": True}
    lum = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]).astype(np.float32)
    psf, how = estimate_psf(lum)
    ring = _ring_mask(lum)
    restored = richardson_lucy(lum, psf, iterations=iterations, tv=0.004, ring=ring)
    mix = (1.0 - strength) * lum + strength * restored
    scale = mix / np.maximum(lum, 1e-6)
    scale = np.clip(scale, 0.25, 4.0).astype(np.float32)
    out = (rgb * scale[..., None]).astype(np.float32)
    detail = {"psf": how, "iterations": iterations, "strength": strength, "psf_size": int(psf.shape[0])}
    if mono:
        return out[..., 0], detail
    return out, detail


def estimate_psf(lum: np.ndarray, size: int = 15) -> tuple[np.ndarray, str]:
    half = size // 2
    h, w = lum.shape
    try:
        stars = detect_stars(np.ascontiguousarray(lum, dtype=np.float32), max_stars=50)
    except Exception:
        stars = None
    cuts = []
    if stars is not None and len(stars):
        ceiling = float(np.nanpercentile(lum, 99.8))
        for x, y in zip(stars.x, stars.y):
            xi, yi = int(round(float(x))), int(round(float(y)))
            if xi < half + 1 or yi < half + 1 or xi >= w - half - 1 or yi >= h - half - 1:
                continue
            patch = lum[yi - half:yi + half + 1, xi - half:xi + half + 1]
            if patch.shape != (size, size):
                continue
            peak = float(np.max(patch))
            if peak >= 0.98 * max(ceiling, 1e-6) and float(np.mean(patch > 0.92 * peak)) > 0.2:
                continue
            sky = float(np.median(patch))
            norm = np.clip(patch - sky, 0, None)
            total = float(norm.sum())
            if total <= 0:
                continue
            cuts.append(norm / total)
            if len(cuts) >= 24:
                break
    if len(cuts) >= 4:
        psf = np.median(np.stack(cuts), axis=0)
        psf = np.clip(psf, 0, None)
        total = float(psf.sum())
        if total > 0:
            return (psf / total).astype(np.float32), "median-cutout"
    return _moffat(size), "moffat"


def richardson_lucy(image: np.ndarray, psf: np.ndarray, *, iterations: int = 6,
                    tv: float = 0.004, ring: np.ndarray | None = None) -> np.ndarray:
    image = np.asarray(image, dtype=np.float32)
    if max(image.shape) > 1600:
        return _tiled(image, psf, iterations, tv, ring)
    return _once(image, psf, iterations, tv, ring)


def _once(image, psf, iterations, tv, ring) -> np.ndarray:
    psf = np.asarray(psf, dtype=np.float32)
    psf = psf / max(float(psf.sum()), 1e-12)
    mirror = psf[::-1, ::-1]

    def cpu():
        est = np.clip(image, 0, None).astype(np.float32)
        for _ in range(iterations):
            conv = fftconvolve(est, psf, mode="same")
            ratio = image / np.maximum(conv, 1e-6)
            corr = fftconvolve(ratio, mirror, mode="same")
            est = np.clip(est * corr, 0, None).astype(np.float32)
            if tv > 0:
                est = _tv_step(est, tv)
            if ring is not None:
                est = np.where(ring, 0.55 * image + 0.45 * est, est).astype(np.float32)
        return est

    def gpu(cp, _nd):
        est = cp.clip(cp.asarray(image), 0, None).astype(cp.float32)
        k = cp.asarray(psf)
        km = cp.asarray(mirror)
        ring_g = None if ring is None else cp.asarray(ring)
        src = cp.asarray(image)
        for _ in range(iterations):
            conv = _fft_same(cp, est, k)
            ratio = src / cp.maximum(conv, cp.float32(1e-6))
            corr = _fft_same(cp, ratio, km)
            est = cp.clip(est * corr, 0, None).astype(cp.float32)
            if tv > 0:
                est = cp.asarray(_tv_step(cp.asnumpy(est), tv))
            if ring_g is not None:
                est = cp.where(ring_g, cp.float32(0.55) * src + cp.float32(0.45) * est, est)
        return cp.asnumpy(est)

    return run("postprocess-deconv", gpu, cpu)


def _fft_same(cp, image, kernel):
    try:
        import cupyx.scipy.signal as signal
        return signal.fftconvolve(image, kernel, mode="same")
    except Exception as exc:
        raise RuntimeError(f"CuPy convolution is not available ({exc})") from exc


def _tiled(image, psf, iterations, tv, ring) -> np.ndarray:
    h, w = image.shape
    acc = np.zeros((h, w), np.float32)
    weight = np.zeros((h, w), np.float32)
    step = TILE - 2 * OVERLAP
    for y0 in range(0, h, step):
        for x0 in range(0, w, step):
            y1 = min(h, y0 + TILE)
            x1 = min(w, x0 + TILE)
            patch = image[y0:y1, x0:x1]
            ring_p = None if ring is None else ring[y0:y1, x0:x1]
            restored = _once(patch, psf, iterations, tv, ring_p)
            wy = np.ones(y1 - y0, np.float32)
            wx = np.ones(x1 - x0, np.float32)
            fade = min(OVERLAP, wy.size // 3 or 1)
            if y0 > 0:
                wy[:fade] *= np.linspace(0, 1, fade, dtype=np.float32)
            if y1 < h:
                wy[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
            if x0 > 0:
                wx[:fade] *= np.linspace(0, 1, fade, dtype=np.float32)
            if x1 < w:
                wx[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
            window = wy[:, None] * wx[None, :]
            acc[y0:y1, x0:x1] += restored * window
            weight[y0:y1, x0:x1] += window
    return acc / np.maximum(weight, 1e-6)


def _tv_step(image: np.ndarray, lam: float) -> np.ndarray:
    gx = np.zeros_like(image)
    gy = np.zeros_like(image)
    gx[:, 1:] = image[:, 1:] - image[:, :-1]
    gy[1:, :] = image[1:, :] - image[:-1, :]
    mag = np.sqrt(gx * gx + gy * gy) + 1e-4
    div = np.zeros_like(image)
    nx = gx / mag
    ny = gy / mag
    div[:, 1:] += nx[:, 1:] - nx[:, :-1]
    div[1:, :] += ny[1:, :] - ny[:-1, :]
    return np.clip(image - np.float32(lam) * div, 0, None).astype(np.float32)


def _ring_mask(lum: np.ndarray) -> np.ndarray:
    finite = lum[np.isfinite(lum)]
    if finite.size < 16:
        return np.zeros(lum.shape, dtype=bool)
    med = float(np.median(finite))
    mad = float(np.median(np.abs(finite - med))) * 1.4826 + 1e-6
    core = lum > med + 6.0 * mad
    if not core.any():
        return np.zeros(lum.shape, dtype=bool)
    inner = maximum_filter(core, size=3)
    wide = maximum_filter(core, size=9)
    return wide & ~inner


def _moffat(size: int, alpha: float = 1.6, beta: float = 2.5) -> np.ndarray:
    c = size // 2
    yy, xx = np.mgrid[-c:c + 1, -c:c + 1]
    psf = (1.0 + (xx ** 2 + yy ** 2) / (alpha ** 2)) ** (-beta)
    psf = psf / psf.sum()
    return psf.astype(np.float32)


def _as_rgb(src: np.ndarray) -> np.ndarray:
    arr = np.asarray(src)
    if arr.ndim == 2:
        return np.repeat(np.asarray(arr, dtype=np.float32)[..., None], 3, axis=2)
    return np.array(arr[..., :3], dtype=np.float32, copy=True)
