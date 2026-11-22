"""AI Enhance v1 (classical): flat neutral sky, smaller stars, deterministic, input untouched, preemptible."""
import numpy as np
import pytest

from app.engine import preempt
from app.engine.enhance import enhance, moffat_psf

H, W = 500, 750


def _scene(seed=3, sigma=1.6):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    img = np.zeros((H, W), np.float32)
    for _ in range(350):
        y, x, f = rng.uniform(5, H - 5), rng.uniform(5, W - 5), rng.uniform(0.01, 0.4)
        r2 = (yy - y) ** 2 + (xx - x) ** 2
        img += f * np.exp(-r2 / (2 * sigma ** 2)) * (r2 < 400)
    gal = 0.015 * np.exp(-((yy - 230) ** 2 + (xx - 380) ** 2) / (2 * 40.0 ** 2))
    rgb = np.stack([img + gal * 1.2, img + gal, img + gal * 0.8], axis=-1)
    gains = np.array([0.7, 1.0, 0.6], np.float32)  # IMX571-like green-heavy response
    rgb = rgb * gains + np.array([0.04, 0.05, 0.035], np.float32)
    r2 = ((xx - W * 0.55) ** 2 + (yy - H * 0.45) ** 2) / (W / 2) ** 2
    rgb *= (1 - 0.4 * r2)[..., None]
    rgb += rng.normal(0, 0.0015, rgb.shape).astype(np.float32)
    return rgb.astype(np.float32)


def test_enhance_flat_neutral_smaller_stars_and_deterministic():
    img = _scene()
    before = img.copy()
    out, rep = enhance(img, size="full")
    assert np.array_equal(img, before), "the master is never modified"
    assert out.shape == img.shape and out.dtype == np.float32 and 0 <= out.min() and out.max() <= 1
    m = rep["metrics"]
    assert m["sky_balance_pct"] < 2.0, m
    assert all(abs(s - 0.20) < 0.03 for s in m["sky_final_rgb"]), m
    assert m["flatness_gain"] > 2, rep["steps"]["background"]
    d = rep["steps"]["deconvolution"]
    assert d["applied"] and d["fwhm_after"] < d["fwhm_before"], d
    assert rep["steps"]["star_reduction"]["stars"] >= 20
    assert m["clipped_pct"] < 0.5
    out2, _ = enhance(img, size="full")
    assert np.array_equal(out, out2), "deterministic"


def test_preview_size_matches_full_look():
    img = np.repeat(np.repeat(_scene(), 2, axis=0), 2, axis=1)  # 1000x1500 -> preview block 1
    small, rep = enhance(img, size="preview")
    assert rep["shape"] == [1000, 1500] or max(rep["shape"]) <= 1500
    assert rep["metrics"]["sky_balance_pct"] < 2.0


def test_few_stars_skips_deconvolution():
    img = np.full((300, 400, 3), 0.05, np.float32) + np.random.default_rng(0).normal(0, 0.001, (300, 400, 3)).astype(np.float32)
    out, rep = enhance(img)
    assert rep["steps"]["deconvolution"]["applied"] is False
    assert np.isfinite(out).all()


def test_light_waiting_stops_the_run():
    with preempt.preemptible(lambda: True):
        with pytest.raises(preempt.Preempted):
            enhance(_scene())


def test_moffat_psf_normalized():
    k = moffat_psf(3.0)
    assert abs(k.sum() - 1) < 1e-5 and k.shape[0] % 2 == 1 and k[k.shape[0] // 2, k.shape[1] // 2] == k.max()


def test_read_only_master_is_never_written():
    img = _scene()
    img.setflags(write=False)
    for size in ("preview", "full"):
        out, _ = enhance(img, size=size, inplace=True)
        assert out is not img
