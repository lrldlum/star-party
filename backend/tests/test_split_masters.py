import numpy as np
import pytest

from app.engine.debayer import mosaic
from app.engine.fitsio import BAYER_PATTERNS
from app.engine.split_masters import SplitMasters


SHAPE = (6, 8)


def _rgb(levels):
    return np.broadcast_to(np.array(levels, np.float32), (*SHAPE, 3))


@pytest.mark.parametrize("pattern", BAYER_PATTERNS)
def test_bayer_planes_feed_separate_masters(pattern):
    masters = SplitMasters(SHAPE)
    rgb = _rgb((11, 23, 47))
    masters.add("osc", mosaic(rgb, pattern), np.ones(SHAPE), bayer_pattern=pattern)

    for index, channel in enumerate("RGB"):
        np.testing.assert_array_equal(masters.master(channel), rgb[..., index])
    np.testing.assert_array_equal(masters.color_baseline(), rgb)
    np.testing.assert_array_equal(masters.master("L"), np.zeros(SHAPE))


def test_mono_and_osc_combine_with_per_pixel_weights():
    masters = SplitMasters(SHAPE)
    rgb = _rgb((10, 20, 30))
    osc_weights = np.full(SHAPE, 3)
    osc_weights[:, 0] = 0
    masters.add("osc", mosaic(rgb, "RGGB"), osc_weights, bayer_pattern="RGGB")

    for index, channel in enumerate("RGB"):
        mono = np.full(SHAPE, 50 + 10 * index, dtype=np.float32)
        mono[:, 1] = np.nan
        masters.add("mono", mono, np.full(SHAPE, 2), channel)
        expected = (2 * np.nan_to_num(mono) + osc_weights * rgb[..., index]) / (
            2 * np.isfinite(mono) + osc_weights
        )
        np.testing.assert_allclose(masters.master(channel), expected)

    np.testing.assert_array_equal(masters.color_baseline(), np.where(osc_weights[..., None], rgb, 0))


def test_filters_stay_isolated_for_mono_and_osc():
    masters = SplitMasters(SHAPE)
    weights = np.ones(SHAPE)
    for index, name in enumerate(("Lum", "Red", "Green", "Blue", "H-alpha 7nm", "O3", "S-II"), 1):
        masters.add("same participant", np.full(SHAPE, index), weights, name)
    for name, levels in (("Ha", (90, 60, 20)), ("L-eXtreme", (80, 40, 30)), ("Other", (70, 50, 10))):
        rgb = _rgb(levels)
        masters.add("same participant", mosaic(rgb, "GBRG"), weights, name, bayer_pattern="GBRG")
        np.testing.assert_array_equal(masters.color_baseline(name), rgb)

    for index, channel in enumerate(("L", "R", "G", "B", "Ha", "OIII", "SII"), 1):
        np.testing.assert_array_equal(masters.master(channel), np.full(SHAPE, index))
    np.testing.assert_array_equal(masters.color_baseline(" ha "), _rgb((90, 60, 20)))
    np.testing.assert_array_equal(masters.color_baseline("l-extreme"), _rgb((80, 40, 30)))
    np.testing.assert_array_equal(masters.color_baseline(), _rgb((0, 0, 0)))
