"""Scheduled club nights, RSVP toggle/count, and schedule validation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from test_party_multi import env  # noqa: F401


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).isoformat()


def test_create_and_patch_store_session_window(env):
    client, _old, auth, _Session, _ = env
    start = datetime.now(timezone.utc) + timedelta(days=2)
    end = start + timedelta(hours=4)
    made = client.post("/api/parties", json={
        "target": {"name": "M42"},
        "name": "Saturday club",
        "session_starts_at": _iso(start),
        "session_ends_at": _iso(end),
    }, headers=auth["Justin"])
    assert made.status_code == 200, made.text
    party = made.json()
    assert party["session"]["starts_at"]
    assert party["session_starts_at"]
    listed = client.get("/api/parties?status=open").json()["parties"]
    card = next(row for row in listed if row["id"] == party["id"])
    assert card["session_starts_at"]
    later = end + timedelta(hours=1)
    patched = client.patch(f"/api/parties/{party['id']}/access", json={
        "session_ends_at": _iso(later),
    }, headers=auth["Justin"])
    assert patched.status_code == 200, patched.text
    assert patched.json()["session"]["ends_at"]


def test_end_before_start_is_rejected(env):
    client, _old, auth, _Session, _ = env
    start = datetime.now(timezone.utc) + timedelta(days=1)
    bad = client.post("/api/parties", json={
        "target": {"name": "M31"},
        "session_starts_at": _iso(start),
        "session_ends_at": _iso(start - timedelta(hours=1)),
    }, headers=auth["Justin"])
    assert bad.status_code == 400
    assert "after the start" in bad.json()["detail"]
    made = client.post("/api/parties", json={"target": {"name": "M31"}, "name": "Window"}, headers=auth["Justin"])
    pid = made.json()["id"]
    refused = client.patch(f"/api/parties/{pid}/access", json={
        "session_starts_at": _iso(start),
        "session_ends_at": _iso(start),
    }, headers=auth["Justin"])
    assert refused.status_code == 400


def test_rsvp_toggles_and_counts(env):
    client, _old, auth, _Session, _ = env
    start = datetime.now(timezone.utc) + timedelta(days=3)
    made = client.post("/api/parties", json={
        "target": {"name": "NGC 7000"},
        "name": "RSVP night",
        "session_starts_at": _iso(start),
    }, headers=auth["Justin"])
    pid = made.json()["id"]
    first = client.post(f"/api/parties/{pid}/rsvp", json={"going": True}, headers=auth["Amy"])
    assert first.status_code == 200, first.text
    assert first.json()["my_rsvp"] is True
    assert first.json()["rsvp_count"] == 1
    again = client.post(f"/api/parties/{pid}/rsvp", json={"going": True}, headers=auth["Amy"])
    assert again.json()["rsvp_count"] == 1
    eve = client.post(f"/api/parties/{pid}/rsvp", json={}, headers=auth["Eve"])
    assert eve.json()["rsvp_count"] == 2
    room = client.get(f"/api/parties/{pid}", headers=auth["Amy"]).json()["party"]
    assert room["rsvp_count"] == 2 and room["my_rsvp"] is True
    cancel = client.post(f"/api/parties/{pid}/rsvp", json={"going": False}, headers=auth["Amy"])
    assert cancel.json()["my_rsvp"] is False
    assert cancel.json()["rsvp_count"] == 1
    discover = client.get("/api/parties/discover?view=discover", headers=auth["Eve"]).json()["parties"]
    card = next(row for row in discover if row["id"] == pid)
    assert card["rsvp_count"] == 1 and card["my_rsvp"] is True
    assert card["session_starts_at"]


def test_rsvp_requires_sign_in_and_open_party(env):
    client, old, auth, Session, _ = env
    assert client.post(f"/api/parties/{old}/rsvp", json={"going": True}).status_code == 401
    with Session() as db:
        from app.models import Party
        party = db.get(Party, old)
        party.status = "closed"
        db.commit()
    closed = client.post(f"/api/parties/{old}/rsvp", json={"going": True}, headers=auth["Amy"])
    assert closed.status_code == 409
