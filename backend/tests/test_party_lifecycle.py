"""Close a party, keep its data, stop ingest, and reopen an idle one within 7 days."""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from app.models import Nomination, Party, PartyMember, PartyMessage, Target, User, Vote, utcnow
from app.party_logic import (
    auto_end_if_idle,
    can_reopen,
    resolve_ingest_party,
    sweep_idle_parties,
)
from app.utc_time import as_utc, epoch
from test_party_multi import env  # noqa: F401


def _age_party_stacks(stacks, party_id, when):
    """Idle sweep treats a stack manifest write as activity. Age empty Go Live stacks with the party."""
    import json
    import os

    stamp = when.timestamp() if hasattr(when, "timestamp") else float(when)
    if not stacks.exists():
        return
    for path in stacks.iterdir():
        manifest = path / "manifest.json"
        if not manifest.is_file():
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if data.get("party_id") == party_id:
            os.utime(manifest, (stamp, stamp))


def _create(client, auth, who="Justin", **body):
    response = client.post(
        "/api/parties",
        json={"target": {"name": "M42", "ra": 83.8, "dec": -5.4}, **body},
        headers=auth[who],
    )
    assert response.status_code == 200, response.text
    return response.json()


def _ids(client, auth, who="Justin", status="active"):
    response = client.get("/api/parties", params={"status": status}, headers=auth[who])
    assert response.status_code == 200, response.text
    return [row["id"] for row in response.json()["parties"]]


def test_solo_host_can_close_and_the_archive_stays(env):
    client, _old, auth, Session, _stacks = env
    party = _create(client, auth)
    assert party["member_count"] == 1
    closed = client.post(f"/api/parties/{party['id']}/end", headers=auth["Justin"])
    assert closed.status_code == 200, closed.text
    body = closed.json()
    assert body["status"] == "closed" and body["state"] == "ended"
    assert body["close_reason"] == "host"
    assert party["id"] not in _ids(client, auth)
    assert party["id"] not in _ids(client, auth, status="open")
    history = client.get("/api/parties", params={"status": "history"}, headers=auth["Justin"]).json()["parties"]
    row = next(item for item in history if item["id"] == party["id"])
    assert row["history_label"] == "Closed" and row["status"] == "closed"
    assert client.post(f"/api/parties/{party['id']}/join", headers=auth["Amy"]).status_code == 409
    with Session() as db:
        saved = db.get(Party, party["id"])
        assert saved.status == "closed" and saved.target_id is not None
        assert db.get(Target, saved.target_id) is not None
        members = db.query(PartyMember).filter(PartyMember.party_id == party["id"]).all()
        assert len(members) == 1
        notes = [msg.body for msg in db.query(PartyMessage).filter(PartyMessage.party_id == party["id"]).all()]
        assert any("closed" in note.lower() for note in notes)
        assert not any("deleted" in note.lower() for note in notes)


def test_a_member_who_is_not_host_or_cohost_gets_403(env):
    client, _old, auth, _Session, _stacks = env
    party = _create(client, auth)
    client.post(f"/api/parties/{party['id']}/join", headers=auth["Amy"])
    denied = client.post(f"/api/parties/{party['id']}/end", headers=auth["Amy"])
    assert denied.status_code == 403
    assert "co-host" in denied.json()["detail"]


def test_cohost_can_close(env):
    client, _old, auth, Session, _stacks = env
    party = _create(client, auth)
    client.post(f"/api/parties/{party['id']}/join", headers=auth["Amy"])
    with Session() as db:
        amy = db.query(User).filter(User.display_name == "Amy").one()
    role = client.post(
        f"/api/parties/{party['id']}/members/{amy.id}/role",
        json={"role": "co-host"},
        headers=auth["Justin"],
    )
    assert role.status_code == 200, role.text
    closed = client.post(f"/api/parties/{party['id']}/end", headers=auth["Amy"])
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "closed"


def test_closed_party_rejects_ingest(env, monkeypatch):
    client, _old, auth, Session, _stacks = env
    monkeypatch.setattr("app.db.session", Session)
    from app import party_end_cache
    from app.engine_routes import _reject_closed_party

    party = _create(client, auth)
    party_end_cache.forget(party["id"])
    _reject_closed_party(party["id"])
    assert client.post(f"/api/parties/{party['id']}/end", headers=auth["Justin"]).status_code == 200
    party_end_cache.forget(party["id"])
    with pytest.raises(HTTPException) as raised:
        _reject_closed_party(party["id"])
    assert raised.value.status_code == 409


def test_idle_party_closes_after_24_hours_and_can_reopen_for_7_days(env):
    client, _old, auth, Session, _stacks = env
    from app.models import Notification

    party = _create(client, auth)
    now = utcnow()
    with Session() as db:
        row = db.get(Party, party["id"])
        row.created_at = now - timedelta(hours=23)
        assert auto_end_if_idle(db, row, {}, now) is False
        assert row.status == "live"
        row.created_at = now - timedelta(hours=25)
        db.commit()
        _age_party_stacks(_stacks, party["id"], now - timedelta(hours=25))
        assert sweep_idle_parties(db, now) == [party["id"]]
        saved = db.get(Party, party["id"])
        assert saved.status == "closed" and saved.close_reason == "inactivity" and saved.target_id is not None
        note = db.query(Notification).filter(Notification.user_id == saved.host_user_id).one()
        assert note.title == "Party closed for inactivity"
        assert "closed for inactivity" in note.body
        bodies = [msg.body for msg in db.query(PartyMessage).filter(PartyMessage.party_id == party["id"]).all()]
        assert any("closed for inactivity" in body for body in bodies)
    reopened = client.post(f"/api/parties/{party['id']}/reopen", headers=auth["Justin"])
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["status"] == "live" and reopened.json()["target_id"]
    with Session() as db:
        row = db.get(Party, party["id"])
        row.status = "closed"
        row.close_reason = "inactivity"
        row.closed_at = now - timedelta(days=8)
        db.commit()
    late = client.post(f"/api/parties/{party['id']}/reopen", headers=auth["Justin"])
    assert late.status_code == 409
    with Session() as db:
        assert db.get(Party, party["id"]).target_id is not None


def test_a_join_a_vote_or_a_host_action_keeps_the_party_open(env):
    client, _old, auth, Session, _stacks = env
    party = _create(client, auth)
    now = utcnow()
    client.post(f"/api/parties/{party['id']}/join", headers=auth["Amy"])
    with Session() as db:
        row = db.get(Party, party["id"])
        row.created_at = now - timedelta(hours=30)
        assert auto_end_if_idle(db, row, {}, now) is False
    voted = _create(client, auth, voting=True)
    with Session() as db:
        row = db.get(Party, voted["id"])
        nomination = db.query(Nomination).filter(Nomination.party_id == voted["id"]).first()
        justin = db.get(User, row.host_user_id)
        db.add(Vote(party_id=row.id, user_id=justin.id, nomination_id=nomination.id, created_at=now))
        row.created_at = now - timedelta(hours=30)
        db.commit()
        assert auto_end_if_idle(db, db.get(Party, voted["id"]), {}, now) is False
    renamed = _create(client, auth, name="Host is still here")
    renamed_ok = client.patch(f"/api/parties/{renamed['id']}", json={"name": "Still hosting"}, headers=auth["Justin"])
    assert renamed_ok.status_code == 200, renamed_ok.text
    with Session() as db:
        row = db.get(Party, renamed["id"])
        row.created_at = now - timedelta(hours=30)
        db.commit()
        assert auto_end_if_idle(db, db.get(Party, renamed["id"]), {}, now) is False


def test_the_host_chooses_the_party_the_asiair_feeds(env):
    client, old_id, auth, Session, _stacks = env
    with Session() as db:
        db.get(Party, old_id).status = "closed"
        db.commit()
    first = _create(client, auth, name="First")
    second = _create(client, auth, name="Second")
    with Session() as db:
        justin = db.query(User).filter(User.display_name == "Justin").one()
        # The older party stays selected. The newer one does not take the feed.
        assert resolve_ingest_party(db, justin.id).id == first["id"]
        db.get(Party, first["id"]).status = "closed"
        db.get(Party, first["id"]).close_reason = "host"
        db.commit()
        assert resolve_ingest_party(db, justin.id) is None
    chosen = client.post(f"/api/parties/{second['id']}/ingest", headers=auth["Justin"])
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["ingest_selected"] is True
    with Session() as db:
        justin = db.query(User).filter(User.display_name == "Justin").one()
        assert resolve_ingest_party(db, justin.id).id == second["id"]
    denied = client.post(f"/api/parties/{second['id']}/ingest", headers=auth["Amy"])
    assert denied.status_code == 403


def _stack_api():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app import engine_routes

    app = FastAPI()
    app.include_router(engine_routes.router)
    return TestClient(app)


def _stack_names(root):
    if not root.exists():
        return set()
    return {path.name for path in root.iterdir()}


def test_a_closed_party_refuses_a_new_stack_until_it_is_reopened(env, monkeypatch):
    client, _old, auth, Session, stacks = env
    monkeypatch.setattr("app.db.session", Session)
    from app.engine.session import SessionError, StackSession

    stacks_api = _stack_api()
    host_closed = _create(client, auth, name="Host closed")
    assert client.post(f"/api/parties/{host_closed['id']}/end", headers=auth["Justin"]).status_code == 200
    before = _stack_names(stacks)
    denied = stacks_api.post(
        "/api/stacks",
        json={"name": "After the host closed", "party_id": host_closed["id"]},
        headers=auth["Justin"],
    )
    assert denied.status_code == 409
    assert denied.json()["detail"] == "This party is over."
    assert _stack_names(stacks) == before
    missing = stacks / "host-closed-stack"
    with pytest.raises(SessionError) as raised:
        StackSession.create(missing, name="engine", party_id=host_closed["id"])
    assert raised.value.code == 409
    assert str(raised.value) == "This party is over."
    assert not missing.exists()

    idle = _create(client, auth, name="Idle closed")
    now = utcnow()
    with Session() as db:
        row = db.get(Party, idle["id"])
        row.created_at = now - timedelta(hours=25)
        db.commit()
        _age_party_stacks(stacks, idle["id"], now - timedelta(hours=25))
        assert sweep_idle_parties(db, now) == [idle["id"]]
    before = _stack_names(stacks)
    denied = stacks_api.post(
        "/api/stacks",
        json={"name": "After inactivity", "party_id": idle["id"]},
        headers=auth["Justin"],
    )
    assert denied.status_code == 409
    assert denied.json()["detail"] == "This party is over."
    assert _stack_names(stacks) == before
    idle_root = stacks / "idle-closed-stack"
    with pytest.raises(SessionError):
        StackSession.create(idle_root, name="host engine", party_id=idle["id"])
    assert not idle_root.exists()

    opened = client.post(f"/api/parties/{idle['id']}/reopen", headers=auth["Justin"])
    assert opened.status_code == 200, opened.text
    assert opened.json()["status"] == "live"
    created = stacks_api.post(
        "/api/stacks",
        json={"name": "After reopen", "party_id": idle["id"]},
        headers=auth["Justin"],
    )
    assert created.status_code == 200, created.text
    sid = created.json()["id"]
    manifest = stacks / sid / "manifest.json"
    assert manifest.is_file()
    assert __import__("json").loads(manifest.read_text(encoding="utf-8"))["party_id"] == idle["id"]


def test_idle_close_and_reopen_stay_on_utc_in_new_york(env):
    """Naive database times are UTC. America/New_York must not shrink the idle gap or the reopen window."""
    client, _old, auth, Session, _stacks = env
    previous = os.environ.get("TZ")
    os.environ["TZ"] = "America/New_York"
    time.tzset()
    try:
        now = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)
        started = (now - timedelta(hours=25)).replace(tzinfo=None)
        assert epoch(started) == (now - timedelta(hours=25)).timestamp()
        assert started.timestamp() == epoch(started) + 5 * 3600
        party = _create(client, auth, name="Eastern idle")
        with Session() as db:
            row = db.get(Party, party["id"])
            row.created_at = started
            row.activity_at = None
            assert auto_end_if_idle(db, row, {}, now) is True
            assert row.close_reason == "inactivity"
            assert as_utc(row.closed_at) == now
            assert epoch(row.closed_at) == now.timestamp()
        shown = client.get(f"/api/parties/{party['id']}", headers=auth["Justin"]).json()["party"]
        assert shown["closed_at"].startswith("2026-12-14T08:00:00")
        with Session() as db:
            row = db.get(Party, party["id"])
            row.closed_at = (now - timedelta(days=6)).replace(tzinfo=None)
            db.commit()
            assert can_reopen(db.get(Party, party["id"]), now) is True
            row = db.get(Party, party["id"])
            row.closed_at = (now - timedelta(days=7, hours=1)).replace(tzinfo=None)
            db.commit()
            assert can_reopen(db.get(Party, party["id"]), now) is False
    finally:
        if previous is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = previous
        time.tzset()


def test_a_host_window_party_reopens_live_without_a_target_id(env):
    """Parties started from the Windows host have a label and no target id. Reopen keeps them live."""
    client, _old, auth, Session, _stacks = env
    labeled = _create(client, auth, name="Host window")
    chosen = _create(client, auth, name="Voted field")
    now = utcnow()
    with Session() as db:
        host_row = db.get(Party, labeled["id"])
        host_row.target_id = None
        host_row.target_label = "M42"
        host_row.status = "live"
        host_row.created_at = now - timedelta(hours=25)
        voted = db.get(Party, chosen["id"])
        voted.created_at = now - timedelta(hours=25)
        db.commit()
        assert auto_end_if_idle(db, db.get(Party, labeled["id"]), {}, now) is True
        assert auto_end_if_idle(db, db.get(Party, chosen["id"]), {}, now) is True
        saved = db.get(Party, labeled["id"])
        assert saved.status_before_close == "live" and saved.target_id is None
        assert db.get(Party, chosen["id"]).status_before_close == "live"
        assert db.get(Party, chosen["id"]).target_id is not None
    reopened = client.post(f"/api/parties/{labeled['id']}/reopen", headers=auth["Justin"])
    assert reopened.status_code == 200, reopened.text
    body = reopened.json()
    assert body["status"] == "live" and body["target_id"] is None
    again = client.post(f"/api/parties/{chosen['id']}/reopen", headers=auth["Justin"])
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "live" and again.json()["target_id"]
    with Session() as db:
        assert db.get(Party, labeled["id"]).status == "live"
        assert db.get(Party, labeled["id"]).status_before_close is None


def test_joining_a_stack_on_a_closed_party_is_refused(env, monkeypatch):
    client, _old, auth, Session, _stacks = env
    monkeypatch.setattr("app.db.session", Session)
    from app import party_end_cache

    party = _create(client, auth, name="Join after close")
    stacks_api = _stack_api()
    created = stacks_api.post(
        "/api/stacks",
        json={"name": "Open stack", "party_id": party["id"]},
        headers=auth["Justin"],
    )
    assert created.status_code == 200, created.text
    sid = created.json()["id"]
    assert stacks_api.post(f"/api/stacks/{sid}/join", headers=auth["Justin"]).status_code == 200
    assert client.post(f"/api/parties/{party['id']}/end", headers=auth["Justin"]).status_code == 200
    party_end_cache.forget(party["id"])
    denied = stacks_api.post(f"/api/stacks/{sid}/join", headers=auth["Justin"])
    assert denied.status_code == 409
    assert denied.json()["detail"] == "This party is over."


def test_the_host_sees_when_frames_are_waiting_for_a_feed(env, monkeypatch):
    client, _old, auth, _Session, _stacks = env
    monkeypatch.setattr(
        "app.party_logic.frames_held_notice",
        lambda: "Frames are waiting in the spool. No open party has the ASIAIR feed.",
    )
    party = _create(client, auth, name="Waiting")
    body = client.get(f"/api/parties/{party['id']}", headers=auth["Justin"]).json()["party"]
    assert body["frames_held_notice"] == "Frames are waiting in the spool. No open party has the ASIAIR feed."
    hidden = client.get(f"/api/parties/{party['id']}", headers=auth["Amy"]).json()["party"]
    assert hidden["frames_held_notice"] is None
