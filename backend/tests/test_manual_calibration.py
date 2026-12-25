"""Manual rig calibration uses temporary frame files and the real rig and stack APIs."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from fastapi import UploadFile

from app import db, engine_routes
from app.engine import synth
from app.manual_calibration import differences, require_under, save_selection, selections
from engine_helpers import SKY, justin_rig
from test_rigs import A, J, JUSTIN, client  # noqa: F401
from test_stack_api import _who


@pytest.mark.parametrize("path", [
    "../Flat/frame.fit", "Autorun/Flat/../Dark/frame.fit", "Autorun/Flat/Windows/frame.fit",
    "Autorun/Flat/System32/frame.fit", "Autorun/Flat/./frame.fit", "/Autorun/Flat/frame.fit",
    "Autorun/Flatness/frame.fit", "Autorun/Flat//frame.fit", "Autorun/Flat/frame.fit:stream",
    "Autorun/Flat/Frame.fit.", r"Autorun\Flat\frame.fit", "Autorun/Flat/%2e%2e/frame.fit",
])
def test_paths_must_remain_under_selected_root(path):
    with pytest.raises(ValueError):
        require_under(path, "Autorun/Flat")
    assert require_under("Autorun/Flat/Ha/frame.fit", "Autorun/Flat/Ha") == "frame.fit"


@pytest.mark.parametrize(("key", "value", "message"), [
    ("shape", [399, 300], "dimensions"), ("xbin", 2, "horizontal binning"),
    ("ybin", 2, "vertical binning"), ("gain", 200, "gain"), ("offset", 4, "offset"),
    ("temp", -5, "sensor temperature"), ("filter", "OIII", "filter"),
])
def test_manual_flats_compare_light_metadata(key, value, message):
    light = {"shape": [400, 300], "xbin": 1, "ybin": 1, "gain": 100, "offset": 50,
             "temp": -10, "filter": "HA", "camera": "CMOS"}
    assert differences("flat", light, light) == ([], [])
    errors, missing = differences("flat", {**light, key: value}, light)
    assert len(errors) == 1 and errors[0].startswith(message)
    assert not missing
    errors, missing = differences("flat", {**light, "gain": None}, light)
    assert not errors and missing == ["gain unavailable"]


@pytest.mark.parametrize(("extension", "lzw"), [("xisf", False), ("tiff", False), ("tiff", True)])
def test_local_image_formats(tmp_path, extension, lzw):
    image = np.arange(120, dtype=np.uint16).reshape(10, 12) + 300
    path = tmp_path / ("master." + extension)
    if extension == "xisf":
        from xisf import XISF
        XISF.write(str(path), image[..., None])
    elif lzw:
        from PIL import Image
        Image.fromarray(image).save(path, compression="tiff_lzw")
    else:
        import tifffile
        tifffile.imwrite(path, image)
    with path.open("rb") as source:
        record = save_selection(tmp_path / "rig", "flat", "L", "local", True, [UploadFile(source, filename=path.name)])
    assert record["metadata"][0]["shape"] == [12, 10]
    assert record["master"] is True
    assert selections(tmp_path / "rig") == [record]


def test_manual_asiair_flats_calibrate_only_the_assigned_rig_and_filter(client, tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "BACKGROUND_INTEGRATE", False)
    monkeypatch.setattr(engine_routes, "stacks_root", lambda: tmp_path / "stacks")
    monkeypatch.setattr("app.manual_calibration.get_settings", lambda: type("Settings", (), {"data_dir": tmp_path})())
    monkeypatch.setattr(db, "session", client.Session)
    client.app.include_router(engine_routes.router)
    client.app.dependency_overrides[engine_routes.current_member] = _who

    rig_id = client.post("/api/me/rigs", json=JUSTIN, headers=J).json()["id"]
    other_id = client.post("/api/me/rigs", json={**JUSTIN, "name": "Other rig"}, headers=J).json()["id"]
    base = f"/api/me/rigs/{rig_id}/calibration"
    assert client.get(base, headers=J).json() == {"selections": []}
    assert client.get(base, headers=A).status_code == 404

    camera = justin_rig(vignetting=0.55)
    share_dir = tmp_path / "share"
    remote = synth.write_asiair_fits(share_dir / "Autorun/Flat/Ha/Flat_Ha_1s_001.fit",
                                    synth.make_flat(camera, index=1), camera, "Flat", 1.0, filter_name="Ha")
    original = remote.read_bytes()
    synth.write_asiair_fits(remote.with_name("Flat_Ha_1s_002.fit"),
                            synth.make_flat(camera, index=2), camera, "Flat", 1.0, filter_name="Ha")
    with remote.open("rb") as stream:
        response = client.put(base + "/flat", data={"source": "asiair", "filter_name": "Ha"},
                              files={"files": (remote.name, stream, "application/fits")}, headers=J)
    assert response.status_code == 200, response.text
    assert response.json()["files"] == [remote.name]
    invalid = client.put(base + "/flat", data={"source": "local", "filter_name": "Ha"},
                         files={"files": ("bad.fits", b"bad data", "application/fits")}, headers=J)
    assert invalid.status_code == 422
    traversal = client.put(base + "/flat", data={"source": "local", "filter_name": "Ha"},
                           files={"files": ("../flat.fit", original, "application/fits")}, headers=J)
    assert traversal.status_code == 422
    assert client.get(base, headers=J).json()["selections"] == [response.json()]
    assert remote.read_bytes() == original and len(list(remote.parent.iterdir())) == 2
    assert client.get(f"/api/me/rigs/{other_id}/calibration", headers=J).json() == {"selections": []}

    warnings = client.post(base + "/flat/check", json={"filter_name": "Ha", "lights": [{"shape": [125, 125]}]}, headers=J)
    assert warnings.status_code == 200 and any("dimensions differs" in w for w in warnings.json()["warnings"])

    def stack(rid: int, filter_name: str, directory: Path):
        sid = client.post("/api/stacks", json={}, headers=J).json()["id"]
        assert client.post(f"/api/stacks/{sid}/join", json={"rig_id": rid}, headers=J).status_code == 200
        for i in range(2):
            data = synth.make_light(SKY, camera, 60.0, (i * 2.0, 0), index=i)
            path = synth.write_asiair_fits(directory / f"light-{i}.fit", data, camera,
                                          exptime=60.0, sky=SKY, index=i, filter_name=filter_name)
            with path.open("rb") as file:
                response = client.post(f"/api/stacks/{sid}/subs", headers=J, data={"rig_id": rid},
                                       files={"file": (path.name, file, "application/fits")})
            assert response.status_code == 200, response.text
            sub = response.json()["sub"]
            assert sub["status"] == "accepted", sub["reason"]
        return sub, np.load(tmp_path / "stacks" / sid / "outputs" / "master_linear.npy")

    sub, calibrated = stack(rig_id, "Ha", tmp_path / "ha")
    assert sub["calibrated"] == ["flat"]
    assert calibrated.dtype == np.float32 and calibrated.ndim == 3 and calibrated.size
    sub, other = stack(other_id, "Ha", tmp_path / "other")
    assert sub["calibrated"] == []
    assert other.dtype == np.float32 and other.shape == calibrated.shape
    sub, oiii = stack(rig_id, "OIII", tmp_path / "oiii")
    assert sub["calibrated"] == []
    assert oiii.dtype == np.float32 and oiii.shape == calibrated.shape
    assert client.delete(base + "/flat", params={"filter_name": "ha"}, headers=J).status_code == 204
    assert client.get(base, headers=J).json() == {"selections": []}
