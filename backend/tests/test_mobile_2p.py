"""Mobile Host (2-Person): create a phone-hosted party and reject a third join."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import engine_routes, party_routes
from app.db import Base
from app.engine.session import LiveParams, StackSession
from app.mobile_host import (
    HOST_MODE_MOBILE_2P,
    MOBILE_2P_BIN_FACTOR,
    MOBILE_2P_CAP_MESSAGE,
    MOBILE_2P_MAX_MEMBERS,
    MOBILE_2P_PREVIEW_EDGE,
    live_params_for_party,
)
from app.models import Party, User
from app.security import user_token


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(party_routes, "session", Session)
    monkeypatch.setattr(party_routes, "maybe_close_voting", lambda db, party: party)
    monkeypatch.setattr("app.db.session", Session)
    db = Session()
    users = [User(email=f"{n.lower()}@example.com", password_hash="x", display_name=n) for n in ("Justin", "Amy", "Eve")]
    db.add_all(users)
    db.commit()
    app = FastAPI()
    app.include_router(party_routes.router)
    app.include_router(engine_routes.router)
    client = TestClient(app)
    auth = {u.display_name: {"Authorization": f"Bearer {user_token(u.id)}"} for u in users}
    yield client, auth, Session
    db.close()


def _create_mobile(client, auth, who="Justin", **body):
    response = client.post(
        "/api/parties",
        json={
            "target": {"name": "M42", "ra": 83.8, "dec": -5.4},
            "host_mode": "mobile_2p",
            "name": "Field pair",
            **body,
        },
        headers=auth[who],
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_mobile_2p_party_creation_sets_cap_and_preview_stacking(env):
    client, auth, Session = env
    party = _create_mobile(client, auth)
    assert party["host_mode"] == HOST_MODE_MOBILE_2P
    assert party["max_members"] == MOBILE_2P_MAX_MEMBERS
    assert party["max_rigs"] == 2
    assert party["member_count"] == 1
    assert party["is_host"] is True
    assert party["stacking"]["mode"] == "preview"
    assert party["stacking"]["preview_edge"] == MOBILE_2P_PREVIEW_EDGE
    assert party["stacking"]["bin_factor"] == MOBILE_2P_BIN_FACTOR
    assert party["stacking"]["full_res_raw"] is False
    assert "PC or GPU" in party["stacking"]["note"]
    with Session() as db:
        row = db.get(Party, party["id"])
        assert row.host_mode == HOST_MODE_MOBILE_2P
        assert row.max_members == 2
        assert row.max_rigs == 2
        assert row.max_spectators == 0
        assert row.waitlist_enabled is False
        params = live_params_for_party(row)
        assert params["preview_only"] is True
        assert params["preview_edge"] == MOBILE_2P_PREVIEW_EDGE


def test_second_member_can_join_mobile_2p_party(env):
    client, auth, _Session = env
    party = _create_mobile(client, auth)
    joined = client.post(f"/api/parties/{party['id']}/join", headers=auth["Amy"])
    assert joined.status_code == 200, joined.text
    assert joined.json()["member_count"] == 2
    room = client.get(f"/api/parties/{party['id']}", headers=auth["Amy"]).json()
    payload = room.get("party") or room
    assert payload["member_count"] == 2
    assert payload["host_mode"] == HOST_MODE_MOBILE_2P


def test_third_join_is_rejected_with_helpful_message(env):
    client, auth, _Session = env
    party = _create_mobile(client, auth)
    assert client.post(f"/api/parties/{party['id']}/join", headers=auth["Amy"]).status_code == 200
    third = client.post(f"/api/parties/{party['id']}/join", headers=auth["Eve"])
    assert third.status_code == 409, third.text
    detail = third.json()["detail"]
    assert detail == MOBILE_2P_CAP_MESSAGE
    assert "2 people" in detail
    assert "third" in detail.lower()
    room = client.get(f"/api/parties/{party['id']}", headers=auth["Justin"]).json()
    payload = room.get("party") or room
    assert payload["member_count"] == 2


def test_mobile_2p_cannot_raise_the_member_cap(env):
    client, auth, Session = env
    party = _create_mobile(client, auth, max_rigs=12, max_spectators=8, waitlist_enabled=True)
    assert party["max_rigs"] == 2
    denied = client.patch(
        f"/api/parties/{party['id']}/access",
        json={"max_rigs": 6},
        headers=auth["Justin"],
    )
    assert denied.status_code == 400, denied.text
    assert "2 members" in denied.json()["detail"]
    with Session() as db:
        row = db.get(Party, party["id"])
        assert row.max_rigs == 2
        assert row.max_members == 2


def test_pc_party_still_accepts_a_third_member(env):
    client, auth, _Session = env
    created = client.post(
        "/api/parties",
        json={"target": {"name": "M42", "ra": 83.8, "dec": -5.4}, "name": "Club night"},
        headers=auth["Justin"],
    )
    assert created.status_code == 200, created.text
    party = created.json()
    assert party.get("host_mode", "pc") == "pc"
    assert client.post(f"/api/parties/{party['id']}/join", headers=auth["Amy"]).status_code == 200
    third = client.post(f"/api/parties/{party['id']}/join", headers=auth["Eve"])
    assert third.status_code == 200, third.text
    assert third.json()["member_count"] == 3


def test_mobile_2p_stack_uses_preview_resolution_live_params(env, tmp_path):
    client, auth, _Session = env
    party = _create_mobile(client, auth)
    created = client.post(
        "/api/stacks",
        json={"name": "Field pair stack", "party_id": party["id"]},
        headers=auth["Justin"],
    )
    assert created.status_code == 200, created.text
    stack_id = created.json()["id"]
    session = StackSession(tmp_path / "stacks" / stack_id)
    live = LiveParams.from_dict(session.m["live"])
    assert live.preview_only is True
    assert live.preview_edge == MOBILE_2P_PREVIEW_EDGE
    assert live.bin_factor == MOBILE_2P_BIN_FACTOR
    assert live.defer_full_outputs is True
    assert session.m.get("host_mode") == HOST_MODE_MOBILE_2P
    assert session._preview_edge() == MOBILE_2P_PREVIEW_EDGE


def test_unknown_host_mode_is_rejected(env):
    client, auth, _Session = env
    response = client.post(
        "/api/parties",
        json={"target": {"name": "M42", "ra": 83.8, "dec": -5.4}, "host_mode": "laptop_8p"},
        headers=auth["Justin"],
    )
    assert response.status_code == 400
    assert "mobile_2p" in response.json()["detail"]
