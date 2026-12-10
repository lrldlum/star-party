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

from ..gpu import backend_name, run
from ..stars import detect_stars

TILE = 512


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
    finite = np.isfinite(lum)
    if not finite.any():
        detail = {
            "psf": "none", "iterations": iterations, "strength": strength,
            "skipped": True, "reason": "output is not finite", "finite": 0.0,
        }
        return (rgb[..., 0] if mono else rgb), detail
    work = lum if finite.all() else lum.copy()
    if not finite.all():
        work[~finite] = float(np.median(lum[finite]))
    psf, how = estimate_psf(work)
    ring = _ring_mask(work)
    restored = richardson_lucy(work, psf, iterations=iterations, tv=0.004, ring=ring)
    restored = np.where(np.isfinite(restored), restored, work)
    mix = (1.0 - strength) * work + strength * restored
    scale = np.ones(work.shape, np.float32)
    usable = finite & (work > 1e-6) & np.isfinite(mix)
    np.divide(mix, work, out=scale, where=usable)
    scale = np.clip(scale, 0.25, 4.0)
    out = (rgb * scale[..., None]).astype(np.float32)
    missing = ~np.isfinite(rgb).all(axis=2)
    if missing.any():
        out[missing] = np.nan
    finite_frac = float(np.isfinite(out).mean())
    detail = {
        "psf": how, "iterations": iterations, "strength": strength,
        "psf_size": int(psf.shape[0]), "finite": finite_frac,
    }
    if finite_frac < 0.5:
        detail["skipped"] = True
        detail["reason"] = "output is not finite"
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
                    tv: float = 0.004, ring: np.ndarray | None = None,
                    tile: int | None = None) -> np.ndarray:
    image = np.asarray(image, dtype=np.float32)
    finite = np.isfinite(image)
    if not finite.all():
        if not finite.any():
            return np.full(image.shape, np.nan, np.float32)
        filled = image.copy()
        filled[~finite] = float(np.median(image[finite]))
    else:
        filled = image
    if tile is not None or max(filled.shape) > 1600:
        restored = _tiled(filled, psf, iterations, tv, ring, tile=TILE if tile is None else int(tile))
    else:
        # fftconvolve zero-pads, so an unpadded last row collapses to about 0.29x.
        # Tiles already mirror-pad by the PSF radius before they call ``_once``.
        radius = int(np.asarray(psf).shape[0] // 2)
        if radius > 0:
            padded = np.pad(filled, radius, mode="reflect")
            ring_p = None if ring is None else np.pad(ring, radius, mode="reflect")
            restored = _once(padded, psf, iterations, tv, ring_p)
            restored = restored[radius:-radius, radius:-radius]
            restored = _match_outer_edge(restored, filled, floor=0.999)
        else:
            restored = _match_outer_edge(_once(filled, psf, iterations, tv, ring), filled, floor=0.999)
    restored = _suppress_donut(restored, filled, np.asarray(psf, dtype=np.float32))
    if not finite.all():
        restored = np.where(finite, restored, np.nan).astype(np.float32)
    return restored


def _once(image, psf, iterations, tv, ring) -> np.ndarray:
    psf = np.asarray(psf, dtype=np.float32)
    psf = psf / max(float(psf.sum()), 1e-12)
    mirror = psf[::-1, ::-1]

    def cpu():
        return _rl_cpu(image, psf, mirror, iterations, tv, ring)

    def gpu(cp, _nd):
        return _rl_gpu(cp, image, psf, mirror, iterations, tv, ring)

    # Metal's GPU path raises inside every tile and then logs a fallback.
    # Use the CPU unless CUDA is actually the active backend.
    if backend_name() != "cuda":
        est = cpu()
    else:
        est = run("postprocess-deconv", gpu, cpu)
    return _deringe(est, image, ring)


def _rl_cpu(image, psf, mirror, iterations, tv, ring) -> np.ndarray:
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


def _rl_gpu(cp, image, psf, mirror, iterations, tv, ring) -> np.ndarray:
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


def _deringe(est: np.ndarray, image: np.ndarray, ring: np.ndarray | None) -> np.ndarray:
    """Keep the ring around a star from going darker than the original pixel."""
    if ring is None or not np.any(ring):
        return est
    return np.where(ring, np.maximum(est, image), est).astype(np.float32)


def _psf_fwhm(psf: np.ndarray) -> float:
    half = psf.shape[0] // 2
    peak = float(psf[half, half])
    yy, xx = np.ogrid[-half:half + 1, -half:half + 1]
    radius = np.hypot(yy, xx)
    below = radius[psf <= peak * 0.5]
    below = below[below > 0]
    if below.size == 0:
        return 2.0
    return float(2.0 * np.min(below))


def _suppress_donut(est: np.ndarray, image: np.ndarray, psf: np.ndarray) -> np.ndarray:
    """Stop the dark ring and the bright halo just outside a star.

    Within about two FWHM of a bright core, a pixel that fell below the
    original is put back, and nothing is allowed under the local sky minus
    half a sigma. A halo above the original is pulled halfway back.
    """
    from scipy.ndimage import distance_transform_edt

    finite = image[np.isfinite(image)]
    if finite.size < 16:
        return est
    # Faint quartile, so one bright star does not set the sky or the noise.
    faint = finite[finite <= np.percentile(finite, 40)]
    med = float(np.median(faint))
    mad = 1.4826 * float(np.median(np.abs(faint - med))) + 1e-6
    # Core of each star, compared with the peak in its own neighbourhood.
    # A frame-wide percentile marks the wings of a bright star as the core and
    # the r = 5–7 px donut then has distance 0.
    filled_img = np.where(np.isfinite(image), image, med).astype(np.float32)
    local_peak = maximum_filter(filled_img, size=9)
    # Centres, not a fat core. Distance is from the peak, so a 5 px FWHM
    # star's r = 5–7 px wing is inside the clamp. max(2, FWHM) had called
    # that region the core.
    # Per peak, not a fraction of the brightest star. A star at a few percent
    # of the frame maximum was left unclamped and dug a black ring at r = 4–8.
    peaks = (filled_img == local_peak) & (filled_img > med + 8.0 * mad)
    if not np.any(peaks):
        return est
    dist = distance_transform_edt(~peaks).astype(np.float32)
    fwhm = max(_psf_fwhm(psf), 5.0)
    reach = max(14.0, 2.2 * fwhm)
    wing = (dist >= 4.0) & (dist <= reach)
    amp = np.maximum(local_peak - np.float32(med), np.float32(1e-3))
    held = np.where(wing & (est < image), image, est)
    excess = held - image
    held = np.where(wing & (excess > 0), image + 0.5 * excess, held)
    # Half the excess, and never more than 0.4% of the local peak above
    # the original. A +15% wing at r = 11 is what this cap removes.
    held = np.where(wing, np.minimum(held, image + np.float32(0.004) * amp), held)
    # Give the sky back each row's mean so corrected stars do not print a
    # tile-frequency peak. The cores keep the sharpening.
    # The cores are left alone, so the sky has to return the whole row's
    # mean. Otherwise those cores leave a bump at the tile pitch.
    delta = (held - est).mean(axis=1, keepdims=True)
    skyish = image < med + 8.0 * mad
    sky_count = np.maximum(skyish.sum(axis=1, keepdims=True), 1)
    held = np.where(skyish, held - delta * (held.shape[1] / sky_count), held)
    return held.astype(np.float32)


def _fft_same(cp, image, kernel):
    try:
        import cupyx.scipy.signal as signal
        return signal.fftconvolve(image, kernel, mode="same")
    except Exception as exc:
        raise RuntimeError(f"CuPy convolution is not available ({exc})") from exc


def _psf_overlap(psf: np.ndarray) -> int:
    """Overlap of at least three PSF radii plus the kernel support.

    Richardson-Lucy disagrees across a tile edge for about that distance.
    A 32 px linear ramp on a 512 px tile left a grid on 26 MP frames.
    """
    half = psf.shape[0] // 2
    yy, xx = np.ogrid[-half:half + 1, -half:half + 1]
    radius = np.hypot(yy, xx)
    mass = float(psf.sum()) or 1.0
    rms = float(np.sqrt(np.sum(psf * radius ** 2) / mass))
    support = int(psf.shape[0])
    return int(max(support, np.ceil(3.0 * max(rms, 1.0) + support)))


def _raised_cosine(n: int, fade_lo: int, fade_hi: int) -> np.ndarray:
    """Hann window: 0 at an overlapped outer edge, 1 after the fade."""
    window = np.ones(n, np.float32)
    if fade_lo > 1:
        u = np.arange(fade_lo, dtype=np.float32) / float(fade_lo)
        window[:fade_lo] = 0.5 - 0.5 * np.cos(np.pi * u)
    if fade_hi > 1:
        u = np.arange(fade_hi, dtype=np.float32) / float(fade_hi)
        window[-fade_hi:] = 0.5 - 0.5 * np.cos(np.pi * (1.0 - u))
    return window


def _tile_starts(length: int, step: int, tile: int) -> list[int]:
    """Tile origins. The last tile is dropped when the one before it already reaches the edge."""
    starts = [0]
    while True:
        nxt = starts[-1] + step
        if nxt >= length:
            break
        if nxt + step >= length and starts[-1] + tile >= length:
            break
        starts.append(nxt)
    return starts


def _tiled(image, psf, iterations, tv, ring, tile: int = TILE) -> np.ndarray:
    """Overlapping tiles, mirror-padded, blended with a Hann window.

    The PSF and the ring mask are the full-frame ones. Nothing is remeasured
    inside a tile, so neighbouring tiles share the same normalization.
    """
    h, w = image.shape
    psf = np.asarray(psf, dtype=np.float32)
    overlap = _psf_overlap(psf)
    tile = max(int(tile), 2 * overlap + 8)
    overlap = min(overlap, tile // 3)
    step = max(8, tile - 2 * overlap)
    radius = int(psf.shape[0] // 2)
    pad = radius
    acc = np.zeros((h, w), np.float32)
    weight = np.zeros((h, w), np.float32)
    for y0 in _tile_starts(h, step, tile):
        for x0 in _tile_starts(w, step, tile):
            y1 = min(h, y0 + tile)
            x1 = min(w, x0 + tile)
            patch = np.pad(image[y0:y1, x0:x1], pad, mode="reflect")
            ring_p = None
            if ring is not None:
                ring_p = np.pad(ring[y0:y1, x0:x1], pad, mode="reflect")
            restored = _once(patch, psf, iterations, tv, ring_p)
            restored = restored[pad:pad + (y1 - y0), pad:pad + (x1 - x0)]
            nh, nw = y1 - y0, x1 - x0
            fade_y0 = min(overlap if y0 > 0 else 0, nh // 2)
            fade_y1 = min(overlap if y1 < h else 0, nh - fade_y0)
            fade_x0 = min(overlap if x0 > 0 else 0, nw // 2)
            fade_x1 = min(overlap if x1 < w else 0, nw - fade_x0)
            window = _raised_cosine(nh, fade_y0, fade_y1)[:, None] * _raised_cosine(nw, fade_x0, fade_x1)[None, :]
            acc[y0:y1, x0:x1] += restored * window
            weight[y0:y1, x0:x1] += window
    blended = acc / np.maximum(weight, 1e-6)
    return _match_outer_edge(blended, image)


def _match_outer_edge(est: np.ndarray, image: np.ndarray, floor: float = 0.97) -> np.ndarray:
    """Put the outer row and column back on the input's edge ratio.

    Richardson-Lucy leaves them a few percent low (about 0.945 on a real
    frame) even with a mirror pad. The pixel just inside already agrees
    with the field, so scale it by the input's own edge-to-interior ratio.
    """
    out = np.array(est, dtype=np.float32, copy=True)

    def _fix(edge_est, inner_est, edge_in, inner_in):
        if float(np.median(edge_est)) >= floor * float(np.median(inner_est)):
            return edge_est
        ref = np.maximum(inner_in, np.float32(1e-6))
        ratio = np.clip(edge_in / ref, 0.5, 2.0)
        return inner_est * ratio

    out[0] = _fix(est[0], est[3], image[0], image[3])
    out[-1] = _fix(est[-1], est[-4], image[-1], image[-4])
    out[:, 0] = _fix(est[:, 0], est[:, 3], image[:, 0], image[:, 3])
    out[:, -1] = _fix(est[:, -1], est[:, -4], image[:, -1], image[:, -4])
    # The edge median can be fine while the corner pixel is still low. The
    # diagonal neighbour is inside the same hole, so use the edge itself.
    for y in (0, -1):
        edge = out[y, 8:-8]
        level = float(np.median(edge))
        for x in (0, -1):
            if float(out[y, x]) >= floor * max(level, 1e-6):
                continue
            out[y, x] = np.float32(level)
    return out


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
    """Ring around a star core, where Richardson-Lucy digs a dark well.

    The cut is 4.5 sigma, not 6, so a mid-bright star is included and not only
    the saturated cores. The inner kernel is 5 px and the outer is 15 px
    (they were 3 and 9). That wider ring is the 5–12 px donut left on real
    stars. The core itself stays out of the mask, so the peak can still sharpen.
    """
    finite = lum[np.isfinite(lum)]
    if finite.size < 16:
        return np.zeros(lum.shape, dtype=bool)
    med = float(np.median(finite))
    mad = float(np.median(np.abs(finite - med))) * 1.4826 + 1e-6
    core = lum > med + 4.5 * mad
    if not core.any():
        return np.zeros(lum.shape, dtype=bool)
    inner = maximum_filter(core, size=5)
    wide = maximum_filter(core, size=15)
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
