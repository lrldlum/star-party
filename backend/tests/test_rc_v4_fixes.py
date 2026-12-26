"""RC v4 regression: quarantined calibration frames must not leave an 'Unknown camera' tile."""
from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import engine_routes
from engine_helpers import friend_rig, justin_rig, write_calibration
from test_stack_api import H, _who


def _client(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setattr(engine_routes, "RECALIBRATE_SYNC", True)
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def _post(client, sid, kind, paths):
    files = [("files", (p.name, p.read_bytes(), "application/fits")) for p in paths]
    return client.post(f"/api/stacks/{sid}/calibration", data={"kind": kind, "rig": "asiair"}, files=files, headers=H("1"))


def _scenario(tmp_path, monkeypatch, kind, key):
    from app.party_calibration import assess, read_party_frames
    client = _client(tmp_path, monkeypatch)
    sid = client.post("/api/stacks", json={}, headers=H("1")).json()["id"]
    s = engine_routes._open(sid)
    odd = write_calibration(tmp_path / "o", friend_rig(), n=1)[key]
    good = write_calibration(tmp_path / "g", justin_rig(), n=3)[key]
    r1 = _post(client, sid, kind, odd)
    assert r1.status_code in (200, 422), r1.text
    raw = next((s.root / "calib").glob("*/*/raw"))
    if r1.status_code == 422 or not list((raw / kind).glob("*.fits")):
        # size check refused it: plant it on disk as an older build would have stored it
        (raw / kind).mkdir(parents=True, exist_ok=True)
        (raw / kind / "0000.fits").write_bytes(odd[0].read_bytes())
        idx = raw / "frames.json"
        entries = json.loads(idx.read_text()) if idx.exists() else []
        entries.append({"kind": kind, "file": f"{kind}/0000.fits", "filename": odd[0].name})
        idx.write_text(json.dumps(entries))
    r2 = _post(client, sid, kind, good)
    assert r2.status_code == 200, r2.text
    member, rig = raw.parent.parent.name, raw.parent.name
    with engine_routes._lock(sid):
        engine_routes._rebuild_calibration(sid, member, rig)
    s = engine_routes._open(sid)
    with s._locked():
        s.m["party_id"] = 77
    assert list((raw / "quarantine" / kind).glob("*.fits")), "odd frame should be quarantined"
    entries = json.loads((raw / "frames.json").read_text())
    for e in entries:
        assert (raw / e["file"]).is_file(), e
    members = [{"id": 1, "display_name": "QA", "camera": None, "rig": "asiair"}]
    frames, lights = read_party_frames(77, members)
    assert frames and all(f["camera"] != "Unknown camera" for f in frames), frames
    summary = assess(members, frames, lights)
    names = [c["camera"] for c in summary["cameras"]]
    assert "Unknown camera" not in names, names
    # stale index entry whose file is gone (older data) is skipped too
    entries.append({"kind": kind, "file": f"{kind}/0099.fits", "filename": "gone.fits"})
    (raw / "frames.json").write_text(json.dumps(entries))
    frames, lights = read_party_frames(77, members)
    summary = assess(members, frames, lights)
    assert "Unknown camera" not in [c["camera"] for c in summary["cameras"]]
    assert all(f["camera"] != "Unknown camera" for f in frames)


def test_quarantined_dark_leaves_no_unknown_camera(tmp_path, monkeypatch):
    _scenario(tmp_path, monkeypatch, "dark", "darks")


def test_quarantined_bias_leaves_no_unknown_camera(tmp_path, monkeypatch):
    _scenario(tmp_path, monkeypatch, "bias", "bias")


def test_failure_banner_copy_is_clean():
    from app.engine.calibration import CalibrationError
    text = engine_routes._calibration_failure_text("nope", "1", "asiair",
                                                   CalibrationError("calibration frames differ in size: (480, 640) vs (960, 1280)"))
    assert "CalibrationError" not in text
    assert "failed" not in text.lower()
    assert "640×480" in text and "1280×960" in text, text
