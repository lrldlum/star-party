"""Per-frame-type ASIAIR folders (app/asiair_paths.py) in the host pull: which share and folder are scanned.

In-process SMB (DirShare behind FakeTransport), like test_asiair_drive_folder.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from host.asiair import paths as frame_paths
from host.asiair.share import DirShare
from host.asiair.tests.support import NOW, MemorySink, wait_until, write_fits
from host.tests.test_asiair_drive_folder import _source
from host.tests.test_routes import _auth, _client


def _fits(path: Path, kind: str, pattern: int, mtime: float = NOW - 20) -> None:
    write_fits(path, image_type=kind, naxis1=8, naxis2=8, pattern=pattern, mtime=mtime)


def test_scan_plan_defaults_and_chosen_slots():
    shares = ["EMMC Images", "Udisk Images"]
    default = frame_paths.scan_plan({}, shares, "EMMC Images")
    assert default[0] == ("EMMC Images", "Autorun/Light")
    assert all(share == "EMMC Images" for share, _ in default)
    paths = {"light": {"drive": "emmc", "folder": "MyLights"}, "dark": {"drive": "usb", "folder": "Cal/Darks"},
             "flat": {"drive": "usb", "folder": "Cal/Flats"}, "bias": {"drive": "usb", "folder": "Cal/Bias"}}
    plan = frame_paths.scan_plan(paths, shares, "EMMC Images")
    assert plan == [("EMMC Images", "MyLights"), ("Udisk Images", "Cal/Darks"), ("Udisk Images", "Cal/Flats"), ("Udisk Images", "Cal/Bias")]
    assert not any(root.startswith("Autorun") for _, root in plan)  # nothing hard-coded once every slot is set
    # USB unplugged: its slots are reported missing and not scanned.
    assert frame_paths.missing_slots(paths, ["EMMC Images"]) == ["dark", "flat", "bias"]
    assert frame_paths.scan_plan(paths, ["EMMC Images"], "EMMC Images") == [("EMMC Images", "MyLights")]


def test_lights_from_the_chosen_usb_folder_and_calibration_from_usb_folders(tmp_path: Path):
    emmc, usb = tmp_path / "emmc", tmp_path / "usb"
    _fits(emmc / "Autorun/Light/M42" / "Light_emmc_default.fit", "Light", 1)
    _fits(usb / "Sessions/Dec7" / "Light_usb_chosen.fit", "Light", 2)
    _fits(usb / "Autorun/Light/M42" / "Light_usb_default.fit", "Light", 3)
    _fits(usb / "Cal/D" / "img_0001.fit", "Dark", 4)
    _fits(usb / "Cal/F" / "img_0002.fit", "Flat", 5)
    _fits(usb / "Cal/B" / "img_0003.fit", "Bias", 6)
    source = _source(tmp_path, {"EMMC Images": DirShare(emmc), "Udisk Images": DirShare(usb)})
    source.set_import(drive="onboard", folder=None, target="M42", party_start=None, paths={
        "light": {"drive": "usb", "folder": "Sessions/Dec7"},
        "dark": {"drive": "usb", "folder": "Cal/D"},
        "flat": {"drive": "usb", "folder": "Cal/F"},
        "bias": {"drive": "usb", "folder": "Cal/B"},
    })
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) >= 1 and source.status().frames_skipped_calibration >= 3,
                   detail=f"not pulled; {source.status()}")
        assert {f.name for f in sink.frames} == {"Light_usb_chosen.fit"}
        assert source.status().share == "Udisk Images"
        view = source.import_view()
        assert view["paths"]["light"] == {"drive": "usb", "folder": "Sessions/Dec7"}
        assert view["folder"] == "Sessions/Dec7"
        assert view["missing_paths"] == []
    finally:
        source.stop()


def test_lights_on_emmc_and_calibration_on_usb_are_both_found(tmp_path: Path):
    emmc, usb = tmp_path / "emmc", tmp_path / "usb"
    _fits(emmc / "Autorun/Light/M42" / "Light_a.fit", "Light", 1)
    _fits(usb / "MyDarks" / "Dark_300s.fit", "Dark", 2)
    _fits(usb / "MyDarks" / "stray_light.fit", "Light", 3)  # a light in a calibration folder on another drive is not pulled
    source = _source(tmp_path, {"EMMC Images": DirShare(emmc), "Udisk Images": DirShare(usb)})
    source.set_import(drive="onboard", folder=None, target=None, party_start=None,
                      paths={"dark": {"drive": "usb", "folder": "MyDarks"}})
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) >= 1 and source.status().frames_skipped_calibration >= 1,
                   detail=f"not pulled; {source.status()}")
        assert {f.name for f in sink.frames} == {"Light_a.fit"}
        assert source.status().share == "EMMC Images"
    finally:
        source.stop()


def test_no_setting_keeps_the_old_autorun_walk(tmp_path: Path):
    emmc = tmp_path / "emmc"
    _fits(emmc / "Autorun/Light/M42" / "Light_a.fit", "Light", 1)
    source = _source(tmp_path, {"EMMC Images": DirShare(emmc)})
    source.set_import(drive=None, folder=None, target=None, party_start=None, paths=None)
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) >= 1, detail=f"not pulled; {source.status()}")
        assert {f.name for f in sink.frames} == {"Light_a.fit"}
    finally:
        source.stop()


@pytest.fixture()
def host_db(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import app.db as appdb
    from app.models import User

    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    appdb.Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(appdb, "session", Session)
    db = Session()
    db.add(User(email="host@localhost", password_hash="!", display_name="Host"))
    db.commit()
    db.close()
    return Session


def test_host_route_persists_and_reaches_the_puller(tmp_path: Path, host_db):
    client = _client(tmp_path)
    _auth(client)
    seen = {}
    client.state.asiair.set_import = lambda **kw: seen.update(kw) or {}
    assert client.get("/host/api/asiair/paths").json()["paths"]["light"] is None
    put = client.put("/host/api/asiair/paths", json={"light": {"drive": "usb", "folder": "Lights"}, "flat": {"drive": "usb", "folder": "Flats"}})
    assert put.status_code == 200, put.text
    assert put.json()["paths"]["flat"] == {"drive": "usb", "folder": "Flats"}
    # The change went straight to the ASIAIR pull (same listener the /api/me route fires).
    assert seen.get("paths", {}).get("light") == {"drive": "usb", "folder": "Lights"}
    again = client.get("/host/api/asiair/paths").json()["paths"]
    assert again["light"] == {"drive": "usb", "folder": "Lights"}
    assert client.put("/host/api/asiair/paths", json={"light": {"drive": "tape"}}).status_code == 422
    client.cookies.clear()
    assert client.get("/host/api/asiair/paths").status_code == 401
