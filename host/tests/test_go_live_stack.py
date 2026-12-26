"""F99-7: Go Live opens the stack so pulled ASIAIR frames do not sit in the spool."""

from __future__ import annotations

from pathlib import Path

from host.tests.test_gui_flow import _client, _stamp_after_party


def _desktop_token(client):
    signed = client.post(
        "/api/auth/desktop",
        json={"key": client.host_key},
        headers={"X-StarParty-Desktop": "1"},
    )
    assert signed.status_code == 200, signed.text
    return signed.json()["token"]


def test_go_live_creates_stack_and_pulled_frames_ingest_immediately(tmp_path, monkeypatch):
    from host.asiair import create_source
    from host.asiair.tests.support import FAST, write_fits
    from host.platform.fake import FakePlatform

    client = _client(tmp_path, monkeypatch)
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    token = _desktop_token(client)
    auth = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/parties",
        json={"name": "Go Live pull", "target": {"name": "M42", "ra": 83.822, "dec": -5.391}},
        headers=auth,
    )
    assert created.status_code == 200, created.text
    party = created.json()
    stack_id = (party.get("stack") or {}).get("engine_stack_id")
    assert stack_id, party
    room = client.get(f"/api/parties/{party['id']}", headers=auth).json()["party"]
    assert room["stack"]["engine_stack_id"] == stack_id

    folder = tmp_path / "usb" / "Autorun" / "Light" / "M42"
    light = folder / "Light_M42_60.0s_Bin1_gain100_0001.fit"
    write_fits(light, naxis1=16, naxis2=16, pattern=4)
    status = client.get("/host/api/status").json()
    started = (status.get("party") or {}).get("created_at")
    assert started, status
    _stamp_after_party(light, {"created_at": started})

    data = tmp_path / "home" / "data"
    client.host_state.asiair = create_source(
        {**FAST, "folder_fallback": str(tmp_path / "usb"), "manual_only": True},
        FakePlatform(),
        data,
        tmp_path / "home",
    )
    connected = client.post("/host/api/asiair/connect", json={})
    assert connected.status_code == 202, connected.text
    source = client.host_state.asiair
    try:
        assert source.wait_until(lambda snap: snap.frames_pulled >= 1), "the puller did not pull a frame"
        assert client.host_state.frame_sink.wait_until_uploaded(1), "the frame stayed in the spool after Go Live"
    finally:
        source.stop()
    status = client.get("/host/api/status").json()
    assert status["ingest"]["frames_pulled"] >= 1
    assert status["ingest"]["frames_uploaded"] >= 1
    assert status["party"]["stack_id"] == stack_id
    assert Path(data / "stacks" / stack_id / "manifest.json").is_file()


def test_repeated_go_live_and_restart_keep_the_same_stack(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    token = _desktop_token(client)
    auth = {"Authorization": f"Bearer {token}"}
    first = client.post(
        "/api/parties",
        json={"name": "Same stack", "target": {"name": "M42", "ra": 83.822, "dec": -5.391}},
        headers=auth,
    )
    assert first.status_code == 200, first.text
    stack_id = first.json()["stack"]["engine_stack_id"]
    party_id = first.json()["id"]

    again = client.put("/host/api/party", json={"name": "Same stack", "target": "M42"})
    assert again.status_code == 200, again.text
    assert again.json()["party"]["stack_id"] == stack_id
    room = client.get(f"/api/parties/{party_id}", headers=auth).json()["party"]
    assert room["stack"]["engine_stack_id"] == stack_id

    from app.db import session
    from app.models import Party
    from app.party_logic import ensure_live_party_stack

    db = session()
    try:
        row = db.get(Party, party_id)
        assert ensure_live_party_stack(db, row) == stack_id
        assert ensure_live_party_stack(db, row) == stack_id
    finally:
        db.close()

    restarted = _client(tmp_path, monkeypatch)
    assert restarted.post("/host/api/session", json={"key": restarted.host_key}).status_code == 200
    token = _desktop_token(restarted)
    room = restarted.get(f"/api/parties/{party_id}", headers={"Authorization": f"Bearer {token}"}).json()["party"]
    assert room["stack"]["engine_stack_id"] == stack_id
