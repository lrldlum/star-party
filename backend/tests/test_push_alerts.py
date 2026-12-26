"""Push token registration, preference toggles, and club-night dispatch triggers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main, party_routes
from app.club_alerts import dispatch_club_alerts, notify_join_request
from app.db import Base
from app.models import Notification, Party, PartyMember, PushToken, User, utcnow
from app.push import send_expo_push, set_push_transport
from app.security import user_token
from test_party_multi import env  # noqa: F401


@pytest.fixture()
def push_env(monkeypatch):
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(main, "session", Session)
    monkeypatch.setattr(party_routes, "session", Session)
    db = Session()
    users = [User(email=f"{n.lower()}@example.com", password_hash="x", display_name=n) for n in ("Justin", "Amy")]
    db.add_all(users)
    db.commit()
    app = FastAPI()
    app.add_api_route("/api/push-tokens", main.register_push, methods=["POST"])
    app.add_api_route("/api/me/notification-prefs", main.get_notification_prefs, methods=["GET"])
    app.add_api_route("/api/me/notification-prefs", main.patch_notification_prefs, methods=["PATCH"])
    client = TestClient(app)
    auth = {u.display_name: {"Authorization": f"Bearer {user_token(u.id)}"} for u in users}
    yield client, auth, Session
    db.close()
    set_push_transport(None)


@pytest.fixture()
def outbox():
    sent: list[dict] = []
    set_push_transport(lambda messages: sent.extend(messages))
    yield sent
    set_push_transport(None)


def test_push_token_registers_and_reassigns(push_env):
    client, auth, Session = push_env
    first = client.post("/api/push-tokens", json={"token": "ExponentPushToken[test-amy]", "platform": "ios"}, headers=auth["Amy"])
    assert first.status_code == 200, first.text
    again = client.post("/api/push-tokens", json={"token": "ExponentPushToken[test-amy]", "platform": "android"}, headers=auth["Justin"])
    assert again.status_code == 200
    with Session() as db:
        row = db.scalar(select(PushToken).where(PushToken.token == "ExponentPushToken[test-amy]"))
        justin = db.scalar(select(User).where(User.display_name == "Justin"))
        assert row.user_id == justin.id and row.platform == "android"
    empty = client.post("/api/push-tokens", json={"token": "  ", "platform": "ios"}, headers=auth["Amy"])
    assert empty.status_code == 400
    assert client.post("/api/push-tokens", json={"token": "x", "platform": "ios"}).status_code == 401


def test_notification_prefs_toggle(push_env):
    client, auth, _Session = push_env
    got = client.get("/api/me/notification-prefs", headers=auth["Amy"])
    assert got.status_code == 200
    assert got.json()["prefs"]["join_requests"] is True
    patched = client.patch("/api/me/notification-prefs", json={"join_requests": False, "stalled_rigs": False}, headers=auth["Amy"])
    assert patched.json()["prefs"] == {"join_requests": False, "party_reminders": True, "stalled_rigs": False}


def test_offline_transport_does_not_raise(outbox):
    def boom(_messages):
        raise RuntimeError("offline")

    set_push_transport(boom)
    send_expo_push([{"to": "ExponentPushToken[x]", "title": "t", "body": "b"}])
    set_push_transport(lambda messages: outbox.extend(messages))
    send_expo_push([{"to": "ExponentPushToken[x]", "title": "t", "body": "b"}])
    assert outbox[0]["title"] == "t"


def test_join_request_notifies_host(env, outbox):
    client, _old, auth, Session, _ = env
    made = client.post("/api/parties", json={
        "voting": True, "name": "Invite night", "visibility": "invite",
        "voting_policy": "One vote.", "acquisition_policy": "Lights.", "export_policy": "Host shares.",
    }, headers=auth["Justin"])
    pid = made.json()["id"]
    with Session() as db:
        host = db.scalar(select(User).where(User.display_name == "Justin"))
        db.add(PushToken(user_id=host.id, token="ExponentPushToken[host]", platform="ios"))
        db.commit()
    pending = client.post(f"/api/parties/{pid}/join", json={"accept_terms": True, "role": "contributor"}, headers=auth["Amy"])
    assert pending.status_code == 200, pending.text
    assert pending.json()["status"] == "pending"
    assert any(msg["data"]["kind"] == "join_request" for msg in outbox)
    with Session() as db:
        notes = db.scalars(select(Notification).where(Notification.title == "Join request waiting")).all()
        assert notes


def test_reminder_and_stall_dispatch(env, outbox):
    client, _old, auth, Session, _ = env
    start = datetime.now(timezone.utc) + timedelta(minutes=20)
    made = client.post("/api/parties", json={
        "target": {"name": "M45"},
        "name": "Soon",
        "session_starts_at": start.isoformat(),
    }, headers=auth["Justin"])
    pid = made.json()["id"]
    assert client.post(f"/api/parties/{pid}/rsvp", json={"going": True}, headers=auth["Amy"]).status_code == 200
    with Session() as db:
        amy = db.scalar(select(User).where(User.display_name == "Amy"))
        justin = db.scalar(select(User).where(User.display_name == "Justin"))
        db.add(PushToken(user_id=amy.id, token="ExponentPushToken[amy]", platform="ios"))
        db.add(PushToken(user_id=justin.id, token="ExponentPushToken[justin]", platform="ios"))
        db.add(PartyMember(party_id=pid, user_id=amy.id, role="contributor", join_status="active"))
        db.commit()
        now = start - timedelta(minutes=10)
        first = dispatch_club_alerts(db, now=now, activity_for=lambda _pid: {})
        assert first["reminders"] >= 1
        again = dispatch_club_alerts(db, now=now, activity_for=lambda _pid: {})
        assert again["reminders"] == 0
        last = utcnow() - timedelta(minutes=50)
        stalls = dispatch_club_alerts(
            db, now=utcnow(),
            activity_for=lambda _pid: {str(amy.id): {"last_sub_at": last}},
        )
        assert stalls["stalls"] >= 1
        quiet = dispatch_club_alerts(
            db, now=utcnow(),
            activity_for=lambda _pid: {str(amy.id): {"last_sub_at": last}},
        )
        assert quiet["stalls"] == 0
    kinds = {msg["data"]["kind"] for msg in outbox}
    assert "party_reminder" in kinds
    assert "stalled_rig" in kinds


def test_pref_off_skips_join_push(env, outbox):
    client, _old, auth, Session, _ = env
    made = client.post("/api/parties", json={
        "voting": True, "name": "Quiet host", "visibility": "invite",
        "voting_policy": "One vote.",
    }, headers=auth["Justin"])
    pid = made.json()["id"]
    with Session() as db:
        host = db.scalar(select(User).where(User.display_name == "Justin"))
        host.notify_join_requests = False
        db.add(PushToken(user_id=host.id, token="ExponentPushToken[quiet]", platform="ios"))
        party = db.get(Party, pid)
        amy = db.scalar(select(User).where(User.display_name == "Amy"))
        db.commit()
        notify_join_request(db, party, amy)
    assert outbox == []
