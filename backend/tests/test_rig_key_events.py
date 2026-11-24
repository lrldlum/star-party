"""Plan step 3: one engine rig key per member + database rig (F2), ordered event numbers (F6) and the jobs endpoint."""

from __future__ import annotations

import threading

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from app import engine_routes
from app.engine.session import StackSession

from engine_helpers import justin_rig, write_calibration, write_lights


def _who(request: Request) -> dict:
    uid = request.headers.get("x-test-user")
    if not uid:
        raise HTTPException(401, "Sign in first.")
    return {"id": uid, "name": uid.title()}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))

    def snap(who, rig_id):
        if rig_id in (12, 13) and who["id"] == "justin":
            return {"rig_id": rig_id, "name": f"Rig {rig_id}", "camera": "ZWO ASI2600MC Pro", "color": "osc",
                    "telescope": "RedCat 51", "binning": 1, "image_scale_arcsec_px": 3.1, "fov_deg": [5.4, 3.6],
                    "effective_focal_mm": 250.0, "binned_px": [6248, 4176]}
        if rig_id:
            raise HTTPException(404, "No such rig")
        return None

    monkeypatch.setattr(engine_routes, "rig_snapshot_for", snap)
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def H(u):
    return {"x-test-user": u}


def _sid(client):
    return client.post("/api/stacks", json={"name": "t"}, headers=H("justin")).json()["id"]


def test_rig_key_rules(tmp_path):
    s = StackSession.create(tmp_path / "s1", name="x")
    s.join("4", "J")
    assert s.rig_key("4", "asiair", None) == "asiair"  # no database rig: the phone's string, as before
    assert s.rig_key("4", None, None) == "default"
    assert s.rig_key("4", "asiair", 12) == "rig12"
    assert s.rig_key("4", "something-else", 12) == "rig12"  # stable once chosen
    assert s.rig_key("4", "asiair", 13) == "rig13"
    assert s.rig_key("5", "asiair", 12) == "rig12"  # per member
    assert StackSession(tmp_path / "s1").m["rig_keys"] == {"4": {"12": "rig12", "13": "rig13"}, "5": {"12": "rig12"}}


def test_rig_key_keeps_a_legacy_key_live_at_deploy(tmp_path):
    """A stack that was live when this shipped: Justin's masters are under 'asiair'. His next light with rig_id must
    still use them, not start an empty rig12 folder."""
    s = StackSession.create(tmp_path / "s2", name="x")
    s.join("4", "J")
    with s._locked():
        s.m["calibration"]["4"] = {"asiair": {"flat": True, "dark": True, "bias": True, "generation": 1}}
    assert s.rig_key("4", "asiair", 12) == "asiair"
    assert s.rig_key("4", "asiair", 13) == "rig13"  # the legacy key is taken by rig 12 now


def test_light_and_calibration_share_the_rig_key(client, tmp_path):
    sid = _sid(client)
    cal = write_calibration(tmp_path / "cal", justin_rig(), n=3)
    for path in cal["darks"][:2]:
        with open(path, "rb") as fh:
            r = client.post(f"/api/stacks/{sid}/calibration", data={"kind": "dark", "rig": "asiair", "rig_id": "12"},
                            files={"files": (path.name, fh, "application/fits")}, headers=H("justin"))
        assert r.status_code == 200, r.text
        assert r.json()["rig"] == "rig12"
    light = write_lights(tmp_path / "l", justin_rig(), 1)[0]
    with open(light, "rb") as fh:
        sub = client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair", "rig_id": "12"},
                          files={"file": (light.name, fh, "application/fits")}, headers=H("justin")).json()["sub"]
    assert sub["rig"] == "rig12" and "dark" in sub["calibrated"]  # the rig's darks met its light
    with open(light, "rb") as fh:  # someone else's rig id: 404, nothing stored
        r = client.post(f"/api/stacks/{sid}/calibration", data={"kind": "dark", "rig_id": "12"},
                        files={"files": (light.name, fh, "application/fits")}, headers=H("amy"))
    assert r.status_code in (403, 404)


def test_free_string_rig_still_works(client, tmp_path):
    sid = _sid(client)
    light = write_lights(tmp_path / "l", justin_rig(), 1)[0]
    with open(light, "rb") as fh:
        sub = client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair"},
                          files={"file": (light.name, fh, "application/fits")}, headers=H("justin")).json()["sub"]
    assert sub["rig"] == "asiair"


def test_event_seq_strictly_increasing_across_threads_and_reopen(tmp_path):
    s = StackSession.create(tmp_path / "s3", name="x")
    got, lock = [], threading.Lock()

    def bump():
        for _ in range(50):
            v = StackSession(tmp_path / "s3").next_event_seq()
            with lock:
                got.append(v)
    ts = [threading.Thread(target=bump) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(got) == list(range(1, 201))  # no duplicates, no gaps
    assert StackSession(tmp_path / "s3").event_seq() == 200


def test_seq_inside_a_manifest_lock_does_not_deadlock(tmp_path):
    s = StackSession.create(tmp_path / "s4", name="x")
    done = []

    def inner():
        with s._locked():
            done.append(StackSession(tmp_path / "s4").next_event_seq())
    t = threading.Thread(target=inner)
    t.start()
    t.join(5)
    assert done == [1]


def test_party_events_carry_seq(client, monkeypatch, tmp_path):
    from app import party_hub
    sent = []
    monkeypatch.setattr(party_hub.hub, "publish", lambda pid, payload: sent.append(payload))
    sid = client.post("/api/stacks", json={"name": "t", "party_id": 77}, headers=H("justin")).json()["id"]
    s = StackSession(engine_routes.stacks_root() / sid)
    if s.m.get("party_id") is None:
        with s._locked():
            s.m["party_id"] = 77
    engine_routes._notify_party(sid, "stack")
    engine_routes._notify_party(sid, "sub", status="accepted")
    engine_routes._push_preview(StackSession(engine_routes.stacks_root() / sid))
    assert [p["seq"] for p in sent] == [1, 2, 3] and sent[1]["status"] == "accepted"


def test_jobs_endpoint(client, tmp_path):
    sid = _sid(client)
    assert client.get(f"/api/stacks/{sid}/jobs", headers=H("amy")).status_code == 403  # members only
    j = client.get(f"/api/stacks/{sid}/jobs", headers=H("justin")).json()
    assert j["jobs"] == [] and j["seq"] == 0 and j["stopping"] is False
    key = (sid, "justin", "rig12")
    with engine_routes._recal_lock:
        engine_routes._recal_state[key] = {"pending": True, "running": False}
    with engine_routes._integrate_state_lock:
        engine_routes._integrate_state[sid] = {"pending": "abc", "running": True}
    try:
        jobs = client.get(f"/api/stacks/{sid}/jobs", headers=H("justin")).json()["jobs"]
        assert {"kind": "calibration", "phase": "recalibrate", "member": "justin", "rig": "rig12", "state": "queued"} in jobs
        assert {"kind": "restack", "phase": "restack", "state": "running"} in jobs
    finally:
        with engine_routes._recal_lock:
            engine_routes._recal_state.pop(key, None)
        with engine_routes._integrate_state_lock:
            engine_routes._integrate_state.pop(sid, None)
