import numpy as np
import pytest
from astropy.wcs import WCS

from app.engine.party_wcs import build_party_wcs
from app.engine.reprojection import reproject_frame


def image_wcs(shape, scale, rotation=0):
    angle = np.deg2rad(rotation)
    cos, sin = np.cos(angle), np.sin(angle)
    wcs = WCS(naxis=2)
    wcs.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    wcs.wcs.crval = [37, 62]
    wcs.wcs.crpix = [(shape[1] + 1) / 2, (shape[0] + 1) / 2]
    wcs.wcs.cdelt = [-scale, scale]
    wcs.wcs.pc = [[cos, -sin], [sin, cos]]
    wcs.array_shape = shape
    return wcs


def image_header(wcs):
    height, width = wcs.array_shape
    header = wcs.to_header()
    header.update({"NAXIS": 2, "NAXIS1": width, "NAXIS2": height})
    return header


@pytest.fixture
def rotated_grid():
    source = image_wcs((25, 31), 0.002, rotation=8)
    fine = image_wcs((70, 86), 0.001)
    target, shape = build_party_wcs([image_header(source), image_header(fine)])
    return source, target, shape


def test_rotated_coarse_frame_lands_on_party_grid(rotated_grid):
    source, target, shape = rotated_grid
    frame = np.zeros(source.array_shape)
    frame[8, 21] = 100
    flux, _, _ = reproject_frame(frame, source, target, shape)
    y, x = np.indices(shape)

    expected = target.world_to_pixel(source.pixel_to_world(21, 8))
    centroid = ((flux * x).sum() / flux.sum(), (flux * y).sum() / flux.sum())
    assert flux.shape == shape
    assert centroid == pytest.approx(np.asarray(expected), abs=0.05)


def test_flux_is_conserved_including_partial_edge_pixels(rotated_grid):
    source, target, shape = rotated_grid
    frame = np.full(source.array_shape, 20.0)
    flux, _, footprint = reproject_frame(frame, source, target, shape)

    assert flux.sum() == pytest.approx(frame.sum(), rel=1e-4)
    fully_covered = footprint > 0.9999
    np.testing.assert_allclose(flux[fully_covered], 5, atol=1e-3)


def test_fractional_footprint_and_reprojected_weights():
    source = image_wcs((9, 11), 0.002)
    target = image_wcs((25, 29), 0.001)
    frame = np.ones(source.array_shape)
    weights = np.full_like(frame, 3.0)
    weights[:, :5] = 0
    frame[4, 8] = np.nan

    flux, weight, footprint = reproject_frame(
        frame, source, target, target.array_shape, weight_map=weights,
    )

    # A coarse pixel is exactly two fine pixels wide. The right edge
    # bisects column 25, leaving that column half covered.
    assert footprint[12, 25] == pytest.approx(0.5, abs=1e-4)
    assert footprint[12, 24] == pytest.approx(1, abs=1e-4)
    assert footprint[12, 20] == 0  # NaN frame pixel
    assert footprint[12, 10] == 0  # zero input weight
    np.testing.assert_array_equal(footprint[:, 26:], 0)
    np.testing.assert_array_equal(footprint[:3], 0)
    np.testing.assert_array_equal(weight[footprint == 0], 0)
    np.testing.assert_array_equal(flux[footprint == 0], 0)
    np.testing.assert_allclose(weight, 3 * footprint, atol=1e-4)
