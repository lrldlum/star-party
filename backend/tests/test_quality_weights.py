from dataclasses import replace
import math

import numpy as np
import pytest

from app.engine.quality_weights import measure_frame, quality_weight


def _frame(*, sigma_x=1.6, sigma_y=1.6, noise=2.0, flux_scale=1.0):
    rng = np.random.default_rng(12)
    size = (128, 128)
    y, x = np.indices(size)
    frame = 100.0 + noise * rng.standard_normal(size)
    for x0, y0 in [(26, 24), (57, 27), (98, 30), (32, 66), (84, 65), (66, 100)]:
        radius_squared = ((x - x0) / sigma_x) ** 2 + ((y - y0) / sigma_y) ** 2
        amplitude = flux_scale * 2500.0 / (2 * np.pi * sigma_x * sigma_y)
        frame += amplitude * np.exp(-0.5 * radius_squared)
    return frame


def test_sharper_frames_get_more_weight():
    sharp = measure_frame(_frame())
    blurred = measure_frame(_frame(sigma_x=2.6, sigma_y=2.6))
    assert 0 < sharp.fwhm_px < blurred.fwhm_px
    assert quality_weight(sharp, sharp) > quality_weight(blurred, sharp)


def test_less_noisy_frames_get_more_weight():
    quiet = measure_frame(_frame())
    noisy = measure_frame(_frame(noise=6.0))
    assert 0 < quiet.noise < noisy.noise
    assert quality_weight(quiet, quiet) > quality_weight(noisy, quiet)


def test_elongated_and_dim_stars_reduce_weight():
    reference = measure_frame(_frame())
    elongated = measure_frame(_frame(sigma_x=2.56, sigma_y=1.0))
    dim = measure_frame(_frame(flux_scale=0.5))
    assert reference.eccentricity < elongated.eccentricity
    assert 0 < dim.star_flux < reference.star_flux
    assert quality_weight(replace(reference, eccentricity=elongated.eccentricity), reference) < 1
    assert quality_weight(replace(reference, star_flux=dim.star_flux), reference) == pytest.approx(
        dim.star_flux / reference.star_flux
    )


def test_reference_normalization_inverse_variance_and_coverage():
    reference = measure_frame(_frame())
    doubled_noise = replace(reference, noise=2 * reference.noise)
    assert quality_weight(reference, reference) == 1
    assert quality_weight(doubled_noise, reference) == pytest.approx(0.25)
    assert quality_weight(reference, reference, coverage=0.5) == 0.5
    assert quality_weight(reference, reference, coverage=2) == 1
    assert quality_weight(reference, reference, coverage=0) == 0


def test_weights_stay_finite_and_positive_with_missing_or_extreme_metrics():
    reference = measure_frame(_frame())
    flat = measure_frame(np.zeros((32, 32)))
    assert flat.fwhm_px is None
    assert flat.eccentricity is None
    for metrics in (
        reference,
        flat,
        measure_frame(np.full((32, 32), np.nan)),
        replace(reference, noise=1e-300, fwhm_px=1e-300, star_flux=1e300),
    ):
        weight = quality_weight(metrics, reference)
        assert math.isfinite(weight)
        assert weight > 0
        assert quality_weight(metrics, reference, coverage=0) == 0
