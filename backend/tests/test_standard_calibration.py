from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest
from astropy.io import fits
from fastapi import UploadFile
from PIL import Image

from app.engine.calibration import CalibrationSet
from app.engine.session import StackSession
from app.manual_calibration import rig_root, save_selection


def constant(value):
    return np.full((2, 3), value, dtype=np.float32)


FRAMES = dict(dark=constant(10), bias=constant(5), flat=np.array([[10, 20, 30]] * 2), darkflat=constant(4))


@pytest.mark.parametrize("kinds, expected", [
    ("", [100, 100, 100]),
    ("dark", [90, 90, 90]),
    ("bias", [95, 95, 95]),
    ("flat", [200, 100, np.float32(100) / np.float32(1.5)]),
    ("dark flat", [180, 90, 60]),
    ("bias darkflat", [95, 95, 95]),
    ("dark bias flat", [270, 90, 54]),
    ("dark bias flat darkflat", [240, 90, 90 / 1.625]),
])
def test_standard_math(kinds, expected):
    cal = CalibrationSet.build(picked={k: FRAMES[k] for k in kinds.split()})
    actual = cal.apply(constant(100))
    assert actual.dtype == np.float32
    np.testing.assert_array_equal(actual, np.array([expected] * 2, dtype=np.float32))


def test_member_picks_and_skips(tmp_path, monkeypatch):
    monkeypatch.setattr("app.manual_calibration.get_settings", lambda: type("Settings", (), {"data_dir": tmp_path})())
    session = StackSession.create(tmp_path / "party")
    profile = {"rig_id": 1, "rig_created_at": "test"}
    light = tmp_path / "light.fits"
    fits.writeto(light, constant(100), fits.Header({"EXPTIME": 5}))

    def pick(member, kind, frame, exposure=5):
        path = tmp_path / f"{member}-{kind}.fits"
        fits.writeto(path, frame, fits.Header({"EXPTIME": exposure}), overwrite=True)
        with path.open("rb") as f:
            save_selection(rig_root(member, 1, "test"), kind, "", "local", True, [UploadFile(f, filename=path.name)])

    def verify(member, expected, message=None):
        cal, _, synthetic, _, warnings = session._calibration_for_light(member, "default", light, profile)
        assert cal.manual and not cal.fit_pedestal and cal.hot_pixels is None and not synthetic
        np.testing.assert_array_equal(cal.apply(constant(100), 5), constant(expected))
        if message:
            assert any(message in w for w in warnings)

    monkeypatch.setattr(session, "_load_calibration", lambda *a: pytest.fail("Auto called"))
    pick("1", "dark", constant(10))
    pick("2", "dark", constant(20))
    verify("1", 90)
    verify("2", 80)
    pick("1", "dark", constant(10), 30)
    verify("1", 100, "exposure differs")
    pick("1", "bias", constant(5))
    verify("1", 95, "exposure differs")
    pick("1", "flat", np.ones((3, 2)))
    verify("1", 95, "dimensions differ")
    verify("2", 80)


def test_calibrate_one(tmp_path):
    cmd = [sys.executable, str(Path(__file__).parents[1] / "tools/calibrate_one.py"), "--out-dir", str(tmp_path)]
    for name, frame in dict(light=constant(100), **FRAMES).items():
        path = tmp_path / f"{name}.fits"
        header = fits.Header({"EXPTIME": 2})
        if name == "flat":
            header["IMAGETYP"] = "Flat Field"
        fits.writeto(path, frame, header)
        cmd.extend(["--" + name, str(path)])
    result = subprocess.run(cmd, check=True, capture_output=True, text=True)
    assert "normalized(flat" in result.stdout and "Applied bias, dark, darkflat, flat" in result.stdout
    with Image.open(tmp_path / "before_after.png") as image:
        assert image.size == (6, 2)
        assert image.getpixel((3, 0)) > image.getpixel((0, 0)) > image.getpixel((5, 0))


def test_recalibrate_uses_new_pick_without_auto_masters(tmp_path, monkeypatch):
    from engine_helpers import justin_rig, write_lights

    monkeypatch.setattr("app.manual_calibration.get_settings", lambda: type("Settings", (), {"data_dir": tmp_path})())
    session = StackSession.create(tmp_path / "party")
    session.join("1", "Observer", host=True, rig={"rig_id": 4, "rig_created_at": "test"})
    path = write_lights(tmp_path / "lights", justin_rig(), 1)[0]
    rec = session.add_sub("1", path)
    assert rec["status"] == "accepted"
    light, header = fits.getdata(path, header=True)
    bias = tmp_path / "bias.fits"
    fits.writeto(bias, np.full(light.shape, 5, dtype=np.float32))
    with bias.open("rb") as f:
        save_selection(rig_root(1, 4, "test"), "bias", header.get("FILTER", ""), "local", True,
                       [UploadFile(f, filename=bias.name)])
    monkeypatch.setattr(session, "_load_calibration", lambda *a: pytest.fail("Auto called"))
    monkeypatch.setattr("app.engine.session.cosmetic_correct", lambda *a, **kw: pytest.fail("pixel repair"))
    assert session.autocal_rig("1", "default")["active"] is False
    result = session.recalibrate("1", integrate_now=False)
    assert result["recalibrated"] == [rec["id"]]
    assert result["calibrated_with"] == ["bias"]
