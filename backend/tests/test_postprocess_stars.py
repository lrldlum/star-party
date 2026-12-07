"""Star reduction. Fail-before: the stars cover a known area. Pass-after: that area drops."""

from __future__ import annotations

import numpy as np

from app.engine.postprocess.starreduce import reduce_noise, reduce_stars


def _field():
    h, w = 80, 96
    yy, xx = np.mgrid[0:h, 0:w]
    sky = 20.0
    image = np.full((h, w), sky, np.float32)
    for x, y, amp in ((24, 22, 500), (48, 40, 800), (70, 60, 350)):
        image += amp * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * 2.2 ** 2))
    rgb = np.repeat(image[..., None], 3, axis=2).astype(np.float32)
    return rgb


def _area(plane, level) -> int:
    return int(np.sum(plane > level))


def test_nan_pixels_are_not_grown_by_the_filters():
    """Fail-before: the minimum and the gaussian turn a 1 px hole into a 3 px hole.
    Pass-after: missing pixels stay missing and their neighbours stay finite.
    """
    image = _field()
    image = image.copy()
    image[:2, :, :] = np.nan
    image[:, -2:, :] = np.nan
    image[40, 50, :] = np.nan
    for fn in (reduce_stars, reduce_noise):
        out, _report = fn(image, {"enabled": True, "strength": 1.0})
        assert np.isnan(out[:2]).all()
        assert np.isnan(out[:, -2:]).all()
        assert np.isnan(out[40, 50]).all()
        assert np.isfinite(out[40, 49]).all()
        assert np.isfinite(out[39, 50]).all()
        assert np.isfinite(out[41, 50]).all()
        body = out[4:-4, 2:-4].copy()
        body[40 - 4, 50 - 2] = 0
        assert np.isfinite(body).all()


def test_star_area_drops_and_the_input_is_unchanged():
    image = _field()
    original = image.copy()
    lum = image[..., 0]
    level = 20.0 + 0.25 * (float(lum.max()) - 20.0)
    before = _area(lum, level)
    assert before > 40  # the stars are there
    out, report = reduce_stars(image, {"enabled": True, "strength": 1.0})
    after = _area(out[..., 0], level)
    assert report["star_fraction"] > 0
    assert after < before * 0.75
    assert np.array_equal(image, original)
    # A corner that has no star stays at the sky.
    assert abs(float(out[2, 2, 0]) - float(image[2, 2, 0])) < 1.0


def test_noise_reduction_lowers_the_background_and_keeps_the_star():
    rng = np.random.default_rng(5)
    image = np.full((64, 64, 3), 30.0, np.float32) + rng.normal(0, 4.0, (64, 64, 3)).astype(np.float32)
    yy, xx = np.mgrid[0:64, 0:64]
    star = 900.0 * np.exp(-((xx - 32) ** 2 + (yy - 32) ** 2) / (2 * 1.4 ** 2))
    image += star[..., None].astype(np.float32)
    before = float(np.std(image[:12, :12, 0]))
    assert before > 2.0
    out, _report = reduce_noise(image, {"enabled": True, "strength": 1.0})
    after = float(np.std(out[:12, :12, 0]))
    assert after < before * 0.85
    assert float(out[32, 32, 0]) > float(image[32, 32, 0]) * 0.85
