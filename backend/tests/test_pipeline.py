"""Two rigs, one field, a deeper master than either rig alone."""

import shutil
from pathlib import Path

import numpy as np
import pytest

from app.pipeline.catalog import PHOT_DEC, PHOT_RA, TRUE_DEC, TRUE_RA
from app.pipeline.debayer import debayer
from app.pipeline.grouping import angular_separation_deg, group_by_overlap, symmetric_overlap
from app.pipeline.hints import describe_header, pixscale_from_header
from app.pipeline.naming import resolve_name
from app.pipeline.prepare import prepare_fits
from app.pipeline.stack import aperture_snr, optimal_grid, stack_frames
from app.pipeline.synth import build_demo_directory, camera_wcs
from astropy.io import fits
from astropy.wcs import WCS


def test_debayer_recovers_flat_color():
    raw = np.zeros((8, 8), np.float32)
    raw[0::2, 0::2] = 100
    raw[0::2, 1::2] = 200
    raw[1::2, 0::2] = 200
    raw[1::2, 1::2] = 300
    rgb = debayer(raw, "RGGB")
    center = rgb[2:6, 2:6]
    assert np.allclose(center[:, :, 0], 100, atol=1)
    assert np.allclose(center[:, :, 1], 200, atol=1)
    assert np.allclose(center[:, :, 2], 300, atol=1)


def test_header_hints_round_trip(tmp_path: Path):
    files = build_demo_directory(tmp_path)
    header = fits.getheader(files[0].path)
    info = describe_header(header)
    assert info["bayerpat"] == "RGGB"
    assert info["instrument"] == "ZWO ASI2600MC Pro"
    assert abs(pixscale_from_header(header) - 2.4) < 0.02
    assert angular_separation_deg(info["ra"], info["dec"], TRUE_RA, TRUE_DEC) < 0.03
    assert not info["has_wcs"]


def test_overlap_groups_by_sky_not_by_name():
    near_a = camera_wcs(TRUE_RA, TRUE_DEC, 200, 160, 2.4, 0)
    near_b = camera_wcs(TRUE_RA + 0.01, TRUE_DEC - 0.01, 180, 140, 3.6, 18)
    far = camera_wcs(TRUE_RA + 12, TRUE_DEC + 8, 200, 160, 2.4, 0)

    class Frame:
        def __init__(self, wcs, shape):
            self.wcs = wcs
            self.shape = shape

    groups = group_by_overlap(
        [Frame(near_a, (160, 200)), Frame(near_b, (140, 180)), Frame(far, (160, 200))]
    )
    assert len(groups) == 2
    assert symmetric_overlap(near_a, (160, 200), near_b, (140, 180)) > 0.4


@pytest.mark.skipif(
    shutil.which("build-astrometry-index") is None,
    reason="build-astrometry-index is not installed",
)
def test_two_rigs_make_one_deeper_master(tmp_path: Path):
    files = build_demo_directory(tmp_path / "fits")
    index_dir = tmp_path / "indexes"
    prepared = [(demo, prepare_fits(demo.path, index_dir)) for demo in files]
    good = [(demo, frame) for demo, frame in prepared if not demo.trailed and not demo.mono]
    for demo, frame in good:
        assert frame.status == "accepted", (demo.path.name, frame.status, frame.reason, frame.star_count)
        assert frame.solved_by == "astrometry.net"
        assert angular_separation_deg(frame.ra, frame.dec, TRUE_RA, TRUE_DEC) < 0.02
        assert abs(frame.pixscale - demo.pixscale) / demo.pixscale < 0.05
        assert abs((frame.rotation - demo.rotation + 180) % 360 - 180) < 1.5
    groups = group_by_overlap([frame for _, frame in good])
    assert len(groups) == 1
    name, source = resolve_name(good[0][1].ra, good[0][1].dec, simbad=False)
    assert name.startswith("M42")
    assert source == "bundled catalog"

    trailed = next(frame for demo, frame in prepared if demo.trailed)
    assert trailed.status == "rejected", (trailed.status, trailed.reason, trailed.eccentricity, trailed.star_count)
    assert "trail" in trailed.flags

    mono = next(frame for demo, frame in prepared if demo.mono)
    assert mono.status == "accepted", (mono.status, mono.reason)
    assert mono.is_mono
    assert "mono" in mono.flags
    assert symmetric_overlap(mono.wcs, mono.shape, good[0][1].wcs, good[0][1].shape) > 0.3

    rig_a = [frame for demo, frame in good if demo.owner == "a"]
    rig_b = [frame for demo, frame in good if demo.owner == "b"]
    both = rig_a + rig_b
    # Measure on the coarser plate scale so neither rig is upsampled.
    grid = optimal_grid(both, max_edge=900, resolution_arcsec=3.6)
    snr_a = aperture_snr(stack_frames(rig_a, grid=grid).data, grid[0], PHOT_RA, PHOT_DEC)
    snr_b = aperture_snr(stack_frames(rig_b, grid=grid).data, grid[0], PHOT_RA, PHOT_DEC)
    combined = stack_frames(both, grid=grid)
    snr_c = aperture_snr(combined.data, grid[0], PHOT_RA, PHOT_DEC)
    assert snr_c > snr_a * 1.2, (snr_c, snr_a, snr_b)
    assert snr_c > snr_b * 1.2, (snr_c, snr_a, snr_b)
    # Mono alongside color must stack instead of raising.
    mixed = stack_frames(both + [mono], grid=grid)
    assert mixed.is_color
    assert np.isfinite(mixed.data).any()
