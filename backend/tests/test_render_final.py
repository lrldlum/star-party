"""Acceptance renderer: synthetic calibration from dithered lights, then the post-process chain."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def _lights(folder: Path, count: int = 5) -> None:
    from app.engine import synth

    sky = synth.make_sky(seed=4, n_stars=40, extent_arcsec=220)
    rig = synth.Rig()
    rig.name = "tiny"
    rig.width = 64
    rig.height = 48
    rig.scale = 2.0
    rig.seed = 2
    rig.vignetting = 0.4
    rig.hot_fraction = 0.004
    for index in range(count):
        # Several pixels of sensor shift per frame, so dither detection says dithering.
        data = synth.make_light(sky, rig, 30.0, dither=(index * 10.0, -index * 8.0), index=index + 1)
        synth.write_asiair_fits(
            folder / f"Light_{index:04d}.fits", data, rig, exptime=30.0, sky=sky, index=index, object_name="IC 342",
        )
    synth.write_asiair_fits(folder / "Dark_0000.fits", synth.make_dark(rig, 30.0), rig, imagetyp="Dark", exptime=30.0)


def test_lights_glob_lists_paths_and_skips_darks(tmp_path):
    from tools.render_final import light_paths

    folder = tmp_path / "lights"
    _lights(folder, count=2)
    names = [path.name for path in light_paths(folder, "Light_*.fits")]
    assert names == ["Light_0000.fits", "Light_0001.fits"]
    assert all(not path.name.lower().startswith("dark") for path in light_paths(folder, "*"))


def test_lazy_strip_matches_a_full_read_without_pread(tmp_path, monkeypatch):
    from astropy.io import fits
    import numpy as np

    from app.engine.calibration import _lazy
    from app.engine.fitsio import load_fits

    image = np.arange(12 * 10, dtype=np.uint16).reshape(12, 10)
    path = tmp_path / "frame.fits"
    fits.PrimaryHDU(image).writeto(path, overwrite=True)
    monkeypatch.delattr(os, "pread", raising=False)
    lazy, _exp = _lazy(path)
    assert lazy is not None
    full, _hdr, _info = load_fits(path)
    assert np.allclose(lazy[2:6], full[2:6])


def test_calibrated_render_on_a_dithered_set(tmp_path):
    from tools.render_final import render

    folder = tmp_path / "lights"
    _lights(folder)
    before = sorted(path.name for path in folder.iterdir())
    out = tmp_path / "out"
    summary = render(folder, out, calibrate=True, lights_glob="Light_*.fits")
    assert summary["frames"] == 5
    assert summary["accepted"] == 5
    assert summary["dither"]["status"] == "dithering"
    assert summary["dither"]["median_shift_px"] >= 2
    products = set(summary["autocal"]["products"])
    assert {"bias", "hot", "flat"} <= products
    assert summary["autocal"]["flat_mode"] == "vignetting_and_dust"
    assert summary["autocal"]["warning"] is None
    assert summary["autocal"]["pedestal_adu"] is not None
    names = [row["name"] for row in summary["postprocess"]["steps"]]
    assert "gradient" in names and "stretch" in names and "star_reduction" in names
    assert all(row["seconds"] is not None for row in summary["postprocess"]["steps"])
    assert summary["timings"]["autocal_s"] >= 0
    assert summary["timings"]["total_s"] > 0
    png = (out / "final_16bit.png").read_bytes()
    control = (out / "control_16bit.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and png[24] == 16
    assert control[24] == 16
    assert (out / "final.jpg").read_bytes()[:2] == b"\xff\xd8"
    assert (out / "control.jpg").is_file()
    assert (out / "report.json").is_file()
    assert png != control
    assert sorted(path.name for path in folder.iterdir()) == before
    assert not (folder / "report.json").exists()
