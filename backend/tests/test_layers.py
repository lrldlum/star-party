import numpy as np
import pytest
from astropy.wcs.utils import proj_plane_pixel_scales
from test_reprojection import image_wcs

from app.engine.layers import PartyFrame, build_party_layers
from app.engine.reprojection import _pixel_areas, reproject_frame


def member(shape, scale, *, offset=0, rotation=0, density=2e8, weight=1):
    wcs = image_wcs(shape, scale, rotation)
    wcs.wcs.crpix[0] -= offset
    return PartyFrame(
        density * _pixel_areas(wcs, shape), wcs, np.full(shape, weight, dtype=float),
    )


def test_grid_scales_union_overlap_and_resampling():
    coarse = member((10, 12), 0.002, weight=2)
    fine = member((16, 20), 0.001, offset=8, weight=3)
    layers = build_party_layers([coarse, fine])
    wide, detail = layers.wide, layers.detail

    assert proj_plane_pixel_scales(wide.wcs) == pytest.approx([0.002, 0.002])
    assert proj_plane_pixel_scales(detail.wcs) == pytest.approx([0.001, 0.001])
    # In fine pixels the coarse field spans [-12, 12] and the fine field
    # spans [-2, 18], giving a union of 30 and an overlap of 14.
    # Re-centering the TAN projection can round up a nominally integral span.
    assert wide.flux.shape[0] in (10, 11)
    assert wide.flux.shape[1] in (15, 16)
    assert detail.flux.shape[0] in (16, 17)
    assert detail.flux.shape[1] in (14, 15)
    for field in (coarse, fine):
        height, width = field.data.shape
        sky = field.wcs.pixel_to_world(
            [-0.5, width - 0.5, width - 0.5, -0.5],
            [-0.5, -0.5, height - 0.5, height - 0.5],
        )
        x, y = wide.wcs.world_to_pixel(sky)
        assert np.all((-0.500001 <= x) & (x <= wide.flux.shape[1] - 0.499999))
        assert np.all((-0.500001 <= y) & (y <= wide.flux.shape[0] - 0.499999))

    assert wide.coverage[5, 1] == pytest.approx(1, abs=1e-4)
    assert wide.weight[5, 1] == pytest.approx(2, abs=1e-4)
    assert wide.coverage[5, 13] == pytest.approx(1, abs=1e-4)
    assert wide.weight[5, 13] == pytest.approx(3, abs=1e-4)
    assert detail.coverage[8, 7] == pytest.approx(2, abs=1e-4)
    assert detail.weight[8, 7] == pytest.approx(5, abs=1e-4)

    resampled, _, footprint = reproject_frame(
        detail.flux, detail.wcs, wide.wcs, wide.flux.shape, weight_map=detail.weight,
    )
    shared = footprint > 0.9999
    assert shared.sum() > 20
    np.testing.assert_allclose(resampled[shared], wide.flux[shared], rtol=1e-4)


def test_rotated_detail_masks_bounding_box_corners():
    square = member((20, 20), 0.001)
    rotated = member((20, 20), 0.001, rotation=45)
    layers = build_party_layers([square, rotated])
    detail = layers.detail
    assert detail.coverage[0, 0] == detail.weight[0, 0] == detail.flux[0, 0] == 0
    assert detail.coverage[10, 10] == pytest.approx(2, abs=1e-4)
    assert layers.wide.coverage.max() == pytest.approx(2, abs=1e-4)


def test_detail_requires_overlap_of_all_members():
    left = member((10, 10), 0.001, offset=-8)
    middle = member((10, 10), 0.001)
    right = member((10, 10), 0.001, offset=8)
    layers = build_party_layers([left, middle, right])
    assert layers.detail is None
    assert layers.wide.coverage.max() == pytest.approx(2, abs=1e-4)


def test_invalid_data_and_weights_do_not_contribute_to_coadd():
    first = member((10, 10), 0.001, density=2e8, weight=2)
    second = member((10, 10), 0.001, density=6e8, weight=3)
    second.data[4, 4] = np.nan
    second.weight_map[5, 5] = 0
    layers = build_party_layers([first, second])
    for layer in (layers.wide, layers.detail):
        density = layer.flux / _pixel_areas(layer.wcs, layer.flux.shape)
        assert density[4, 4] == pytest.approx(2e8, rel=1e-4)
        assert density[5, 5] == pytest.approx(2e8, rel=1e-4)
        assert density[6, 6] == pytest.approx(4.4e8, rel=1e-4)
        assert layer.coverage[4, 4] == pytest.approx(1, abs=1e-4)
        assert layer.weight[5, 5] == pytest.approx(2, abs=1e-4)
