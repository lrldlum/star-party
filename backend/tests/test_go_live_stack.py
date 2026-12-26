"""Go Live creates the party stack so frames are not left waiting for a manual stack."""

from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.engine.session import StackSession
from app.party_logic import ensure_live_party_stack, find_party_stack_id
from engine_helpers import justin_rig, write_lights

pytest_plugins = ["test_party_multi"]


def _live(client, auth, who="Justin", **body):
    payload = {"target": {"name": "M42", "ra": 83.82, "dec": -5.39}, **body}
    response = client.post("/api/parties", json=payload, headers=auth[who])
    assert response.status_code == 200, response.text
    return response.json()


def _stack_dirs(root):
    if not root.exists():
        return []
    return sorted(path for path in root.iterdir() if path.is_dir() and (path / "manifest.json").is_file())


def test_go_live_creates_the_party_stack(env):
    client, _old, auth, _Session, stacks = env
    party = _live(client, auth, name="Go Live night")
    stack = party.get("stack") or {}
    stack_id = stack.get("engine_stack_id")
    assert stack_id, party
    assert (stacks / stack_id / "manifest.json").is_file()
    manifest = json.loads((stacks / stack_id / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["party_id"] == party["id"]
    assert str(manifest["members"])  # host joined
    room = client.get(f"/api/parties/{party['id']}", headers=auth["Justin"]).json()["party"]
    assert room["stack"]["engine_stack_id"] == stack_id
    listed = client.get("/api/parties", headers=auth["Justin"]).json()["parties"]
    mine = next(row for row in listed if row["id"] == party["id"])
    assert (mine.get("stack") or {}).get("engine_stack_id") == stack_id


def test_voting_party_does_not_create_a_stack_until_it_goes_live(env):
    client, _old, auth, _Session, stacks = env
    before = {path.name for path in _stack_dirs(stacks)}
    voted = client.post("/api/parties", json={"voting": True, "name": "Vote first"}, headers=auth["Justin"])
    assert voted.status_code == 200, voted.text
    body = voted.json()
    assert body["status"] == "voting"
    assert not (body.get("stack") or {}).get("engine_stack_id")
    assert {path.name for path in _stack_dirs(stacks)} == before

    closed = client.post(f"/api/parties/{body['id']}/close-voting", headers=auth["Justin"])
    assert closed.status_code == 200, closed.text
    live = closed.json()
    assert live["status"] == "live"
    stack_id = (live.get("stack") or {}).get("engine_stack_id")
    assert stack_id
    assert (stacks / stack_id / "manifest.json").is_file()


def test_ensure_live_party_stack_is_idempotent_across_repeats_and_restarts(env):
    client, _old, auth, Session, stacks = env
    party = _live(client, auth, name="Idempotent night")
    first = (party.get("stack") or {}).get("engine_stack_id")
    assert first
    with Session() as db:
        from app.models import Party

        row = db.get(Party, party["id"])
        again = ensure_live_party_stack(db, row)
        third = ensure_live_party_stack(db, row)
    assert again == first
    assert third == first
    assert find_party_stack_id(party["id"]) == first
    owned = []
    for path in _stack_dirs(stacks):
        data = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
        if data.get("party_id") == party["id"]:
            owned.append(path.name)
    assert owned == [first]

    # A restart re-reads the same on-disk stack instead of opening another.
    restarted = find_party_stack_id(party["id"])
    assert restarted == first
    room = client.get(f"/api/parties/{party['id']}", headers=auth["Justin"]).json()["party"]
    assert room["stack"]["engine_stack_id"] == first


def test_frames_ingest_right_after_go_live_without_manual_stack_create(env, monkeypatch, tmp_path):
    client, _old, auth, Session, stacks = env
    monkeypatch.setattr("app.db.session", Session)
    party = _live(client, auth, name="Ingest night")
    stack_id = (party.get("stack") or {}).get("engine_stack_id")
    assert stack_id

    from app import engine_routes

    app = FastAPI()
    app.include_router(engine_routes.router)
    stacks_api = TestClient(app)
    lights = write_lights(tmp_path / "lights", justin_rig(), 1)
    with open(lights[0], "rb") as handle:
        uploaded = stacks_api.post(
            f"/api/stacks/{stack_id}/subs",
            files={"file": (lights[0].name, handle, "application/fits")},
            headers=auth["Justin"],
            data={"rig": "asiair"},
        )
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["sub"]["status"] in {"accepted", "rejected", "failed", "flagged"}
    session = StackSession(stacks / stack_id)
    assert session.m["subs"], "the light never reached the stack that Go Live created"


def test_target_change_opens_a_fresh_stack_for_the_new_field(env):
    client, _old, auth, _Session, stacks = env
    party = _live(client, auth, name="Retarget night")
    first = (party.get("stack") or {}).get("engine_stack_id")
    assert first
    changed = client.patch(
        f"/api/parties/{party['id']}",
        json={"target": {"name": "M13", "ra": 250.42, "dec": 36.46}},
        headers=auth["Justin"],
    )
    assert changed.status_code == 200, changed.text
    body = changed.json()
    second = (body.get("stack") or {}).get("engine_stack_id")
    assert second and second != first
    retired = [row.get("engine_stack_id") for row in body.get("previous_stacks") or []]
    assert first in retired
    assert json.loads((stacks / first / "manifest.json").read_text(encoding="utf-8")).get("party_id") is None
    assert json.loads((stacks / second / "manifest.json").read_text(encoding="utf-8"))["party_id"] == party["id"]
