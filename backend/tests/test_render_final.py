"""The acceptance renderer stacks through the engine and writes a control beside the chain."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def _lights(folder: Path) -> None:
    from app.engine import synth

    sky = synth.make_sky(seed=4, n_stars=50, extent_arcsec=280)
    rig = synth.Rig()
    rig.name = "tiny"
    rig.width = 64
    rig.height = 48
    rig.scale = 2.0
    rig.seed = 2
    rig.vignetting = 0.35
    for index in range(3):
        data = synth.make_light(sky, rig, 30.0, dither=(index * 1.5, -index), index=index + 1)
        synth.write_asiair_fits(folder / f"Light_{index:04d}.fits", data, rig, exptime=30.0, sky=sky, index=index,
                                object_name="IC 342")


def test_render_final_writes_16bit_png_jpeg_and_a_different_control(tmp_path):
    from tools.render_final import render

    folder = tmp_path / "lights"
    _lights(folder)
    out = tmp_path / "out"
    summary = render(folder, out, calibrate=True)
    assert summary["calibration"]["applied"] is False
    assert "not on this build" in summary["calibration"]["reason"]
    assert summary["accepted"] >= 1
    png = (out / "final_16bit.png").read_bytes()
    control = (out / "control_16bit.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert png[24] == 16  # IHDR bit depth
    assert control[24] == 16
    assert (out / "final.jpg").read_bytes()[:2] == b"\xff\xd8"
    assert (out / "control.jpg").is_file()
    assert png != control
    # The linear masters were temporary. Nothing named live_running was left in the output.
    assert not list(out.glob("**/live_running.npz"))
    assert np.isfinite(summary["postprocess"]["seconds"])
