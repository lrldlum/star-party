import subprocess
from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits
from astropy.wcs import WCS
from astropy.wcs.utils import proj_plane_pixel_scales

from app.engine import party_wcs


def image_header(ra=0.01, scale=0.001, rotation=0, sip=False):
    angle = np.deg2rad(rotation)
    cos, sin = np.cos(angle), np.sin(angle)
    header = fits.Header({
        "NAXIS": 2, "NAXIS1": 80, "NAXIS2": 60,
        "CTYPE1": "RA---TAN", "CTYPE2": "DEC--TAN",
        "CRPIX1": 40.5, "CRPIX2": 30.5, "CRVAL1": ra, "CRVAL2": 62,
        "CD1_1": -scale * cos, "CD1_2": scale * sin,
        "CD2_1": scale * sin, "CD2_2": scale * cos,
    })
    if sip:
        header["CTYPE1"] += "-SIP"
        header["CTYPE2"] += "-SIP"
        header.update({"A_ORDER": 2, "B_ORDER": 2, "B_2_0": -0.002})
    return header


def assert_covers(grid, shape, header):
    width, height = header["NAXIS1"], header["NAXIS2"]
    x = np.linspace(-0.5, width - 0.5, 321)
    y = np.linspace(-0.5, height - 0.5, 241)
    source_x = np.r_[x, x, np.full_like(y, x[0]), np.full_like(y, x[-1])]
    source_y = np.r_[np.full_like(x, y[0]), np.full_like(x, y[-1]), y, y]
    px, py = grid.world_to_pixel(WCS(header).pixel_to_world(source_x, source_y))
    assert np.min(px) >= -0.500001
    assert np.min(py) >= -0.500001
    assert np.max(px) <= shape[1] - 0.499999
    assert np.max(py) <= shape[0] - 0.499999


def test_union_uses_finest_scale_across_ra_wrap(tmp_path, monkeypatch):
    coarse = image_header(ra=359.94, scale=0.002, rotation=35)
    fine = image_header(ra=0.07, sip=True)
    path = tmp_path / "solved.fits"
    fits.writeto(path, np.zeros((60, 80), dtype=np.uint8), coarse)

    def unexpected_solve(*args, **kwargs):
        pytest.fail("a FITS image with header WCS should bypass solve-field")

    monkeypatch.setattr(party_wcs.subprocess, "run", unexpected_solve)
    grid, shape = party_wcs.build_party_wcs([path, fine])
    assert grid.array_shape == shape
    assert proj_plane_pixel_scales(grid) == pytest.approx([0.001, 0.001])
    assert 160 < shape[1] < 300
    for header in (coarse, fine):
        assert_covers(grid, shape, header)


def test_solve_field_fallback_uses_original_dimensions(tmp_path, monkeypatch):
    path = tmp_path / "unsolved image.fits"
    config = tmp_path / "astrometry.cfg"
    fits.writeto(path, np.zeros((60, 80), dtype=np.uint8))
    header = image_header()
    expected = WCS(header).to_header()
    directories = []

    def run(command, *, cwd, timeout, check, stdout, stderr):
        assert command[0] == "solve-field"
        assert command[-1] == str(path)
        assert command[command.index("--config") + 1] == str(config)
        assert (timeout, check) == (3.5, True)
        assert stdout == stderr == subprocess.DEVNULL
        directories.append(Path(cwd))
        solution = Path(command[command.index("--wcs") + 1])
        fits.PrimaryHDU(header=expected).writeto(solution)

    monkeypatch.setattr(party_wcs.subprocess, "run", run)
    grid, shape = party_wcs.build_party_wcs([path], timeout=3.5, config=config)
    assert shape[0] in (60, 61)
    assert shape[1] in (80, 81)
    assert_covers(grid, shape, header)
    assert directories and not directories[0].exists()


@pytest.mark.parametrize("failure", ["missing binary", "timeout", "nonzero", "no solution", "bad FITS"])
def test_solve_field_failure_is_clean(tmp_path, monkeypatch, failure):
    path = tmp_path / "unsolved.fits"
    fits.writeto(path, np.zeros((60, 80), dtype=np.uint8))
    directories = []

    def run(command, *, cwd, timeout, **kwargs):
        directories.append(Path(cwd))
        if failure == "missing binary":
            raise FileNotFoundError
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, timeout)
        if failure == "nonzero":
            raise subprocess.CalledProcessError(1, command)
        if failure == "bad FITS":
            Path(command[command.index("--wcs") + 1]).write_text("invalid FITS")

    monkeypatch.setattr(party_wcs.subprocess, "run", run)
    with pytest.raises(party_wcs.PartyWCSError, match="No usable celestial WCS for member 2"):
        party_wcs.build_party_wcs([image_header(), path])
    assert directories and not directories[0].exists()


def test_rejects_empty_party_and_header_without_wcs():
    with pytest.raises(party_wcs.PartyWCSError, match="At least one"):
        party_wcs.build_party_wcs([])
    header = fits.Header({"NAXIS": 2, "NAXIS1": 80, "NAXIS2": 60})
    with pytest.raises(party_wcs.PartyWCSError, match="No usable celestial WCS"):
        party_wcs.build_party_wcs([header])
