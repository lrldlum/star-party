"""Party chat: members-only read/post, length limit, polling with ?after, unread counts."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import party_logic, party_routes
from app.db import Base
from app.models import Party, PartyMessage, User, utcnow
from app.security import user_token


@pytest.fixture()
def env(monkeypatch):
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(party_routes, "session", Session)
    monkeypatch.setattr(party_logic, "allow_chat", lambda *a, **k: True)
    monkeypatch.setattr(party_routes, "allow_chat", lambda *a, **k: True)
    # SQLite drops tz info; the voting clock is not what these tests cover.
    monkeypatch.setattr(party_routes, "maybe_close_voting", lambda db, party: party)
    db = Session()
    host = User(email="host@example.com", password_hash="x", display_name="Host")
    amy = User(email="amy@example.com", password_hash="x", display_name="Amy")
    eve = User(email="eve@example.com", password_hash="x", display_name="Eve")
    db.add_all([host, amy, eve])
    db.commit()
    party = Party(host_user_id=host.id, status="voting", night_label="Nov 21", vote_closes_at=utcnow() + timedelta(hours=2))
    db.add(party)
    db.commit()
    db.add(PartyMessage(party_id=party.id, user_id=None, kind="system", body="Voting is open."))
    db.commit()
    app = FastAPI()
    app.include_router(party_routes.router)
    client = TestClient(app)
    auth = {u.display_name: {"Authorization": f"Bearer {user_token(u.id)}"} for u in (host, amy, eve)}
    yield client, party.id, auth
    db.close()


def test_only_members_read_and_post(env):
    client, pid, auth = env
    assert client.get(f"/api/parties/{pid}/chat").status_code == 401
    assert client.get(f"/api/parties/{pid}/chat", headers=auth["Amy"]).status_code == 403
    assert client.post(f"/api/parties/{pid}/chat", json={"body": "hi"}, headers=auth["Amy"]).status_code == 403
    # Legacy endpoints and the room payload are members-only too.
    assert client.get(f"/api/parties/{pid}/messages", headers=auth["Amy"]).status_code == 403
    assert client.post(f"/api/parties/{pid}/messages", json={"body": "hi"}, headers=auth["Amy"]).status_code == 403
    room = client.get(f"/api/parties/{pid}", headers=auth["Amy"]).json()
    assert room["messages"] == [] and room["party"]["is_member"] is False
    # The host is a member without joining.
    assert client.get(f"/api/parties/{pid}/chat", headers=auth["Host"]).status_code == 200
    assert client.post(f"/api/parties/{pid}/join", headers=auth["Amy"]).status_code == 200
    r = client.post(f"/api/parties/{pid}/chat", json={"body": "  clear skies  "}, headers=auth["Amy"])
    assert r.status_code == 200, r.text
    msg = r.json()
    assert msg["body"] == "clear skies" and msg["display_name"] == "Amy" and msg["created_at"]
    room = client.get(f"/api/parties/{pid}", headers=auth["Amy"]).json()
    assert room["party"]["is_member"] is True and any(m["body"] == "clear skies" for m in room["messages"])
    assert client.get(f"/api/parties/{pid}/chat", headers=auth["Eve"]).status_code == 403


def test_length_limit_and_empty(env):
    client, pid, auth = env
    assert client.post(f"/api/parties/{pid}/chat", json={"body": "x" * 500}, headers=auth["Host"]).status_code == 200
    long = client.post(f"/api/parties/{pid}/chat", json={"body": "x" * 501}, headers=auth["Host"])
    assert long.status_code == 400 and "500" in long.json()["detail"]
    assert client.post(f"/api/parties/{pid}/chat", json={"body": "   "}, headers=auth["Host"]).status_code == 400


def test_poll_after_and_unread(env):
    client, pid, auth = env
    client.post(f"/api/parties/{pid}/join", headers=auth["Amy"])
    first = client.get(f"/api/parties/{pid}/chat", headers=auth["Amy"]).json()
    assert first["unread"] == 0 and first["max_length"] == 500 and first["can_post"] is True
    last = first["last_id"]
    for text in ("one", "two", "three"):
        assert client.post(f"/api/parties/{pid}/chat", json={"body": text}, headers=auth["Host"]).status_code == 200
    feed = client.get(f"/api/parties/{pid}/chat?after={last}", headers=auth["Amy"]).json()
    assert [m["body"] for m in feed["messages"]] == ["one", "two", "three"]
    assert feed["unread"] == 3
    assert client.get(f"/api/parties/{pid}/chat/unread", headers=auth["Amy"]).json()["unread"] == 3
    assert client.get(f"/api/parties/{pid}", headers=auth["Amy"]).json()["chat_unread"] == 3
    # Reading up to "two" leaves one unread; reading all clears it.
    two = feed["messages"][1]["id"]
    assert client.post(f"/api/parties/{pid}/chat/read", json={"last_id": two}, headers=auth["Amy"]).json()["unread"] == 1
    assert client.post(f"/api/parties/{pid}/chat/read", json={}, headers=auth["Amy"]).json()["unread"] == 0
    # Own messages never count as unread; the sender's read marker moves past them.
    client.post(f"/api/parties/{pid}/chat", json={"body": "mine"}, headers=auth["Amy"])
    assert client.get(f"/api/parties/{pid}/chat/unread", headers=auth["Amy"]).json()["unread"] == 0
    assert client.get(f"/api/parties/{pid}/chat/unread", headers=auth["Host"]).json()["unread"] == 1


def test_leaving_revokes_chat(env):
    client, pid, auth = env
    client.post(f"/api/parties/{pid}/join", headers=auth["Amy"])
    assert client.get(f"/api/parties/{pid}/chat", headers=auth["Amy"]).status_code == 200
    client.post(f"/api/parties/{pid}/leave", json={}, headers=auth["Amy"])
    assert client.get(f"/api/parties/{pid}/chat", headers=auth["Amy"]).status_code == 403


def test_party_stack_summary_prefers_engine_stack_when_target_is_empty(monkeypatch):
    from app import party_logic

    class T:
        id, name, accepted_count, total_exposure, stack_version, status, master_key = 1, "M45", 0, 0.0, 0, "collecting", None

    engine = {"name": "M42", "engine_stack_id": "abc", "accepted_count": 6, "total_exposure": 360.0}
    monkeypatch.setattr(party_logic, "_engine_stack_payload", lambda pid: engine)
    assert party_logic.party_stack_summary(T(), 1)["accepted_count"] == 6
    T.accepted_count = 3
    assert party_logic.party_stack_summary(T(), 1)["name"] == "M45"
    monkeypatch.setattr(party_logic, "_engine_stack_payload", lambda pid: None)
    assert party_logic.party_stack_summary(None, 1) is None


def test_double_tap_send_is_stored_once(env):
    client, pid, auth = env
    a = client.post(f"/api/parties/{pid}/chat", json={"body": "Test"}, headers=auth["Host"])
    b = client.post(f"/api/parties/{pid}/chat", json={"body": "Test"}, headers=auth["Host"])
    assert a.status_code == 200 and b.status_code == 200
    assert a.json()["id"] == b.json()["id"]
    msgs = [m for m in client.get(f"/api/parties/{pid}/chat", headers=auth["Host"]).json()["messages"] if m["kind"] == "chat"]
    assert [m["body"] for m in msgs].count("Test") == 1
    # A different message right after is still posted.
    assert client.post(f"/api/parties/{pid}/chat", json={"body": "Second"}, headers=auth["Host"]).json()["id"] != a.json()["id"]


def test_resend_with_the_same_client_id_is_stored_once_at_any_age(env, monkeypatch):
    """QA ec77050 P3-2: a retap 6 s later, after a reconnect, posted twice (5 s text window, no client id)."""
    from app import party_routes
    client, pid, auth = env
    a = client.post(f"/api/parties/{pid}/chat", json={"body": "Clear skies", "client_id": "c-1"}, headers=auth["Host"])
    monkeypatch.setattr(party_routes, "_age_seconds", lambda _t: 600.0)  # minutes later
    b = client.post(f"/api/parties/{pid}/chat", json={"body": "Clear skies", "client_id": "c-1"}, headers=auth["Host"])
    assert a.status_code == b.status_code == 200 and a.json()["id"] == b.json()["id"]
    # the same words composed again on purpose (new client id) are a new message
    c = client.post(f"/api/parties/{pid}/chat", json={"body": "Clear skies", "client_id": "c-2"}, headers=auth["Host"])
    assert c.json()["id"] != a.json()["id"]
    msgs = [m for m in client.get(f"/api/parties/{pid}/chat", headers=auth["Host"]).json()["messages"] if m["kind"] == "chat"]
    assert [m["body"] for m in msgs].count("Clear skies") == 2


def test_ws_auth_message_lets_a_member_connect(env):
    client, pid, auth = env
    client.post(f"/api/parties/{pid}/join", headers=auth["Amy"])
    token = auth["Amy"]["Authorization"].removeprefix("Bearer ")
    with client.websocket_connect(f"/ws/parties/{pid}") as ws:
        ws.send_json({"type": "auth", "token": token})
        ws.send_json({"type": "chat", "body": "hello socket"})
    msgs = client.get(f"/api/parties/{pid}/chat", headers=auth["Amy"]).json()["messages"]
    assert any(m.get("body") == "hello socket" for m in msgs)


def test_ws_cookie_lets_a_member_connect(env):
    client, pid, auth = env
    token = auth["Host"]["Authorization"].removeprefix("Bearer ")
    with client.websocket_connect(f"/ws/parties/{pid}", cookies={"st_session": token}) as ws:
        ws.send_json({"type": "chat", "body": "cookie hello"})
    msgs = client.get(f"/api/parties/{pid}/chat", headers=auth["Host"]).json()["messages"]
    assert any(m.get("body") == "cookie hello" for m in msgs)


def test_ws_query_token_is_ignored(env):
    from starlette.websockets import WebSocketDisconnect

    client, pid, auth = env
    client.post(f"/api/parties/{pid}/join", headers=auth["Amy"])
    token = auth["Amy"]["Authorization"].removeprefix("Bearer ")
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/ws/parties/{pid}?token={token}") as ws:
            ws.send_json({"type": "chat", "body": "should not post"})
            ws.receive_json()
    assert exc.value.code == 4403
    msgs = client.get(f"/api/parties/{pid}/chat", headers=auth["Amy"]).json()["messages"]
    assert not any(m.get("body") == "should not post" for m in msgs)


def test_ws_rejects_non_member_auth(env):
    from starlette.websockets import WebSocketDisconnect

    client, pid, auth = env
    token = auth["Eve"]["Authorization"].removeprefix("Bearer ")
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/ws/parties/{pid}") as ws:
            ws.send_json({"type": "auth", "token": token})
            ws.receive_json()
    assert exc.value.code == 4403


def test_same_words_with_new_client_ids_seconds_apart_both_post(env):
    """QA e8cd59c P3: the legacy same-text window swallowed a second 'Clear skies' typed on purpose (new client id)."""
    client, pid, auth = env
    a = client.post(f"/api/parties/{pid}/chat", json={"body": "Again", "client_id": "k-1"}, headers=auth["Host"])
    b = client.post(f"/api/parties/{pid}/chat", json={"body": "Again", "client_id": "k-2"}, headers=auth["Host"])
    assert a.json()["id"] != b.json()["id"]
    # a legacy client (no id) double tap is still one message
    c = client.post(f"/api/parties/{pid}/chat", json={"body": "Legacy"}, headers=auth["Host"])
    d = client.post(f"/api/parties/{pid}/chat", json={"body": "Legacy"}, headers=auth["Host"])
    assert c.json()["id"] == d.json()["id"]
