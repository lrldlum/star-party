from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest
from astropy.io import fits
from fastapi import UploadFile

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


def test_header_rounding_keeps_a_dark_flat_and_a_different_exposure_is_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr("app.manual_calibration.get_settings", lambda: type("Settings", (), {"data_dir": tmp_path})())
    session = StackSession.create(tmp_path / "party")
    profile = {"rig_id": 1, "rig_created_at": "test"}
    light = tmp_path / "light.fits"
    fits.writeto(light, constant(100), fits.Header({"EXPTIME": 300}))
    flat = np.array([[10, 20, 30]] * 2, dtype=np.float32)
    rounded = np.array([[np.float32(100) / np.float32(0.375), 100, np.float32(100) / np.float32(1.625)]] * 2, dtype=np.float32)
    flat_only = np.array([[200, 100, np.float32(100) / np.float32(1.5)]] * 2, dtype=np.float32)

    def pick(kind, frame, exposure):
        path = tmp_path / f"{kind}.fits"
        header = fits.Header({"EXPTIME": exposure})
        if kind == "flat":
            header["IMAGETYP"] = "Flat Field"
        fits.writeto(path, frame, header, overwrite=True)
        with path.open("rb") as stream:
            save_selection(rig_root(1, 1, "test"), kind, "", "local", True, [UploadFile(stream, filename=path.name)])

    def loaded():
        cal, applied, synthetic, _, warnings = session._calibration_for_light("1", "default", light, profile)
        assert cal.manual and not synthetic and not cal.fit_pedestal and cal.hot_pixels is None
        return cal, applied, warnings

    pick("flat", flat, 0.191666)
    pick("darkflat", constant(4), 0.1917)
    cal, applied, warnings = loaded()
    assert applied == {"flat", "darkflat"}
    assert not any("exposure differs" in warning for warning in warnings)
    np.testing.assert_array_equal(cal.apply(constant(100)), rounded)

    pick("flat", flat, 0.19)
    pick("darkflat", constant(4), 0.5)
    cal, applied, warnings = loaded()
    assert applied == {"flat"}
    assert any("exposure differs" in warning for warning in warnings)
    np.testing.assert_array_equal(cal.apply(constant(100)), flat_only)


def test_no_filter_set_is_the_fallback_and_a_flat_tag_does_not_block_the_pick(tmp_path, monkeypatch):
    monkeypatch.setattr("app.manual_calibration.get_settings", lambda: type("Settings", (), {"data_dir": tmp_path})())
    session = StackSession.create(tmp_path / "party")
    profile = {"rig_id": 1, "rig_created_at": "test"}
    root = rig_root(1, 1, "test")

    def pick(kind, value, filt, header_filter=None):
        path = tmp_path / f"{kind}-{filt or 'none'}-{value}.fits"
        header = fits.Header()
        if header_filter:
            header["FILTER"] = header_filter
        if kind == "flat":
            header["IMAGETYP"] = "Flat Field"
        frame = np.full((2, 3), value, dtype=np.float32) if kind != "flat" else np.array([[10, 20, 30]] * 2, dtype=np.float32)
        fits.writeto(path, frame, header, overwrite=True)
        with path.open("rb") as stream:
            save_selection(root, kind, filt, "local", True, [UploadFile(stream, filename=path.name)])

    def apply(filter_name):
        path = tmp_path / f"light-{filter_name or 'none'}.fits"
        fits.writeto(path, constant(100), fits.Header({"FILTER": filter_name, "EXPTIME": 30}), overwrite=True)
        cal, applied, synthetic, _, warnings = session._calibration_for_light("1", "default", path, profile)
        assert cal.manual and not synthetic
        return applied, cal.apply(constant(100)), warnings

    pick("flat", 0, "", "L")
    applied, image, warnings = apply("L")
    assert applied == {"flat"}
    assert any("No filter" in warning and "no set saved for L" in warning for warning in warnings)
    np.testing.assert_array_equal(image, np.array([[200, 100, np.float32(100) / np.float32(1.5)]] * 2, dtype=np.float32))

    pick("bias", 20, "Ha")
    applied, image, warnings = apply("Ha")
    assert applied == {"bias"}
    assert any(warning == "Calibration set: HA." for warning in warnings)
    np.testing.assert_array_equal(image, constant(80))

    from app.manual_calibration import selection_path
    selection_path(root, "flat", "").unlink()
    applied, image, warnings = apply("OIII")
    assert applied == set()
    assert any(warning.startswith("No calibration set for OIII") for warning in warnings)
    np.testing.assert_array_equal(image, constant(100))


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
    assert "(light - dark, or bias if no dark)" in result.stdout
    assert "Applied bias, dark, darkflat, flat" in result.stdout
    preview = tmp_path / "before_after.png"
    assert preview.is_file() and preview.read_bytes().startswith(b"\x89PNG")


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
