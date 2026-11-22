"""AI Enhance v1 (plans/ai_enhance_plan.md): a fixed, deterministic, CLASSICAL chain on a COPY of the linear master.

  1 background / vignetting model (the Live view's radial + residual-grid sky model, measured on a block-averaged copy)
  2 background neutralization + average-star white balance (no catalog PCC: Gaia is non-commercial)
  3 luminance Richardson-Lucy deconvolution with a Moffat PSF from the image's own stars (damped, deringed, SNR-masked)
  4a unlinked STF stretch (the Live view look)  4b star reduction: masked morphological erosion (stars shrink, never removed)
  5 final tone: sky back to 0.20 in R, G and B, highlight shoulder, +15 % saturation above the sky

Only numpy / scipy / sep (already shipped). No neural networks, no external services. Every long loop calls
``preempt.check()`` so a waiting light stops the run within one chunk. Parameters and per-step timings go in the report.
The input array is never modified."""
from __future__ import annotations

import os
import time

import numpy as np
from scipy import ndimage
from scipy.signal import fftconvolve

from . import preempt
from .auto import shoulder
from .stars import detect_stars
from .stretch import _median_madn, _sample, background_model, color_calibrate, mtf, neutralize_background

PREVIEW_EDGE = 1200
SKY_TARGET = 0.20


def _block(a: np.ndarray, f: int) -> np.ndarray:
    if f <= 1:
        return np.asarray(a, np.float32)
    h, w = (a.shape[0] // f) * f, (a.shape[1] // f) * f
    return np.asarray(a[:h, :w], np.float32).reshape(h // f, f, w // f, f, *a.shape[2:]).mean(axis=(1, 3), dtype=np.float32)


def _upsample(model: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    H, W = shape
    big = ndimage.zoom(model.astype(np.float32), (H / model.shape[0], W / model.shape[1]), order=1)[:H, :W]
    if big.shape != (H, W):
        big = np.pad(big, ((0, H - big.shape[0]), (0, W - big.shape[1])), mode="edge")
    return big


def _tile_spread(plane: np.ndarray, n: int = 8) -> float:
    """P95 - P5 of 8x8 tile sky medians (flatness metric)."""
    H, W = plane.shape
    meds = [float(np.nanmedian(plane[i * H // n:(i + 1) * H // n, j * W // n:(j + 1) * W // n][::4, ::4]))
            for i in range(n) for j in range(n)]
    return float(np.percentile(meds, 95) - np.percentile(meds, 5))


def moffat_psf(fwhm: float, beta: float = 3.5) -> np.ndarray:
    alpha = fwhm / (2 * np.sqrt(2 ** (1 / beta) - 1))
    r = int(np.ceil(3 * fwhm)) | 1
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1].astype(np.float32)
    k = (1 + (xx ** 2 + yy ** 2) / alpha ** 2) ** (-beta)
    return (k / k.sum()).astype(np.float32)


def _median_fwhm(lum: np.ndarray) -> tuple[float, int]:
    st = detect_stars(lum, thresh=8.0, max_stars=400)
    if len(st) < 20:
        return 0.0, len(st)
    good = (st.ecc < 0.5) & np.isfinite(st.fwhm) & (st.fwhm > 0.8)
    if good.sum() < 20:
        return 0.0, int(good.sum())
    return float(np.median(st.fwhm[good])), int(good.sum())


def _conv(img: np.ndarray, k: np.ndarray, out: np.ndarray | None = None, band: int = 512) -> np.ndarray:
    """'same' convolution in row bands (bounded memory at 26 MP; a preemption point per band)."""
    H = img.shape[0]
    r = k.shape[0] // 2
    out = np.empty_like(img) if out is None else out
    for y0 in range(0, H, band):
        preempt.check()
        y1 = min(H, y0 + band)
        a, b = max(0, y0 - r), min(H, y1 + r)
        res = fftconvolve(img[a:b], k, mode="same")
        out[y0:y1] = res[y0 - a:y0 - a + (y1 - y0)]
    return out


def richardson_lucy(lum: np.ndarray, psf: np.ndarray, iterations: int, noise: float, sky: float) -> np.ndarray:
    """Damped RL on luminance: per-iteration update ratio clamped to +-10 % (core deringing), result kept >= 0.9x the
    original (no dark halos), applied only where SNR > 5 (background untouched)."""
    eps = 1e-7
    flip = psf[::-1, ::-1]
    est = lum.copy()
    conv = np.empty_like(lum)
    upd = np.empty_like(lum)
    for _ in range(iterations):
        preempt.check()
        _conv(est, psf, conv)
        np.maximum(conv, eps, out=conv)
        np.divide(lum, conv, out=conv)
        _conv(conv, flip, upd)
        np.clip(upd, 0.9, 1.1, out=upd)
        est *= upd
    del conv, upd
    np.maximum(est, 0.9 * lum, out=est)
    # never dig below the sky floor (dark pits / panda eyes around stars on a stretched background)
    np.maximum(est, np.minimum(lum, sky + 3.0 * noise), out=est)
    snr = ndimage.gaussian_filter((lum - sky) / max(noise, 1e-9), 2.0)
    w = np.clip((snr - 5.0) / 5.0, 0, 1).astype(np.float32)
    return lum + w * (est - lum)


def enhance(image: np.ndarray, size: str = "preview", star_amount: float = 0.5, inplace: bool = False) -> tuple[np.ndarray, dict]:
    """Returns (display float32 HxWx3 in [0, 1], report). ``size`` "preview" block-averages to ~1200 px first.
    ``inplace=True`` (full size, float32 HxWx3 input that the caller owns) works in the caller's buffer to save 313 MB."""
    t_all = time.perf_counter()
    timings: dict[str, float] = {}
    report: dict = {"version": 1, "size": size, "steps": {}, "license": "own classical code; numpy/scipy (BSD), sep (LGPL, unmodified)"}

    def lap(name, t0):
        timings[name] = round(time.perf_counter() - t0, 3)
        if os.environ.get("ENHANCE_TRACE"):
            import resource
            print("enhance", name, timings[name], "s, peak rss MB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, flush=True)

    t0 = time.perf_counter()
    src = np.asarray(image)
    if size == "preview":
        f = max(1, max(src.shape[0], src.shape[1]) // PREVIEW_EDGE)
        data = _block(src, f) if f > 1 else np.array(src, dtype=np.float32, copy=True)  # never write into the master
    elif inplace and src.dtype == np.float32 and src.ndim == 3 and src.shape[2] == 3 and src.flags.writeable:
        data = src
    else:
        data = np.array(src, dtype=np.float32, copy=True)
    rgb = np.repeat(data[..., None], 3, axis=2) if data.ndim == 2 else (data if data.shape[2] == 3 else data[..., :3].copy())
    del data
    H, W = rgb.shape[:2]
    finite = np.isfinite(rgb).all(axis=2)
    for c in range(3):
        p = rgb[..., c]
        p[~finite] = float(np.median(p[finite])) if finite.any() else 0.0
    lap("load", t0)
    report["shape"] = [H, W]

    # 1 background (measured at ~1200 px whatever the size, so preview and full match)
    t0 = time.perf_counter()
    fb = max(1, max(H, W) // PREVIEW_EDGE)
    lum0 = rgb.mean(axis=2)
    spread_before = _tile_spread(_block(lum0, fb))
    bg_mode = "radial+grid"
    for c in range(3):
        preempt.check()
        small = _block(rgb[..., c], fb)
        model = background_model(small)
        med = float(np.median(model))
        for shrink in (1.0, 0.9, 0.81, 0.73):
            corrected_small = small - shrink * model + shrink * med
            if np.mean(corrected_small <= 0) <= 0.005:
                break
        if shrink < 1.0:
            bg_mode = f"radial+grid x{shrink}"
        rgb[..., c] -= shrink * (_upsample(model, (H, W)) - med)
    lum1 = rgb.mean(axis=2)
    spread_after = _tile_spread(_block(lum1, fb))
    report["steps"]["background"] = {"mode": bg_mode, "tile_spread_before": spread_before, "tile_spread_after": spread_after}
    lap("background", t0)

    # normalize (common black/white for all channels, keeps color), then 2 neutralize + white balance
    t0 = time.perf_counter()
    v = _sample(rgb)
    lo, hi = float(np.percentile(v, 0.01)), float(np.percentile(v, 99.995))
    rgb -= lo
    rgb /= max(hi - lo, 1e-12)
    np.clip(rgb, 0, 1, out=rgb)
    # sky + white balance measured on the ~1200 px copy, applied in place (no full-size copies)
    small = _block(rgb, fb)
    _, sky, _ = neutralize_background(small)
    _, gains, source = color_calibrate(neutralize_background(small)[0], method="stars")
    del small
    target_sky = float(np.mean(sky))
    for c in range(3):
        x = rgb[..., c]
        x -= sky[c]
        x *= gains[c]
        x += target_sky
    peak = float(np.percentile(_sample(rgb), 99.999))
    if peak > 1:
        rgb -= target_sky
        rgb /= peak
        rgb += target_sky
    np.clip(rgb, 0, 1, out=rgb)
    if any(g < 0.33 or g > 3 for g in gains):
        report["steps"]["color_flag"] = "gains outside 0.33-3"
    report["steps"]["color"] = {"gains": gains, "source": source}
    lap("color", t0)

    # 3 deconvolution on luminance
    t0 = time.perf_counter()
    lum = rgb.mean(axis=2).astype(np.float32)
    fwhm, nstars = _median_fwhm(lum)
    dec = {"stars": nstars, "fwhm_before": fwhm}
    if fwhm >= 1.2 and nstars >= 20:
        sky_l, madn = _median_madn(lum)
        iters = 6 if size == "preview" else 12
        ld = richardson_lucy(lum, moffat_psf(fwhm), iters, madn, sky_l)
        ratio = ld
        ratio /= np.maximum(lum, 1e-7)
        np.clip(ratio, 0, 1.5, out=ratio)
        rgb *= ratio[..., None]
        np.clip(rgb, 0, 1, out=rgb)
        dec.update(applied=True, iterations=iters, psf="moffat beta 3.5", fwhm_after=_median_fwhm(rgb.mean(axis=2))[0])
        del ratio, ld
    else:
        dec.update(applied=False, reason="too few stars or PSF under 1.2 px")
    report["steps"]["deconvolution"] = dec
    del lum
    lap("deconvolution", t0)

    # 4a unlinked STF (Live view look), measured at ~1200 px
    t0 = time.perf_counter()
    for c in range(3):
        preempt.check()
        # black point from the noise of the pixels actually shown (full res is noisier per pixel than the
        # block-averaged copy; measuring there would clip the sky noise to black)
        med, madn = _median_madn(rgb[..., c])
        c0 = float(np.clip(med - 2.8 * madn, 0, med)) if madn > 0 else 0.0
        bg = (med - c0) / max(1 - c0, 1e-9)
        m = float(mtf(0.25, bg)) if 0 < bg < 1 else 0.5
        x = rgb[..., c]
        x -= c0
        x /= max(1 - c0, 1e-9)
        np.clip(x, 0, 1, out=x)
        rgb[..., c] = mtf(m, x)
    lap("stretch", t0)

    # 4b star reduction: masked grey erosion, stars shrink (never removed); extended objects excluded
    t0 = time.perf_counter()
    lum = rgb.mean(axis=2).astype(np.float32)
    st = detect_stars(lum, thresh=6.0, max_stars=3000 if size == "full" else 600)
    red = {"stars": len(st), "amount": star_amount}
    if len(st) >= 20:
        fw = float(np.median(st.fwhm[np.isfinite(st.fwhm)])) if len(st) else 2.0
        mask = np.zeros((H, W), np.float32)
        rad = max(2, int(round(1.5 * fw)))
        for x, y in st.xy():
            xi, yi = int(round(x)), int(round(y))
            mask[max(0, yi - rad):yi + rad + 1, max(0, xi - rad):xi + rad + 1] = 1.0
        # object mask: heavily smoothed luminance well above the sky is a galaxy/nebula, not a star
        sm = ndimage.gaussian_filter(_block(lum, fb), max(2.0, 0.015 * min(lum.shape) / fb))
        smed, smad = _median_madn(sm)
        obj = _upsample((sm > smed + 3 * smad).astype(np.float32), (H, W)) > 0.5
        mask[obj] = 0.0
        mask = ndimage.gaussian_filter(mask, 1.0)
        r = max(1, int(round(0.35 * fw)))
        yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
        disk = (xx ** 2 + yy ** 2) <= r * r
        a = star_amount * mask
        for c in range(3):
            preempt.check()
            er = ndimage.grey_erosion(rgb[..., c], footprint=disk)
            rgb[..., c] = rgb[..., c] * (1 - a) + er * a
        red.update(fwhm_px=fw, erosion_radius=r, object_fraction=float(obj.mean()))
        del mask, obj, a
    report["steps"]["star_reduction"] = red
    del lum
    lap("star_reduction", t0)

    # 5 final tone: sky to 0.20 in every channel, shoulder, gentle saturation above the sky
    t0 = time.perf_counter()
    for c in range(3):
        med, _ = _median_madn(_block(rgb[..., c], fb))
        if 0 < med < 1:
            m = float(mtf(SKY_TARGET, med))
            rgb[..., c] = mtf(m, rgb[..., c])
    for c in range(3):
        rgb[..., c] = shoulder(rgb[..., c], knee=0.85, ceil=0.985)
    lum = rgb.mean(axis=2)
    sat = np.clip((lum - SKY_TARGET) / 0.1, 0, 1)
    sat *= 0.15
    for c in range(3):
        x = rgb[..., c]
        x -= lum
        x *= 1 + sat
        x += lum
    np.clip(rgb, 0, 1, out=rgb)
    del lum, sat
    lap("tone", t0)
    rgb[~finite] = 0.0  # registration edges: black, like the Live view
    sky_final = [float(np.median(_block(rgb[..., c], fb)[_block(finite.astype(np.float32), fb) > 0.99])) for c in range(3)]
    report["metrics"] = {
        "sky_final_rgb": sky_final,
        "sky_balance_pct": 100 * (max(sky_final) - min(sky_final)) / max(np.mean(sky_final), 1e-9),
        "clipped_pct": float(100 * np.mean(rgb >= 0.999)),
        "black_pct": float(100 * np.mean(rgb[finite] <= 0.001)),
        "flatness_gain": (spread_before / spread_after) if spread_after > 0 else None,
    }
    timings["total"] = round(time.perf_counter() - t_all, 3)
    report["timings_s"] = timings
    return rgb, report
