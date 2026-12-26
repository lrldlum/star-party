from dataclasses import replace
import math

import numpy as np
import pytest

from app.engine.quality_weights import (
    FrameMetrics,
    comparison_fwhm,
    measure_frame,
    native_fwhm_px,
    pixel_scale_arcsec,
    quality_weight,
    quality_weight_breakdown,
)
from app.engine.session import StackSession


# ASI2600-class pixels: 3.76 µm. 250 mm → 3.102″/px, 600 mm → 1.292″/px.
PIXEL_UM = 3.76
SCALE_250 = 206.265 * PIXEL_UM / 250.0
SCALE_600 = 206.265 * PIXEL_UM / 600.0
SEEING_AS = 2.4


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


def test_pixel_scale_from_optics_wcs_and_rig():
    optics = {"header": {"focallen": 250.0, "xpixsz": PIXEL_UM}}
    scale, src = pixel_scale_arcsec(optics)
    assert src == "header optics"
    assert scale == pytest.approx(SCALE_250)

    header_scale, src = pixel_scale_arcsec({"header": {"pixscale": 1.25, "focallen": 600, "xpixsz": PIXEL_UM}})
    assert src == "header" and header_scale == pytest.approx(1.25)

    cd = [[-SCALE_600 / 3600.0, 0.0], [0.0, SCALE_600 / 3600.0]]
    wcs_scale, src = pixel_scale_arcsec({"header": {"wcs": {"cd": cd}, "pixscale": 9.9}})
    assert src == "wcs" and wcs_scale == pytest.approx(SCALE_600, rel=1e-6)

    rig_scale, src = pixel_scale_arcsec({"rig_profile": {"image_scale_arcsec_px": 2.0}})
    assert src == "rig" and rig_scale == pytest.approx(2.0)

    missing, src = pixel_scale_arcsec({"header": {}})
    assert missing is None and src == "none"


def test_arcsecond_weighting_parity_across_short_and_long_focal_lengths():
    """Identical 2.4″ seeing must not punish the 600 mm rig for having more pixels across the star."""
    short = FrameMetrics(2.0, SEEING_AS / SCALE_250, 0.2, 100.0)
    long = FrameMetrics(2.0, SEEING_AS / SCALE_600, 0.2, 100.0)
    assert short.fwhm_px < long.fwhm_px

    pixel_short = quality_weight(short, short)
    pixel_long = quality_weight(long, short)
    assert pixel_long < pixel_short * 0.6

    arcsec_short = quality_weight(short, short, pixel_scale=SCALE_250, reference_scale=SCALE_250)
    arcsec_long = quality_weight(long, short, pixel_scale=SCALE_600, reference_scale=SCALE_250)
    assert arcsec_short == pytest.approx(1.0)
    assert arcsec_long == pytest.approx(arcsec_short, rel=1e-6)

    value, unit = comparison_fwhm(long.fwhm_px, SCALE_600, SCALE_250)
    assert unit == "arcsec" and value == pytest.approx(SEEING_AS)
    fallback, unit = comparison_fwhm(long.fwhm_px, None, SCALE_250)
    assert unit == "mixed" and fallback is None
    both_missing, unit = comparison_fwhm(long.fwhm_px, None, None)
    assert unit == "px" and both_missing == pytest.approx(long.fwhm_px)


def test_weight_breakdown_fields():
    reference = FrameMetrics(2.0, 2.0, 0.1, 80.0)
    noisy = FrameMetrics(4.0, 2.0, 0.1, 80.0)
    parts = quality_weight_breakdown(noisy, reference, coverage=0.5, pixel_scale=SCALE_250, reference_scale=SCALE_250)
    payload = parts.to_dict()
    assert set(payload) >= {"weight", "noise", "sharpness", "overlap", "fwhm_unit", "pixel_scale"}
    assert payload["noise"] == pytest.approx(0.25)
    assert payload["sharpness"] == pytest.approx(1.0)
    assert payload["overlap"] == pytest.approx(0.5)
    assert payload["fwhm_unit"] == "arcsec"
    assert payload["weight"] == pytest.approx(0.125)
    assert quality_weight(noisy, reference, coverage=0.5, pixel_scale=SCALE_250, reference_scale=SCALE_250) == pytest.approx(
        parts.weight
    )


def test_native_fwhm_prefers_psf_and_scales_binned_quality():
    rec = {"psf": {"fwhm_px": 1.7}, "quality": {"fwhm_px": 3.4, "star_count": 20}}
    assert native_fwhm_px(rec, bin_factor=2) == pytest.approx(1.7)
    assert native_fwhm_px({"quality": {"fwhm_px": 1.5}}, bin_factor=2) == pytest.approx(3.0)


def _record(stack, sid, member, *, focallen, fwhm_px, noise=2.0, overlap=1.0):
    with stack._locked():
        stack.m["subs"][sid] = {
            "id": sid, "member": member, "status": "accepted", "rig": f"rig-{sid}",
            "filename": f"{sid}.fits", "channel": "color",
            "header": {"exptime": 60, "focallen": focallen, "xpixsz": PIXEL_UM},
            "weight": 1.0, "noise_ref_units": noise, "overlap": overlap, "star_ratio": 1.0,
            "quality": {"star_count": 24, "fwhm_px": fwhm_px, "eccentricity": 0.2, "noise": noise},
            "psf": {"fwhm_px": fwhm_px, "ecc": 0.2},
        }
        if stack.m["reference"] is None:
            stack.m["reference"] = {"sub": sid, "channel": "color", "shape": [32, 32]}


def test_session_persists_arcsecond_stack_weights_and_contributor_share(tmp_path):
    stack = StackSession.create(tmp_path, live={"write_outputs": False})
    stack.join("amy")
    stack.join("ben")
    _record(stack, "short", "amy", focallen=250.0, fwhm_px=SEEING_AS / SCALE_250)
    _record(stack, "long", "ben", focallen=600.0, fwhm_px=SEEING_AS / SCALE_600)
    stack.refresh_stack_weights()

    short = stack.m["subs"]["short"]
    long = stack.m["subs"]["long"]
    assert short["weight_breakdown"]["fwhm_unit"] == "arcsec"
    assert long["weight_breakdown"]["fwhm_unit"] == "arcsec"
    assert long["weight_breakdown"]["sharpness"] == pytest.approx(short["weight_breakdown"]["sharpness"], rel=1e-5)
    assert short["stack_weight"] == pytest.approx(long["stack_weight"], rel=1e-5)
    assert short["stack_weight_pct"] + long["stack_weight_pct"] == pytest.approx(100.0, abs=0.05)

    contrib = {row["member"]: row for row in stack.contributions()}
    assert contrib["amy"]["stack_weight_pct"] == pytest.approx(50.0, abs=0.2)
    assert contrib["ben"]["stack_weight_pct"] == pytest.approx(50.0, abs=0.2)
    assert contrib["amy"]["weight_breakdown"]["sharpness"] == pytest.approx(1.0, abs=0.05)
    assert contrib["ben"]["subs"][0]["weight_breakdown"]["fwhm_unit"] == "arcsec"
    status = stack.status()
    assert {row["id"] for row in status["stack_weights"]} == {"short", "long"}
    assert all("noise" in row["weight_breakdown"] and "overlap" in row["weight_breakdown"] for row in status["stack_weights"])


def test_session_falls_back_to_pixels_when_scale_is_missing(tmp_path):
    stack = StackSession.create(tmp_path, live={"write_outputs": False})
    stack.join("amy")
    with stack._locked():
        stack.m["subs"]["a"] = {
            "id": "a", "member": "amy", "status": "accepted", "channel": "color",
            "header": {"exptime": 30}, "weight": 1.0, "noise_ref_units": 2.0, "overlap": 1.0,
            "star_ratio": 1.0, "quality": {"star_count": 12, "fwhm_px": 2.0, "eccentricity": 0.2, "noise": 2.0},
        }
        stack.m["reference"] = {"sub": "a", "channel": "color"}
        stack.m["subs"]["b"] = {
            "id": "b", "member": "amy", "status": "accepted", "channel": "color",
            "header": {"exptime": 30}, "weight": 1.0, "noise_ref_units": 2.0, "overlap": 1.0,
            "star_ratio": 1.0, "quality": {"star_count": 12, "fwhm_px": 4.0, "eccentricity": 0.2, "noise": 2.0},
        }
    stack.refresh_stack_weights()
    assert stack.m["subs"]["a"]["weight_breakdown"]["fwhm_unit"] == "px"
    assert stack.m["subs"]["b"]["weight_breakdown"]["sharpness"] == pytest.approx(0.5)


def test_excluded_members_do_not_dilute_displayed_stack_weight_share(tmp_path):
    stack = StackSession.create(tmp_path, live={"write_outputs": False})
    stack.join("amy")
    stack.join("ben")
    _record(stack, "short", "amy", focallen=250.0, fwhm_px=SEEING_AS / SCALE_250)
    _record(stack, "long", "ben", focallen=600.0, fwhm_px=SEEING_AS / SCALE_600)
    stack.set_excluded("ben", True)
    stack.refresh_stack_weights()

    assert stack.m["subs"]["short"]["stack_weight_pct"] == pytest.approx(100.0, abs=0.05)
    assert stack.m["subs"]["long"]["stack_weight_pct"] == pytest.approx(0.0)
    contrib = {row["member"]: row for row in stack.contributions()}
    assert contrib["amy"]["stack_weight_pct"] == pytest.approx(100.0, abs=0.05)
    assert contrib["ben"]["stack_weight_pct"] == pytest.approx(0.0)
    assert contrib["amy"]["stack_weight_pct"] + contrib["ben"]["stack_weight_pct"] == pytest.approx(100.0, abs=0.05)


def test_mixed_pixel_scale_does_not_penalize_long_focal_rig(tmp_path):
    """A missing scale on one frame must not mix arcseconds with raw pixels."""
    stack = StackSession.create(tmp_path, live={"write_outputs": False})
    stack.join("amy")
    stack.join("ben")
    stack.join("cam")
    _record(stack, "short", "amy", focallen=250.0, fwhm_px=SEEING_AS / SCALE_250)
    _record(stack, "long", "ben", focallen=600.0, fwhm_px=SEEING_AS / SCALE_600)
    with stack._locked():
        stack.m["subs"]["bare"] = {
            "id": "bare", "member": "cam", "status": "accepted", "rig": "rig-bare",
            "filename": "bare.fits", "channel": "color",
            "header": {"exptime": 60}, "weight": 1.0, "noise_ref_units": 2.0, "overlap": 1.0,
            "star_ratio": 1.0,
            "quality": {"star_count": 24, "fwhm_px": SEEING_AS / SCALE_600, "eccentricity": 0.2, "noise": 2.0},
            "psf": {"fwhm_px": SEEING_AS / SCALE_600, "ecc": 0.2},
        }
    stack.refresh_stack_weights()

    long = stack.m["subs"]["long"]
    bare = stack.m["subs"]["bare"]
    assert long["weight_breakdown"]["fwhm_unit"] == "arcsec"
    assert long["weight_breakdown"]["sharpness"] == pytest.approx(1.0, abs=0.02)
    assert long["stack_weight"] == pytest.approx(stack.m["subs"]["short"]["stack_weight"], rel=0.05)
    assert bare["weight_breakdown"]["fwhm_unit"] == "mixed"
    assert bare["weight_breakdown"]["sharpness"] == pytest.approx(1.0)
    # Pixel comparison of the long-focal FWHM against the short reference would
    # have dropped sharpness to about 0.42; that mixed-unit penalty must not apply.
    pixel_ratio = (SEEING_AS / SCALE_250) / (SEEING_AS / SCALE_600)
    assert long["weight_breakdown"]["sharpness"] > pixel_ratio + 0.3


def test_missing_header_scale_backfills_from_rig_profile(tmp_path):
    stack = StackSession.create(tmp_path, live={"write_outputs": False})
    stack.join("amy")
    stack.join("ben")
    _record(stack, "short", "amy", focallen=250.0, fwhm_px=SEEING_AS / SCALE_250)
    _record(stack, "long", "ben", focallen=600.0, fwhm_px=SEEING_AS / SCALE_600)
    with stack._locked():
        stack.m["subs"]["long"]["header"] = {"exptime": 60}
        stack.m["subs"]["long"]["rig_profile"] = {"image_scale_arcsec_px": SCALE_600}
    stack.refresh_stack_weights()
    assert stack.m["subs"]["long"]["weight_breakdown"]["fwhm_unit"] == "arcsec"
    assert stack.m["subs"]["long"]["weight_breakdown"]["sharpness"] == pytest.approx(1.0, abs=0.02)
