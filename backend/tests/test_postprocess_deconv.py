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


def _tile_frequency_ratio(residual: np.ndarray, period: int) -> float:
    """Height of the FFT bin at the tile pitch, relative to the neighbouring bins.

    A seam grid piles energy into that one frequency. A smooth residual does not.
    """
    column = residual.mean(axis=0)
    column = column - column.mean()
    spectrum = np.abs(np.fft.rfft(column))
    bin_index = max(1, int(round(residual.shape[1] / period)))
    neighbours = np.concatenate([
        spectrum[max(1, bin_index - 4):bin_index],
        spectrum[bin_index + 1:bin_index + 5],
    ])
    return float(spectrum[bin_index] / max(float(np.median(neighbours)), 1e-8))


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
    ratio = _tile_frequency_ratio(out - image, step)
    assert ratio < 1.15


def test_too_few_stars_uses_a_moffat():
    lum = np.full((40, 40), 3.0, np.float32)
    _psf, how = estimate_psf(lum)
    assert how == "moffat"
