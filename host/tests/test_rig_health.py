"""Host telemetry and party routes carry real per-member rig health, not sample numbers."""

from __future__ import annotations

from datetime import timedelta

from host.tests.test_gui_flow import _client, _open
from host.tests.test_party_telemetry import _iso, _seed


def test_host_and_member_telemetry_include_rig_health_fields(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    root = tmp_path / "home" / "data" / "stacks" / party["stack_id"]
    seeded = _seed(root)
    body = client.get("/host/api/party/telemetry").json()
    alex = next(row for row in body["array"] if row["name"] == "Alex")
    assert alex["frames_accepted"] == 2
    assert alex["frames_received"] == 3
    assert alex["health"] == "active"
    assert alex["last_frame_received_at"] == _iso(seeded["now"] - timedelta(seconds=5))
    assert "hfr_latest_px" in alex and "hfr_median_px" in alex
    assert body["rig_health"]
    host_health = next(row for row in body["rig_health"] if row["name"] == "Alex")
    assert host_health["frames_accepted"] == alex["frames_accepted"]
    assert host_health["health"] == "active"
    pat = next(row for row in body["rig_health"] if row["name"] == "Pat")
    assert pat["health"] == "idle"
    assert pat["frames_received"] == 0

    created = client.post("/host/api/invites", json={"label": "Guest", "max_uses": 2})
    assert created.status_code == 201, created.text
    joined = client.post("/join", data={"invite": created.json()["token"]}, follow_redirects=False)
    assert joined.status_code == 302, joined.text
    member = client.get(f"/api/parties/{party['id']}/telemetry")
    assert member.status_code == 200, member.text
    member_body = member.json()
    host_again = client.get("/host/api/party/telemetry").json()
    assert member_body["rig_health"] == host_again["rig_health"]
    member_alex = next(row for row in member_body["rig_health"] if row["name"] == "Alex")
    assert member_alex["health"] == "active"
    assert member_alex["frames_received"] == 3
    assert member_body["array"][0]["health"] in {"active", "slow", "stale", "idle"}

    party_body = client.get(f"/api/parties/{party['id']}").json()
    assert party_body["rig_health"]
    assert party_body["party"]["rig_health"] == party_body["rig_health"]
    names = {row["name"] for row in party_body["rig_health"]}
    assert "Alex" in names and "Pat" in names
    alex_party = next(row for row in party_body["rig_health"] if row["name"] == "Alex")
    assert alex_party["frames_received"] == 3
    assert alex_party["health"] == "active"


def test_party_websocket_hello_includes_rig_health(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    root = tmp_path / "home" / "data" / "stacks" / party["stack_id"]
    _seed(root)
    created = client.post("/host/api/invites", json={"label": "Guest", "max_uses": 2})
    assert created.status_code == 201, created.text
    joined = client.post("/join", data={"invite": created.json()["token"]}, follow_redirects=False)
    assert joined.status_code == 302, joined.text
    cookie = "; ".join(f"{item.name}={item.value}" for item in client.cookies.jar)
    with client.websocket_connect(f"/ws/parties/{party['id']}", headers={"cookie": cookie}) as ws:
        hello = ws.receive_json()
    assert hello.get("hello") is True
    assert isinstance(hello.get("rig_health"), list)
    alex = next(row for row in hello["rig_health"] if row["name"] == "Alex")
    assert alex["frames_accepted"] == 2
    assert alex["frames_received"] == 3
    assert alex["health"] == "active"
    assert alex["last_frame_at"]
