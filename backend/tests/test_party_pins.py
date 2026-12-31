"""Live image pins: CRUD, bounds, sanitization, roles, and spectator read access."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import party_routes, spectator_routes
from app.db import Base
from app.models import Party, PartyMember, User, utcnow
from app.party_pins import NOTE_MAX, reset_pin_rate, sanitize_note
from app.security import user_token
from app.spectator import PRIVATE_KEYS, public_payload


@pytest.fixture()
def env(monkeypatch):
    reset_pin_rate()
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(party_routes, "session", Session)
    monkeypatch.setattr(spectator_routes, "session", Session)
    monkeypatch.setattr(party_routes, "maybe_close_voting", lambda db, party: party)
    db = Session()
    users = [
        User(email=f"{name.lower()}@example.com", password_hash="x", display_name=name)
        for name in ("Host", "Amy", "Casey", "Eve", "Sky")
    ]
    db.add_all(users)
    db.commit()
    party = Party(
        host_user_id=users[0].id, status="open", night_label="Pin night",
        vote_closes_at=utcnow() + timedelta(hours=2), name="Backyard Night",
    )
    db.add(party)
    db.commit()
    db.add_all([
        PartyMember(party_id=party.id, user_id=users[0].id, role="host"),
        PartyMember(party_id=party.id, user_id=users[1].id, role="contributor"),
        PartyMember(party_id=party.id, user_id=users[2].id, role="co-host"),
        PartyMember(party_id=party.id, user_id=users[4].id, role="spectator"),
    ])
    db.commit()
    app = FastAPI()
    app.include_router(party_routes.router)
    app.include_router(spectator_routes.router)
    client = TestClient(app)
    auth = {user.display_name: {"Authorization": f"Bearer {user_token(user.id)}"} for user in users}
    yield client, party.id, auth, Session
    db.close()
    reset_pin_rate()


def _drop(client, pid, auth, who, **body):
    payload = {"x": 0.25, "y": 0.75, "note": "Faint galaxy right here!", **body}
    return client.post(f"/api/parties/{pid}/pins", json=payload, headers=auth[who])


def test_sanitize_note_strips_markup_and_scripts():
    assert sanitize_note("  Check out this dust lane  ") == "Check out this dust lane"
    cleaned = sanitize_note('<script>alert(1)</script>Faint galaxy')
    assert "<" not in cleaned and "script" not in cleaned.lower()
    assert "Faint galaxy" in cleaned
    assert sanitize_note('<img src=x onerror=alert(1)>lane') == "lane"


def test_pin_crud_and_list(env):
    client, pid, auth, _Session = env
    empty = client.get(f"/api/parties/{pid}/pins", headers=auth["Amy"])
    assert empty.status_code == 200
    assert empty.json()["pins"] == []
    created = _drop(client, pid, auth, "Amy", color="cyan", icon="star")
    assert created.status_code == 200, created.text
    pin = created.json()
    assert pin["x"] == 0.25 and pin["y"] == 0.75
    assert pin["note"] == "Faint galaxy right here!"
    assert pin["author"] == "Amy" and pin["color"] == "cyan" and pin["icon"] == "star"
    assert pin["mine"] is True and pin["can_delete"] is True
    listed = client.get(f"/api/parties/{pid}/pins", headers=auth["Host"]).json()["pins"]
    assert len(listed) == 1 and listed[0]["id"] == pin["id"]
    gone = client.delete(f"/api/parties/{pid}/pins/{pin['id']}", headers=auth["Amy"])
    assert gone.status_code == 200 and gone.json()["ok"] is True
    assert client.get(f"/api/parties/{pid}/pins", headers=auth["Amy"]).json()["pins"] == []


def test_coordinate_bounds(env):
    client, pid, auth, _Session = env
    for bad in ({"x": -0.01, "y": 0.5}, {"x": 0.5, "y": 1.01}, {"x": "nope", "y": 0.2}):
        response = _drop(client, pid, auth, "Amy", **bad)
        assert response.status_code in {400, 422}, response.text
    assert _drop(client, pid, auth, "Amy", x=0, y=1).status_code == 200
    assert _drop(client, pid, auth, "Host", x=1, y=0).status_code == 200


def test_xss_note_is_stored_as_plain_text(env):
    client, pid, auth, _Session = env
    response = _drop(client, pid, auth, "Amy", note='<script>alert(1)</script>Dust lane')
    assert response.status_code == 200, response.text
    note = response.json()["note"]
    assert "<" not in note and ">" not in note
    assert "Dust lane" in note
    listed = client.get(f"/api/parties/{pid}/pins", headers=auth["Amy"]).json()["pins"][0]["note"]
    assert "<script>" not in listed


def test_note_length_and_empty(env):
    client, pid, auth, _Session = env
    assert _drop(client, pid, auth, "Amy", note="x" * NOTE_MAX).status_code == 200
    long = _drop(client, pid, auth, "Host", note="y" * (NOTE_MAX + 1))
    assert long.status_code == 400 and "140" in long.json()["detail"]
    assert _drop(client, pid, auth, "Amy", note="   ").status_code == 400
    assert _drop(client, pid, auth, "Amy", note="<b></b>").status_code == 400


def test_member_host_spectator_permissions(env):
    client, pid, auth, _Session = env
    assert client.get(f"/api/parties/{pid}/pins").status_code == 401
    assert client.get(f"/api/parties/{pid}/pins", headers=auth["Eve"]).status_code == 403
    assert _drop(client, pid, auth, "Eve").status_code == 403
    watch = client.get(f"/api/parties/{pid}/pins", headers=auth["Sky"])
    assert watch.status_code == 200 and watch.json()["read_only"] is True
    denied = _drop(client, pid, auth, "Sky")
    assert denied.status_code == 403
    amy = _drop(client, pid, auth, "Amy").json()
    casey = _drop(client, pid, auth, "Casey", note="Host-side dust lane").json()
    steal = client.delete(f"/api/parties/{pid}/pins/{casey['id']}", headers=auth["Amy"])
    assert steal.status_code == 403
    spec_del = client.delete(f"/api/parties/{pid}/pins/{amy['id']}", headers=auth["Sky"])
    assert spec_del.status_code == 403
    host_del = client.delete(f"/api/parties/{pid}/pins/{amy['id']}", headers=auth["Host"])
    assert host_del.status_code == 200
    cohost_del = client.delete(f"/api/parties/{pid}/pins/{casey['id']}", headers=auth["Casey"])
    assert cohost_del.status_code == 200


def test_rate_limit_pin_spam(env):
    client, pid, auth, _Session = env
    reset_pin_rate()
    for index in range(4):
        response = _drop(client, pid, auth, "Amy", note=f"Pin {index}", x=0.1 * index, y=0.2)
        assert response.status_code == 200, response.text
    blocked = _drop(client, pid, auth, "Amy", note="Too many", x=0.9, y=0.9)
    assert blocked.status_code == 429
    assert "twenty seconds" in blocked.json()["detail"]


def test_spectator_token_reads_pins_and_cannot_write(env):
    client, pid, auth, Session = env
    created = _drop(client, pid, auth, "Amy", note="Check out this dust lane")
    assert created.status_code == 200
    link = client.post(f"/api/parties/{pid}/spectator-link", headers=auth["Host"])
    assert link.status_code == 200, link.text
    token = link.json()["token"]
    listed = client.get(f"/api/spectate/{token}/pins")
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["read_only"] is True
    assert body["pins"][0]["note"] == "Check out this dust lane"
    assert "user_id" not in body["pins"][0]
    live = client.get(f"/api/spectate/{token}").json()
    assert live["pins"][0]["note"] == "Check out this dust lane"
    keys = set()

    def walk(node):
        if isinstance(node, dict):
            keys.update(str(key).lower() for key in node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(live)
    assert not (keys & {key.lower() for key in PRIVATE_KEYS})
    assert client.post(f"/api/spectate/{token}/pins", json={"x": 0.2, "y": 0.2, "note": "nope"}).status_code == 405
    assert client.delete(f"/api/spectate/{token}/pins").status_code == 405
    db = Session()
    try:
        from app.models import Party
        party = db.get(Party, pid)
        payload = public_payload(db, party, token)
        assert payload["pins"][0]["author"] == "Amy"
    finally:
        db.close()
    assert client.get("/api/spectate/sps_thisisnotavalidtokenvalue12/pins").status_code == 404
