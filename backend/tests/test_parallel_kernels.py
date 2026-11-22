import numpy as np
from scipy.ndimage import affine_transform, median_filter

from app.engine import calibration
from app.engine.align import Transform, warp


def test_parallel_median_filter_is_identical():
    rng = np.random.default_rng(3)
    img = rng.random((517, 301)).astype(np.float32)
    ring = np.ones((3, 3), bool); ring[1, 1] = False
    np.testing.assert_array_equal(calibration._median_filter_par(img, ring), median_filter(img, footprint=ring, mode="mirror"))


def test_same_colour_median_at_bad_pixels_matches_full_filter():
    rng = np.random.default_rng(4)
    data = rng.random((60, 80)).astype(np.float32)
    bad = rng.random(data.shape) < 0.05
    bad[0, 0] = bad[-1, -1] = bad[1, -2] = True
    for step in (1, 2):
        size = 2 * step + 1
        same = np.zeros((size, size), bool)
        for dy in (-step, 0, step):
            for dx in (-step, 0, step):
                if dy or dx:
                    same[dy + step, dx + step] = True
        want = median_filter(data, footprint=same, mode="mirror")[bad]
        np.testing.assert_array_equal(calibration._same_colour_median_at(data, bad, step), want)


def test_cosmetic_correct_still_fixes_a_hot_pixel():
    rng = np.random.default_rng(5)
    raw = (1000 + rng.normal(0, 5, (300, 300))).astype(np.float32)
    raw[150, 150] = 60000
    out, n = calibration.cosmetic_correct(raw, cfa=True)
    assert n >= 1 and out[150, 150] < 1100
