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


def test_star_mask_stays_under_five_percent_on_sky_and_a_galaxy():
    """Display noise after the sky scale used to mark half the frame, and the galaxy."""
    rng = np.random.default_rng(0)
    sky = np.full((180, 220), 0.14, np.float32) + rng.normal(0, 0.001, (180, 220)).astype(np.float32)
    from app.engine.postprocess.starreduce import star_mask
    assert float((star_mask(sky) > 0.2).mean()) < 0.05
    yy, xx = np.mgrid[0:180, 0:220]
    galaxy = 0.06 * np.exp(-((yy - 90) ** 2 + (xx - 110) ** 2) / (2 * 28.0 ** 2))
    covered = star_mask((sky + galaxy).astype(np.float32)) > 0.2
    assert float(covered.mean()) < 0.05
    core = (yy - 90) ** 2 + (xx - 110) ** 2 < 20.0 ** 2
    assert float(covered[core].mean()) < 0.05


def test_stretched_sky_noise_is_not_a_star_mask():
    """Fail-before: a 0.015 floor on a quiet display marks the sky and the galaxy.

    Pass-after: the floor follows the high-pass noise, and a smooth galaxy
    plus stretched sky stays under 3% coverage.
    """
    rng = np.random.default_rng(1)
    sky = np.full((200, 240), 0.13, np.float32) + rng.normal(0, 0.02, (200, 240)).astype(np.float32)
    yy, xx = np.mgrid[0:200, 0:240]
    galaxy = 0.25 * np.exp(-((yy - 100) ** 2 + (xx - 120) ** 2) / (2 * 40.0 ** 2))
    from app.engine.postprocess.starreduce import star_mask
    covered = star_mask((sky + galaxy).astype(np.float32)) > 0.2
    assert float(covered.mean()) < 0.03
    core = (yy - 100) ** 2 + (xx - 120) ** 2 < 24.0 ** 2
    assert float(covered[core].mean()) < 0.03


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
