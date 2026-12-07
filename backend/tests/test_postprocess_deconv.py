"""Deconvolution. Fail-before: the stars are blurred. Pass-after: FWHM drops."""

from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter

from app.engine.postprocess.deconv import deconvolve, estimate_psf


def _fwhm(image, x, y, radius=8) -> float:
    patch = image[y - radius:y + radius + 1, x - radius:x + radius + 1].astype(np.float64)
    patch = np.clip(patch - np.median(patch), 0, None)
    yy, xx = np.mgrid[-radius:radius + 1, -radius:radius + 1]
    weight = patch
    total = float(weight.sum())
    sigma = np.sqrt(float(((xx ** 2 + yy ** 2) * weight).sum()) / total / 2.0)
    return 2.3548 * sigma


def _blurred_field():
    h, w = 96, 112
    yy, xx = np.mgrid[0:h, 0:w]
    sharp = np.zeros((h, w), np.float32)
    spots = [(28, 30), (48, 36), (70, 44), (34, 62), (60, 74), (82, 58), (46, 22), (74, 80)]
    for x, y in spots:
        sharp += 800.0 * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * 1.1 ** 2))
    blurred = gaussian_filter(sharp, 1.7).astype(np.float32)
    rng = np.random.default_rng(4)
    blurred = blurred + rng.normal(0, 0.4, blurred.shape).astype(np.float32)
    # A red cast so the colour ratio is something we can check.
    rgb = np.stack([blurred * 1.4, blurred * 0.7, blurred * 0.5], axis=-1).astype(np.float32)
    return rgb, spots


def test_fwhm_drops_and_colour_stays_and_input_is_unchanged():
    image, spots = _blurred_field()
    original = image.copy()
    lum = image.mean(axis=2)
    x, y = spots[0]
    before = _fwhm(lum, x, y)
    assert before > 3.0  # the blur is present
    out, report = deconvolve(image, {"enabled": True, "strength": 1.0, "iterations": 8})
    after_lum = (0.2126 * out[..., 0] + 0.7152 * out[..., 1] + 0.0722 * out[..., 2])
    after = _fwhm(after_lum, x, y)
    assert report["psf"] == "median-cutout"
    assert after < before * 0.85
    assert np.array_equal(image, original)
    # Luminance only: the star stays redder in R than in G.
    assert float(out[y, x, 0]) > float(out[y, x, 1]) * 1.4


def _line_frequency_ratio(line: np.ndarray, period: int) -> float:
    """Height of the FFT bin at the tile pitch, relative to the neighbouring bins."""
    line = np.asarray(line, dtype=np.float64)
    line = line - line.mean()
    spectrum = np.abs(np.fft.rfft(line))
    bin_index = max(1, int(round(line.size / period)))
    if bin_index >= spectrum.size:
        return 0.0
    neighbours = np.concatenate([
        spectrum[max(1, bin_index - 4):bin_index],
        spectrum[bin_index + 1:bin_index + 5],
    ])
    return float(spectrum[bin_index] / max(float(np.median(neighbours)), 1e-8))


def _tile_frequency_ratio(residual: np.ndarray, period: int) -> float:
    """Column-mean seam energy. A seam grid piles energy into that one frequency."""
    return _line_frequency_ratio(residual.mean(axis=0), period)


def test_tiled_deconvolution_does_not_print_a_grid():
    """Fail-before: the tile pitch is a peak in the residual's FFT (about 1.4x its neighbours
    with a 32 px linear ramp). Pass-after: that bin is no taller than the neighbours.
    """
    from app.engine.postprocess.deconv import _moffat, _psf_overlap, richardson_lucy

    size = 256
    yy, xx = np.mgrid[0:size, 0:size]
    image = (25.0 + 40.0 * (xx / size) + 12.0 * (yy / size)).astype(np.float32)
    rng = np.random.default_rng(1)
    for _ in range(10):
        x = int(rng.integers(24, size - 24))
        y = int(rng.integers(24, size - 24))
        image += 220.0 * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * 1.3 ** 2))
    psf = _moffat(15, alpha=1.6, beta=2.4)
    tile = 128
    out = richardson_lucy(image, psf, iterations=6, tv=0.002, tile=tile)
    overlap = min(_psf_overlap(psf), tile // 3)
    step = max(8, tile - 2 * overlap)
    residual = out - image
    assert _tile_frequency_ratio(residual, step) < 1.15
    assert _line_frequency_ratio(residual.mean(axis=1), step) < 1.15


def test_a_nan_border_stays_nan_and_does_not_blank_the_frame():
    """Fail-before: one NaN in the FFT makes an untiled frame entirely NaN.
    Pass-after: the border stays missing and the interior is finite.
    """
    image, _spots = _blurred_field()
    image = image.copy()
    image[:6, :, :] = np.nan
    image[-6:, :, :] = np.nan
    image[:, :4, :] = np.nan
    out, report = deconvolve(image, {"enabled": True, "strength": 0.6, "iterations": 4})
    assert np.isnan(out[:6]).all()
    assert np.isnan(out[:, :4]).all()
    assert np.isfinite(out[12:-12, 10:-10]).all()
    assert report.get("reason") != "output is not finite"


def test_one_nan_pixel_does_not_spread():
    image, _spots = _blurred_field()
    image = image.copy()
    image[40, 50, :] = np.nan
    out, report = deconvolve(image, {"enabled": True, "strength": 0.6, "iterations": 4})
    assert np.isnan(out[40, 50]).all()
    assert float(np.isfinite(out).mean()) > 0.99
    assert report.get("skipped") is not True


def test_rings_around_mid_bright_stars_are_not_dug_out():
    image, spots = _blurred_field()
    lum = (0.2126 * image[..., 0] + 0.7152 * image[..., 1] + 0.0722 * image[..., 2])
    out, _report = deconvolve(image, {"enabled": True, "strength": 1.0, "iterations": 8})
    out_lum = (0.2126 * out[..., 0] + 0.7152 * out[..., 1] + 0.0722 * out[..., 2])
    from app.engine.postprocess.deconv import _ring_mask
    ring = _ring_mask(lum)
    assert int(ring.sum()) > 20
    # The ring may stay put. It must not go dark.
    assert float(np.median(out_lum[ring] - lum[ring])) >= -1.0


def test_every_step_on_a_medium_frame_is_sane_and_degenerate_is_not_ok():
    from app.engine.postprocess.runner import run_chain
    from app.engine.postprocess.settings import defaults

    rng = np.random.default_rng(7)
    h, w = 700, 900
    yy, xx = np.mgrid[0:h, 0:w]
    plane = 70.0 + 25.0 * (xx / w) + 8.0 * (yy / h)
    plane = plane + rng.normal(0, 0.6, (h, w))
    for x, y, amp in ((120, 90, 700), (400, 300, 500), (640, 520, 900), (200, 480, 400)):
        plane = plane + amp * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * 1.4 ** 2))
    image = np.stack([plane * 1.3, plane, plane * 0.8], axis=-1).astype(np.float32)
    settings = defaults()
    for step in settings["steps"].values():
        step["enabled"] = True
    out, report = run_chain(image, settings)
    assert report["ok"] is True
    assert float(np.isfinite(out).mean()) > 0.99
    assert float(np.std(out)) > 0.01
    assert float(np.nanmax(out)) > float(np.nanmedian(out)) + 0.05

    blank = np.full((48, 48, 3), np.nan, np.float32)
    _bad, failed = run_chain(blank, {"steps": {"deconv": {"enabled": True, "strength": 0.6, "iterations": 2}}})
    assert failed["ok"] is False


def test_the_last_row_is_not_collapsed_by_the_fft():
    """Fail-before: zero padding in the convolution dropped the last row to about 0.29x.
    Pass-after: a mirror pad keeps that row with the rest of a flat field.
    """
    from app.engine.postprocess.deconv import _moffat, richardson_lucy

    image = np.full((80, 96), 40.0, np.float32)
    out = richardson_lucy(image, _moffat(15), iterations=4, tv=0.0)
    mid = float(np.median(out[20:60, 20:70]))
    assert float(out[-1].mean()) > 0.8 * mid
    assert float(out[:, -1].mean()) > 0.8 * mid


def test_tiled_edge_stays_with_the_interior():
    """The outer row and column of a tiled frame used to sit at about 0.945."""
    from app.engine.postprocess.deconv import _moffat, richardson_lucy

    image = np.full((400, 520), 50.0, np.float32)
    out = richardson_lucy(image, _moffat(15), iterations=4, tv=0.0, tile=128)
    mid = float(np.median(out[60:-60, 60:-60]))
    assert float(out[0].mean()) > 0.98 * mid
    assert float(out[-1].mean()) > 0.98 * mid
    assert float(out[:, 0].mean()) > 0.98 * mid
    assert float(out[:, -1].mean()) > 0.98 * mid


def test_a_star_does_not_grow_a_dark_ring():
    """A 5 px FWHM star on a real-like sky. r = 4–8 must stay within 0.0045 of the peak.

    The old wing started past max(2, FWHM), so r = 5–7 was treated as core and
    dug a black moat. The bright side at r = 11 was about +15% of the wing.
    """
    from app.engine.postprocess.deconv import _moffat, richardson_lucy

    h = w = 128
    yy, xx = np.mgrid[0:h, 0:w]
    sky = 4000.0
    # sigma = FWHM / 2.355 ≈ 2.12 for a 5 px FWHM Gaussian.
    sigma = 5.0 / 2.3548
    star = 8000.0 * np.exp(-((xx - 64) ** 2 + (yy - 64) ** 2) / (2 * sigma ** 2))
    rng = np.random.default_rng(11)
    image = (sky + star + rng.normal(0, 12.0, (h, w))).astype(np.float32)
    out = richardson_lucy(image, _moffat(15), iterations=6, tv=0.002)
    peak = float(np.median(image[62:67, 62:67]) - sky)
    assert peak > 1000
    rr = np.hypot(yy - 64, xx - 64)
    low = 0.0
    high = 0.0
    for radius in range(4, 12):
        ring = (rr >= radius - 0.5) & (rr < radius + 0.5)
        level = float(np.median(out[ring] - image[ring])) / peak
        low = min(low, level)
        high = max(high, level)
    assert low > -0.0045
    assert high < 0.0045


def test_a_mid_bright_star_does_not_grow_a_dark_ring():
    """A star at about 3% of the frame maximum.

    Fail-before: peaks had to clear 0.25×(frame max − median), so this star was
    not clamped and r = 4–8 went to about −0.03 to −0.06 of its peak.
    Pass-after: a peak above median + 8 MAD is a star, and that wing stays
    within 0.01 of the original.
    """
    from app.engine.postprocess.deconv import _moffat, richardson_lucy

    h = w = 160
    yy, xx = np.mgrid[0:h, 0:w]
    sky = 80.0
    sigma = 5.0 / 2.3548
    bright = 20000.0 * np.exp(-((xx - 30) ** 2 + (yy - 30) ** 2) / (2 * sigma ** 2))
    mid_amp = 600.0  # 3% of the bright star that sets the frame maximum
    mid = mid_amp * np.exp(-((xx - 100) ** 2 + (yy - 90) ** 2) / (2 * sigma ** 2))
    rng = np.random.default_rng(4)
    image = (sky + bright + mid + rng.normal(0, 12.0, (h, w))).astype(np.float32)
    assert float(image[90, 100]) < 0.05 * float(image.max())
    out = richardson_lucy(image, _moffat(15), iterations=6, tv=0.002)
    peak = float(np.median(image[88:93, 98:103]) - sky)
    assert peak > 200
    rr = np.hypot(yy - 90, xx - 100)
    worst = 0.0
    for radius in range(4, 9):
        ring = (rr >= radius - 0.5) & (rr < radius + 0.5)
        level = float(np.median(out[ring] - image[ring])) / peak
        worst = min(worst, level)
    assert worst > -0.01


def test_untiled_corner_stays_with_the_interior():
    """The untiled top-left used to sit at about 0.98 of the interior.

    A flat field under a few hundred pixels is already fine. The drop shows up
    once the frame is large enough to still take the untiled path.
    """
    from app.engine.postprocess.deconv import _moffat, _once, richardson_lucy

    h, w = 600, 700
    yy, xx = np.mgrid[0:h, 0:w]
    image = (80.0 + 8.0 * (xx / w)).astype(np.float32)
    image += np.random.default_rng(1).normal(0, 1.0, (h, w)).astype(np.float32)
    psf = _moffat(15)
    radius = int(psf.shape[0] // 2)
    padded = np.pad(image, radius, mode="reflect")
    raw = _once(padded, psf, 10, 0.0, None)[radius:-radius, radius:-radius]
    raw_mid = float(np.median(raw[30:-30, 30:-30]))
    # Fail-before: Richardson-Lucy alone leaves the corner under 0.995.
    assert float(raw[0, 0]) < 0.995 * raw_mid
    out = richardson_lucy(image, psf, iterations=10, tv=0.0)
    mid = float(np.median(out[30:-30, 30:-30]))
    assert float(out[0, 0]) > 0.995 * mid


def test_too_few_stars_uses_a_moffat():
    lum = np.full((40, 40), 3.0, np.float32)
    _psf, how = estimate_psf(lum)
    assert how == "moffat"
