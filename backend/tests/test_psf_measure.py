"""Plan F5 / step 4: measure_psf() star size on synthetic frames with known PSFs (mono and CFA, 2-8 px FWHM, noise,
saturated and blended stars). The real-frame gate against Siril is qa/psf_gate (see PROGRESS.md)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy.special import erf

from app.engine.stars import assess, detect_stars, measure_psf, superpixel, superpixel_to_native


def _render(shape, fwhm, n=220, seed=1, sat=None, ecc_axis=1.0, bg=500.0, noise=6.0, cfa=False, n_saturated=0):
    """Pixel-integrated elliptical-ish Gaussian stars (erf), Poisson-free Gaussian noise."""
    rng = np.random.default_rng(seed)
    h, w = shape
    img = np.full(shape, bg, np.float64)
    sx = fwhm / 2.3548
    sy = sx * ecc_axis
    xs = rng.uniform(30, w - 30, n)
    ys = rng.uniform(30, h - 30, n)
    flux = 10 ** rng.uniform(4.0, 5.2, n)
    flux[:n_saturated] = 4e7
    yy, xx = np.arange(h), np.arange(w)
    for x0, y0, f in zip(xs, ys, flux):
        x_lo, x_hi = int(max(0, x0 - 6 * sx - 2)), int(min(w, x0 + 6 * sx + 3))
        y_lo, y_hi = int(max(0, y0 - 6 * sy - 2)), int(min(h, y0 + 6 * sy + 3))
        px = xx[x_lo:x_hi]
        py = yy[y_lo:y_hi]
        gx = 0.5 * (erf((px + 0.5 - x0) / (math.sqrt(2) * sx)) - erf((px - 0.5 - x0) / (math.sqrt(2) * sx)))
        gy = 0.5 * (erf((py + 0.5 - y0) / (math.sqrt(2) * sy)) - erf((py - 0.5 - y0) / (math.sqrt(2) * sy)))
        img[y_lo:y_hi, x_lo:x_hi] += f * np.outer(gy, gx)
    img += rng.normal(0, noise, shape)
    if cfa:  # an RGGB sensor sees a colour star: R and B cells get less of a neutral-ish star
        gain = np.ones(shape)
        gain[0::2, 0::2] = 0.6
        gain[1::2, 1::2] = 0.8
        img = bg + (img - bg) * gain
    if sat:
        img = np.minimum(img, sat)
    return img.astype(np.float32)


def _expected_native(fwhm):
    """What a native-pixel Gaussian fit sees (Siril on the full-resolution frame): the PSF plus the pixel box."""
    return 2.3548 * math.sqrt((fwhm / 2.3548) ** 2 + 1 / 12)


@pytest.mark.parametrize("fwhm", [2.2, 3.0, 4.5, 6.0, 8.0])
def test_mono_fwhm_matches_truth(fwhm):
    r = measure_psf(_render((1200, 1600), fwhm, seed=int(fwhm * 10)), cfa=False, saturation=65535)
    assert r.n >= 30 and r.factor == 1
    assert r.fwhm_px == pytest.approx(_expected_native(fwhm), rel=0.05)
    assert r.hfr_px == pytest.approx(0.5 * _expected_native(fwhm), rel=0.08)  # Gaussian: half-flux radius = FWHM / 2
    assert r.ecc < 0.3 and r.round_pct > 90


@pytest.mark.parametrize("fwhm", [2.5, 3.0, 4.0, 6.0])
def test_cfa_superpixel_is_corrected_to_native_pixels(fwhm):
    r = measure_psf(_render((1600, 2000), fwhm, seed=int(fwhm * 7), cfa=True), cfa=True, saturation=65535)
    assert r.factor == 2 and r.method == "gauss2d-superpixel"
    assert r.fwhm_px == pytest.approx(_expected_native(fwhm), rel=0.06)
    assert r.fwhm_grid_px * 2 > r.fwhm_px  # the raw superpixel fit is wider: the box correction is applied


def test_saturated_stars_are_left_out():
    clean = measure_psf(_render((1200, 1600), 3.0, seed=5, sat=65535), saturation=65535)
    sat = measure_psf(_render((1200, 1600), 3.0, seed=5, sat=65535, n_saturated=60), saturation=65535)
    assert sat.fwhm_px == pytest.approx(clean.fwhm_px, rel=0.05)


def test_elongated_stars_report_eccentricity():
    r = measure_psf(_render((1200, 1600), 3.0, seed=9, ecc_axis=1.6), saturation=65535)
    assert 0.65 < r.ecc < 0.9 and r.round_pct < 20


def test_no_stars_is_empty_not_an_error():
    r = measure_psf(np.random.default_rng(0).normal(500, 5, (400, 400)).astype(np.float32))
    assert r.n == 0 and r.fwhm_px is None and r.to_dict(2.0)["fwhm_as"] is None


def test_arcsec_and_missing_scale():
    r = measure_psf(_render((1200, 1600), 3.0, seed=11), saturation=65535)
    d = r.to_dict(2.0)
    assert d["fwhm_as"] == pytest.approx(r.fwhm_px * 2.0, abs=0.01) and d["scale_src"] == "header"
    d = r.to_dict(None)
    assert d["fwhm_as"] is None and d["scale_src"] == "none"  # never guessed


def test_superpixel_helpers():
    a = np.arange(16, dtype=np.float32).reshape(4, 4)
    assert superpixel(a).tolist() == [[10.0, 18.0], [42.0, 50.0]]
    assert superpixel_to_native(2.0, 1) == 2.0
    assert superpixel_to_native(1.4, 2) == pytest.approx(2.3548 * math.sqrt((1.4 * 2 / 2.3548) ** 2 - 0.25), rel=1e-6)


def test_old_assess_reads_high_new_does_not():
    """The reason for v2 (plan F5): the old moment-based value overstates small PSFs."""
    img = _render((1200, 1600), 2.6, seed=13, sat=65535, n_saturated=20)
    old = assess(detect_stars(img)).fwhm
    new = measure_psf(img, saturation=65535).fwhm_px
    assert new == pytest.approx(_expected_native(2.6), rel=0.06)
    assert old > new * 1.15
