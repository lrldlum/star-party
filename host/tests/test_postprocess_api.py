"""Host API for the per-party Live View post-process toggles."""

from __future__ import annotations

import json

from host.tests.test_routes import _auth, _client


def test_status_is_ok_before_a_party_is_open(tmp_path, monkeypatch):
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    client = _auth(_client(tmp_path))
    status = client.get("/host/api/status")
    assert status.status_code == 200, status.text
    assert status.json()["party"] is None


def test_postprocess_is_stored_per_party_and_rejects_a_bad_strength(tmp_path, monkeypatch):
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    bare = _client(tmp_path)
    assert bare.get("/host/api/party/postprocess").status_code == 401

    client = _auth(_client(tmp_path))
    assert client.put("/host/api/party/postprocess", json={"view": "processed"}).status_code == 409

    created = client.put("/host/api/party", json={"name": "Friday", "target": "IC 342"})
    party_id = created.json()["party"]["id"]
    stack_id = created.json()["party"]["stack_id"]

    saved = client.put("/host/api/party/postprocess", json={
        "view": "processed",
        "every_n_frames": 4,
        "steps": {"gradient": {"enabled": True, "strength": 0.5}, "stretch": {"enabled": True, "arcsinh": True}},
    })
    assert saved.status_code == 200, saved.text
    body = saved.json()["postprocess"]
    assert body["view"] == "processed"
    assert body["party_id"] == party_id
    assert body["steps"]["gradient"]["strength"] == 0.5
    assert body["steps"]["stretch"]["arcsinh"] is True
    assert body["steps"]["stretch"]["enabled"] is True

    again = client.get("/host/api/party/postprocess").json()["postprocess"]
    assert again["view"] == "processed"
    on_disk = json.loads((tmp_path / "config.json").read_text())
    assert on_disk["postprocess_parties"][str(party_id)]["steps"]["gradient"]["enabled"] is True
    sidecar = tmp_path / "stacks" / stack_id / "postprocess.json"
    assert json.loads(sidecar.read_text())["view"] == "processed"

    bad = client.put("/host/api/party/postprocess", json={"steps": {"gradient": {"strength": 9}}})
    assert bad.status_code == 422
    assert client.get("/host/api/party/postprocess").json()["postprocess"]["steps"]["gradient"]["strength"] == 0.5

    status = client.get("/host/api/status").json()
    assert status["postprocess"]["view"] == "processed"
