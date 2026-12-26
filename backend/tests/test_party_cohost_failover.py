"""Co-host promotion, heartbeat timeout failover, idempotent takeover, and host handback."""

from __future__ import annotations

from datetime import timedelta

from app.models import Party, PartyMember, PartyMessage, User, utcnow
from app.party_failover import (
    FAILOVER_BANNER,
    handback,
    host_online,
    maybe_failover,
    promote_takeover,
    stamp_heartbeat,
    sweep_failovers,
)
from app.party_replica import read_replica, resume_plan, write_replica
from test_party_multi import env  # noqa: F401


def _create(client, auth, who="Justin", **body):
    response = client.post(
        "/api/parties",
        json={"target": {"name": "M42", "ra": 83.8, "dec": -5.4}, **body},
        headers=auth[who],
    )
    assert response.status_code == 200, response.text
    return response.json()


def _user(Session, name):
    with Session() as db:
        return db.query(User).filter(User.display_name == name).one()


def _join_and_promote(client, auth, Session, party_id, who="Amy"):
    joined = client.post(f"/api/parties/{party_id}/join", headers=auth[who])
    assert joined.status_code == 200, joined.text
    user = _user(Session, who)
    promoted = client.post(
        f"/api/parties/{party_id}/members/{user.id}/role",
        json={"role": "co-host"},
        headers=auth["Justin"],
    )
    assert promoted.status_code == 200, promoted.text
    return user


def test_host_can_promote_and_demote_a_cohost(env):
    client, _old, auth, Session, _stacks = env
    party = _create(client, auth)
    amy = _join_and_promote(client, auth, Session, party["id"])
    room = client.get(f"/api/parties/{party['id']}", headers=auth["Amy"]).json()["party"]
    assert room["my_role"] == "co-host"
    assert room["rights"]["end"] is True
    assert room["rights"]["settings"] is False
    members = client.get(f"/api/parties/{party['id']}", headers=auth["Justin"]).json()["members"]
    assert next(row for row in members if row["id"] == amy.id)["role"] == "co-host"
    demoted = client.post(
        f"/api/parties/{party['id']}/members/{amy.id}/role",
        json={"role": "contributor"},
        headers=auth["Justin"],
    )
    assert demoted.status_code == 200, demoted.text
    assert client.get(f"/api/parties/{party['id']}", headers=auth["Amy"]).json()["party"]["my_role"] == "contributor"


def test_contributor_cannot_promote_or_take_over(env):
    client, _old, auth, Session, _stacks = env
    party = _create(client, auth)
    client.post(f"/api/parties/{party['id']}/join", headers=auth["Amy"])
    client.post(f"/api/parties/{party['id']}/join", headers=auth["Eve"])
    eve = _user(Session, "Eve")
    denied = client.post(
        f"/api/parties/{party['id']}/members/{eve.id}/role",
        json={"role": "co-host"},
        headers=auth["Amy"],
    )
    assert denied.status_code == 403
    takeover = client.post(f"/api/parties/{party['id']}/failover", json={}, headers=auth["Amy"])
    assert takeover.status_code == 403


def test_cohost_cannot_name_another_cohost(env):
    client, _old, auth, Session, _stacks = env
    party = _create(client, auth)
    _join_and_promote(client, auth, Session, party["id"], "Amy")
    client.post(f"/api/parties/{party['id']}/join", headers=auth["Eve"])
    eve = _user(Session, "Eve")
    denied = client.post(
        f"/api/parties/{party['id']}/members/{eve.id}/role",
        json={"role": "co-host"},
        headers=auth["Amy"],
    )
    assert denied.status_code == 403
    assert "host" in denied.json()["detail"].lower()


def test_heartbeat_timeout_fails_over_to_the_cohost(env, monkeypatch):
    client, _old, auth, Session, stacks = env
    monkeypatch.setenv("STACKS_DIR", str(stacks))
    monkeypatch.setenv("HOST_HEARTBEAT_TIMEOUT_S", "5")
    party = _create(client, auth)
    amy = _join_and_promote(client, auth, Session, party["id"])
    beat = client.post(f"/api/parties/{party['id']}/heartbeat", json={"timeout_s": 5}, headers=auth["Justin"])
    assert beat.status_code == 200, beat.text
    client.post(f"/api/parties/{party['id']}/heartbeat", json={}, headers=auth["Amy"])
    with Session() as db:
        row = db.get(Party, party["id"])
        row.host_heartbeat_at = utcnow() - timedelta(seconds=30)
        db.commit()
        assert host_online(row) is False
        changed = sweep_failovers(db)
        assert party["id"] in changed
        saved = db.get(Party, party["id"])
        assert saved.acting_host_user_id == amy.id
        assert saved.failover_reason == "timeout"
        notes = [msg.body for msg in db.query(PartyMessage).filter(PartyMessage.party_id == party["id"]).all()]
        assert any(FAILOVER_BANNER in note for note in notes)
    room = client.get(f"/api/parties/{party['id']}", headers=auth["Amy"]).json()["party"]
    assert room["failover"]["active"] is True
    assert room["failover"]["banner"] == FAILOVER_BANNER
    assert room["is_acting_host"] is True
    assert room["is_host"] is False
    assert room["rights"]["settings"] is True
    assert room["failover"]["rejoin_required"] is False


def test_takeover_is_idempotent(env, monkeypatch):
    client, _old, auth, Session, stacks = env
    monkeypatch.setenv("STACKS_DIR", str(stacks))
    party = _create(client, auth)
    amy = _join_and_promote(client, auth, Session, party["id"])
    client.post(f"/api/parties/{party['id']}/heartbeat", json={"timeout_s": 5}, headers=auth["Justin"])
    with Session() as db:
        row = db.get(Party, party["id"])
        row.host_heartbeat_at = utcnow() - timedelta(seconds=30)
        db.commit()
    first = client.post(f"/api/parties/{party['id']}/failover", json={}, headers=auth["Amy"])
    assert first.status_code == 200, first.text
    assert first.json()["failover"]["idempotent"] is False
    second = client.post(f"/api/parties/{party['id']}/failover", json={}, headers=auth["Amy"])
    assert second.status_code == 200, second.text
    assert second.json()["failover"]["idempotent"] is True
    assert second.json()["failover"]["acting_host"]["id"] == amy.id
    with Session() as db:
        notes = [msg.body for msg in db.query(PartyMessage).filter(PartyMessage.party_id == party["id"]).all()]
        assert sum(1 for note in notes if FAILOVER_BANNER in note) == 1


def test_primary_host_reconnect_handback(env, monkeypatch):
    client, _old, auth, Session, stacks = env
    monkeypatch.setenv("STACKS_DIR", str(stacks))
    party = _create(client, auth)
    amy = _join_and_promote(client, auth, Session, party["id"])
    client.post(f"/api/parties/{party['id']}/heartbeat", json={"timeout_s": 5}, headers=auth["Justin"])
    with Session() as db:
        row = db.get(Party, party["id"])
        row.host_heartbeat_at = utcnow() - timedelta(seconds=30)
        db.commit()
        host = db.query(User).filter(User.display_name == "Justin").one()
        cohost = db.get(User, amy.id)
        stamp_heartbeat(db, row, cohost)
        promote_takeover(db, row, cohost, reason="manual")
    denied = client.post(f"/api/parties/{party['id']}/handback", headers=auth["Amy"])
    assert denied.status_code == 403
    back = client.post(f"/api/parties/{party['id']}/heartbeat", json={}, headers=auth["Justin"])
    assert back.status_code == 200, back.text
    claimed = client.post(f"/api/parties/{party['id']}/handback", headers=auth["Justin"])
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["failover"]["active"] is False
    again = client.post(f"/api/parties/{party['id']}/handback", headers=auth["Justin"])
    assert again.status_code == 200
    assert again.json()["failover"]["idempotent"] is True
    room = client.get(f"/api/parties/{party['id']}", headers=auth["Justin"]).json()["party"]
    assert room["is_host"] is True
    assert room["failover"]["active"] is False
    assert room["failover"]["banner"] is None
    member_ids = {row["id"] for row in client.get(f"/api/parties/{party['id']}", headers=auth["Amy"]).json()["members"]}
    assert amy.id in member_ids


def test_replica_keeps_stack_progress_for_resume(env, monkeypatch, tmp_path):
    client, _old, auth, Session, stacks = env
    monkeypatch.setenv("STACKS_DIR", str(stacks))
    party = _create(client, auth)
    _join_and_promote(client, auth, Session, party["id"])
    stack = stacks / "party-stack"
    stack.mkdir(parents=True)
    (stack / "incoming").mkdir()
    (stack / "incoming" / "up.json").write_text(
        '{"id":"up-1","member":"2","filename":"next.fits","status":"uploading"}',
        encoding="utf-8",
    )
    (stack / "manifest.json").write_text(
        """{
          "id": "party-stack",
          "party_id": %d,
          "members": {"1": {"status": "active", "calibration": {"flat": true, "dark": true}}},
          "subs": {
            "s1": {"id": "s1", "sha256": "aaa111", "member": "1", "status": "accepted", "header": {"exptime": 60}},
            "s2": {"id": "s2", "sha256": "bbb222", "member": "2", "status": "queued"}
          },
          "last_render": {"version": 7}
        }""" % party["id"],
        encoding="utf-8",
    )
    replica = client.get(f"/api/parties/{party['id']}/replica", headers=auth["Amy"])
    assert replica.status_code == 200, replica.text
    body = replica.json()["replica"]
    assert body["target"]["name"]
    assert body["stack"]["stack_version"] == 7
    assert "aaa111" in body["stacked_hashes"]
    assert body["calibration"]["members"]["1"]["flat"] is True
    assert body["incoming"][0]["id"] == "up-1"
    assert "s2" in body["resume"]["pending_frame_ids"]
    denied = client.get(f"/api/parties/{party['id']}/replica", headers=auth["Eve"])
    assert denied.status_code == 403
    resume = client.post(f"/api/parties/{party['id']}/replica/resume", headers=auth["Amy"])
    assert resume.status_code == 200, resume.text
    plan = resume.json()["resume"]
    assert plan["rejoin_required"] is False
    assert "aaa111" in plan["already_stacked"]
    again = client.post(f"/api/parties/{party['id']}/replica/resume", headers=auth["Amy"])
    assert again.json()["resume"]["already_stacked"] == plan["already_stacked"]
    with Session() as db:
        row = db.get(Party, party["id"])
        snapshot = write_replica(db, row)
        db.commit()
        assert resume_plan(read_replica(party["id"]))["accepted_count"] == snapshot["stack"]["accepted_count"]


def test_manual_takeover_requires_the_host_to_be_offline(env):
    client, _old, auth, Session, _stacks = env
    party = _create(client, auth)
    _join_and_promote(client, auth, Session, party["id"])
    client.post(f"/api/parties/{party['id']}/heartbeat", json={"timeout_s": 45}, headers=auth["Justin"])
    blocked = client.post(f"/api/parties/{party['id']}/failover", json={}, headers=auth["Amy"])
    assert blocked.status_code == 409
    assert "online" in blocked.json()["detail"].lower()


def test_maybe_failover_skips_a_party_that_never_heartbeated(env):
    client, _old, auth, Session, _stacks = env
    party = _create(client, auth)
    _join_and_promote(client, auth, Session, party["id"])
    with Session() as db:
        row = db.get(Party, party["id"])
        assert row.host_heartbeat_at is None
        assert maybe_failover(db, row) is None
        member = db.query(PartyMember).filter(PartyMember.party_id == party["id"], PartyMember.role == "co-host").one()
        assert member.role == "co-host"
        host = db.query(User).filter(User.display_name == "Justin").one()
        assert handback(db, row, host)["idempotent"] is True
