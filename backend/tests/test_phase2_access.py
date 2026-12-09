"""Phase 2 access, scored votes, and framing lock. Each test uses its own sqlite and leaves nothing behind."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.db import _SQLITE_COLUMNS
from app.party_access import ON_TARGET_ARCMIN, VOTE_WIN_ORDER, offset_band, pick_winner
from app.phase2_pages import format_countdown
from app.phase2_pages import render_sample
from test_party_multi import env  # noqa: F401


def _voting(client, auth, who="Justin", **extra):
    body = {"voting": True, "name": extra.pop("name", "Phase 2"), **extra}
    response = client.post("/api/parties", json=body, headers=auth[who])
    assert response.status_code == 200, response.text
    return response.json()


def test_votes_decide_guide_score_breaks_ties_and_a_veto_cannot_win():
    assert VOTE_WIN_ORDER == ("votes", "guide_score", "host_pick")
    more_votes = pick_winner([
        {"id": 1, "votes": 5, "total": 40, "user_id": 2, "vetoed": False},
        {"id": 2, "votes": 1, "total": 99, "user_id": 3, "vetoed": False},
    ], "votes", host_id=2)
    assert more_votes["id"] == 1
    guide_breaks_the_tie = pick_winner([
        {"id": 1, "votes": 3, "total": 40, "user_id": 2, "vetoed": False},
        {"id": 2, "votes": 3, "total": 90, "user_id": 8, "vetoed": False},
    ], "votes", host_id=2)
    assert guide_breaks_the_tie["id"] == 2
    host_pick = pick_winner([
        {"id": 5, "votes": 2, "total": 70, "user_id": 8, "vetoed": False},
        {"id": 4, "votes": 2, "total": 70, "user_id": 3, "vetoed": False},
    ], "votes", host_id=3)
    assert host_pick["id"] == 4
    vetoed_never_wins = pick_winner([
        {"id": 1, "total": 99, "user_id": 1, "votes": 9, "vetoed": True},
        {"id": 2, "total": 10, "user_id": 2, "votes": 1, "vetoed": False},
    ], "votes", host_id=1)
    assert vetoed_never_wins["id"] == 2
    now = datetime(2026, 12, 8, 4, 36, tzinfo=timezone.utc)
    open_vote = format_countdown(now.replace(hour=6, minute=0), now)
    assert open_vote["clock"] == "1h 24m" and open_vote["closed"] is False
    assert format_countdown(now, now)["clock"] == "Closed"


def test_on_target_is_within_two_arcminutes():
    assert ON_TARGET_ARCMIN == 2
    assert offset_band(0.3) == "on"
    assert offset_band(2) == "on"
    assert offset_band(2.1) == "near"
    assert offset_band(6.2) == "far"
    assert offset_band(None) == "offline"


def test_unlisted_is_hidden_from_search_and_listing(env):
    client, _old, auth, _Session, _ = env
    made = _voting(client, auth, name="Hidden Dell", visibility="unlisted")
    open_ids = [row["id"] for row in client.get("/api/parties?status=open").json()["parties"]]
    assert made["id"] not in open_ids
    found = client.get("/api/parties?status=open&q=Hidden").json()["parties"]
    assert found == []
    mine = [row["id"] for row in client.get("/api/parties", headers=auth["Justin"]).json()["parties"]]
    assert made["id"] in mine
    assert client.get(f"/api/parties/{made['id']}", headers=auth["Amy"]).status_code == 200
    blob = client.get(f"/api/parties/{made['id']}", headers=auth["Amy"]).text
    assert "12.345678" not in blob


def test_invite_only_waits_for_approval_and_terms(env):
    client, _old, auth, _Session, _ = env
    made = _voting(
        client, auth, name="Invite Night", visibility="invite",
        voting_policy="One vote each.", acquisition_policy="Lights only.", export_policy="The host may share the stack.",
    )
    pid = made["id"]
    site = client.patch(f"/api/parties/{pid}/site", json={"latitude": 12.25, "longitude": -42.5},
                        headers=auth["Justin"])
    assert site.status_code == 200
    assert site.json()["site"]["latitude"] == 12.25
    refused = client.post(f"/api/parties/{pid}/join", json={"accept_terms": False}, headers=auth["Amy"])
    assert refused.status_code == 409
    assert "terms" in refused.json()["detail"].lower()
    pending = client.post(f"/api/parties/{pid}/join", json={"accept_terms": True, "role": "contributor"}, headers=auth["Amy"])
    assert pending.status_code == 200, pending.text
    assert pending.json()["status"] == "pending"
    room = client.get(f"/api/parties/{pid}", headers=auth["Amy"]).json()
    assert room["party"]["is_member"] is False
    assert room["party"]["my_join_status"] == "pending"
    assert room["party"]["location"] is None
    assert room["party"]["site"] is None
    assert [m["display_name"] for m in room["members"]] == ["Justin"]
    assert client.post(f"/api/parties/{pid}/messages", json={"body": "hi"}, headers=auth["Amy"]).status_code == 403
    promoted = client.post(f"/api/parties/{pid}/members/{room['party']['host']['id']}/role", json={"role": "co-host"}, headers=auth["Justin"])
    assert promoted.status_code == 403
    assert client.post(f"/api/parties/{pid}/members/{_user(env, 'Amy')}/review", json={"decision": "approve"}, headers=auth["Justin"]).status_code == 200
    approved_room = client.get(f"/api/parties/{pid}", headers=auth["Amy"]).json()["party"]
    assert approved_room["my_join_status"] == "active"
    eve = client.post(f"/api/parties/{pid}/join", json={"accept_terms": True}, headers=auth["Eve"])
    assert eve.json()["status"] == "pending"
    assert client.post(f"/api/parties/{pid}/veto", json={"nomination_id": 1, "reason": "no"}, headers=auth["Amy"]).status_code == 403
    amy_id = _user(env, "Amy")
    assert client.post(f"/api/parties/{pid}/members/{amy_id}/role", json={"role": "co-host"}, headers=auth["Justin"]).status_code == 200
    eve_id = _user(env, "Eve")
    approved = client.post(f"/api/parties/{pid}/members/{eve_id}/review", json={"decision": "approve"}, headers=auth["Amy"])
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "active"
    assert client.post(f"/api/parties/{pid}/framing", json={
        "ra": 83.8, "dec": -5.4, "reference_field": "M42", "rotation_deg": 1,
    }, headers=auth["Amy"]).status_code == 403
    assert client.post(f"/api/parties/{pid}/publish", headers=auth["Amy"]).status_code == 200


def test_capacity_blocks_a_rig_and_a_spectator_cannot_upload(env, monkeypatch):
    client, _old, auth, Session, _ = env
    made = client.post("/api/parties", json={"target": {"name": "M42", "ra": 83.82, "dec": -5.39}, "max_rigs": 1, "name": "Full"}, headers=auth["Justin"])
    assert made.status_code == 200, made.text
    pid = made.json()["id"]
    blocked = client.post(f"/api/parties/{pid}/join", json={"role": "contributor"}, headers=auth["Amy"])
    assert blocked.status_code == 409
    assert "capacity" in blocked.json()["detail"].lower()
    joined = client.post(f"/api/parties/{pid}/join", json={"role": "spectator"}, headers=auth["Amy"])
    assert joined.status_code == 200, joined.text
    assert joined.json()["role"] == "spectator"
    assert client.post(f"/api/parties/{pid}/messages", json={"body": "watching"}, headers=auth["Amy"]).status_code == 200
    amy = _user(env, "Amy")
    monkeypatch.setattr("app.db.session", Session)
    from app import engine_routes

    class Stack:
        m = {"party_id": pid, "members": {str(amy): {"status": "active"}}, "retired_party_id": None}

    monkeypatch.setattr(engine_routes, "_open", lambda _stack: Stack())
    monkeypatch.setattr(engine_routes, "_member_of", lambda _s, _who: {"status": "active"})
    upload = Mock()
    with pytest.raises(HTTPException) as raised:
        engine_routes.upload_sub("abc123", file=upload, frame_type="light", rig="default", rig_id=None, job_id=None, who={"id": str(amy)}, request=None)
    assert raised.value.status_code == 403
    upload.read.assert_not_called()
    with pytest.raises(HTTPException) as download:
        engine_routes._can_download(Stack(), {"id": str(amy)})
    assert download.value.status_code == 403
    assert client.post(f"/api/parties/{pid}/publish", headers=auth["Amy"]).status_code == 403


def test_one_vote_deadline_veto_and_framing_versions(env, monkeypatch):
    client, _old, auth, Session, _ = env
    made = _voting(client, auth, name="Ballot", visibility="public")
    pid = made["id"]
    assert client.post(f"/api/parties/{pid}/join", json={}, headers=auth["Amy"]).status_code == 200
    first = made["nominations"][0]["id"]
    second = made["nominations"][1]["id"]
    assert client.post(f"/api/parties/{pid}/votes", json={"nomination_id": first}, headers=auth["Amy"]).status_code == 200
    again = client.post(f"/api/parties/{pid}/votes", json={"nomination_id": second}, headers=auth["Amy"])
    assert again.status_code == 200, again.text
    card = next(item for item in again.json()["nominations"] if item["id"] == second)
    other = next(item for item in again.json()["nominations"] if item["id"] == first)
    assert card["votes"] == 1 and card["mine"] is True and other["votes"] == 0
    assert again.json()["tally"]["ballots"] == 1
    bare = client.post(f"/api/parties/{pid}/veto", json={"nomination_id": second, "reason": "  "}, headers=auth["Justin"])
    assert bare.status_code == 400
    vetoed = client.post(f"/api/parties/{pid}/veto", json={"nomination_id": second, "reason": "Below the tree line for too much of the night."}, headers=auth["Justin"])
    assert vetoed.status_code == 200, vetoed.text
    assert any(row["reason"].startswith("Below") for row in vetoed.json()["vetoes"])
    chat = client.get(f"/api/parties/{pid}/messages", headers=auth["Justin"]).json()["messages"]
    assert any("Below the tree line" in row["body"] for row in chat)
    # A spectator who joined another way cannot add a second ballot. Amy already voted once.
    client.post(f"/api/parties/{pid}/members/{_user(env, 'Amy')}/role", json={"role": "spectator"}, headers=auth["Justin"])
    assert client.post(f"/api/parties/{pid}/votes", json={"nomination_id": first}, headers=auth["Amy"]).status_code == 403

    from app import party_routes
    from app.party_logic import maybe_close_voting

    monkeypatch.setattr(party_routes, "maybe_close_voting", maybe_close_voting)
    with Session() as db:
        from app.models import Party
        party = db.get(Party, pid)
        party.vote_closes_at = party.vote_closes_at - timedelta(days=3)
        db.commit()
    closed = client.post(f"/api/parties/{pid}/votes", json={"nomination_id": first}, headers=auth["Justin"])
    assert closed.status_code == 400
    room = client.get(f"/api/parties/{pid}", headers=auth["Justin"]).json()["party"]
    assert room["status"] == "live"
    assert room["framing"]["version"] == 1
    assert room["framing"]["suggested"] is True and room["framing"]["forced"] is False
    assert room["framing"]["tolerance_arcmin"] == 2
    updated = client.post(f"/api/parties/{pid}/framing", json={
        "ra": 83.82, "dec": -5.39, "reference_field": "M42", "rotation_deg": 12, "filters": ["L", "Ha"],
    }, headers=auth["Justin"])
    assert updated.status_code == 200, updated.text
    assert updated.json()["framing"]["version"] == 2
    assert updated.json()["framing"]["versions"][0]["version"] == 1
    notes = client.get(f"/api/parties/{pid}/messages", headers=auth["Justin"]).json()["messages"]
    assert any("v2" in row["body"] and "suggested" in row["body"].lower() for row in notes)
    assert "12.345678" not in updated.text and "latitude" not in updated.json()["framing"]
    refused = client.patch(f"/api/parties/{pid}/access", json={"remote_control": True}, headers=auth["Justin"])
    assert refused.status_code == 400


def test_a_vetoed_candidate_never_leads_and_the_winner_waits_for_the_deadline(env, monkeypatch):
    client, _old, auth, Session, _ = env
    made = _voting(client, auth, name="Ballot call")
    pid = made["id"]
    popular = made["nominations"][0]["id"]
    other = made["nominations"][1]["id"]
    assert client.post(f"/api/parties/{pid}/join", headers=auth["Amy"]).status_code == 200
    assert client.post(f"/api/parties/{pid}/join", headers=auth["Eve"]).status_code == 200
    assert client.post(f"/api/parties/{pid}/votes", json={"nomination_id": popular}, headers=auth["Amy"]).status_code == 200
    assert client.post(f"/api/parties/{pid}/votes", json={"nomination_id": popular}, headers=auth["Eve"]).status_code == 200
    veto = client.post(f"/api/parties/{pid}/veto", json={"nomination_id": other, "reason": "Not tonight."}, headers=auth["Justin"])
    assert veto.status_code == 200, veto.text
    open_room = client.get(f"/api/parties/{pid}", headers=auth["Justin"]).json()["party"]
    assert open_room["ballot"]["phase"] == "leading"
    assert open_room["ballot"]["nomination_id"] == popular
    assert open_room["leading_id"] == popular
    assert open_room["ballot"]["nomination_id"] != other
    vetoed = next(item for item in open_room["nominations"] if item["id"] == other)
    assert vetoed["vetoed"] is True and vetoed["votes"] == 0

    from app import party_routes
    from app.party_logic import maybe_close_voting

    monkeypatch.setattr(party_routes, "maybe_close_voting", maybe_close_voting)
    with Session() as db:
        from app.models import Party
        party = db.get(Party, pid)
        party.vote_closes_at = party.vote_closes_at - timedelta(days=2)
        db.commit()
    assert client.get(f"/api/parties/{pid}", headers=auth["Justin"]).status_code == 200
    closed = client.get(f"/api/parties/{pid}", headers=auth["Justin"]).json()["party"]
    assert closed["status"] == "live"
    assert closed["ballot"]["phase"] == "winner"
    assert closed["ballot"]["nomination_id"] == popular
    assert closed["winning_nomination_id"] == popular or closed["ballot"]["nomination_id"] == popular


def test_spectator_cannot_promote_themselves(env):
    client, _old, auth, _Session, _ = env
    made = _voting(client, auth, name="Ranks", visibility="invite", voting_policy="One vote.",
                   acquisition_policy="Lights.", export_policy="Host shares.")
    pid = made["id"]
    amy = _user(env, "Amy")
    assert client.post(f"/api/parties/{pid}/join", json={"accept_terms": True, "role": "spectator"}, headers=auth["Amy"]).json()["status"] == "pending"
    assert client.post(f"/api/parties/{pid}/members/{amy}/review", json={"decision": "approve", "role": "spectator"}, headers=auth["Justin"]).status_code == 200
    upgraded = client.post(f"/api/parties/{pid}/join", json={"accept_terms": True, "role": "contributor"}, headers=auth["Amy"])
    assert upgraded.status_code == 200, upgraded.text
    assert upgraded.json()["status"] == "pending"
    assert upgraded.json()["role"] == "contributor"
    room = client.get(f"/api/parties/{pid}", headers=auth["Amy"]).json()
    assert room["party"]["is_member"] is False
    assert client.post(f"/api/parties/{pid}/members/{amy}/role", json={"role": "contributor"}, headers=auth["Justin"]).status_code == 404
    # Still pending, so the host approves the upgrade.
    assert client.post(f"/api/parties/{pid}/members/{amy}/review", json={"decision": "approve", "role": "contributor"}, headers=auth["Justin"]).json()["role"] == "contributor"


def test_invite_only_is_hidden_and_framing_is_members_only(env):
    client, _old, auth, _Session, _ = env
    made = _voting(client, auth, name="Closed Door", visibility="invite")
    pid = made["id"]
    anon = [row["id"] for row in client.get("/api/parties?status=open").json()["parties"]]
    outsider = [row["id"] for row in client.get("/api/parties?status=open", headers=auth["Amy"]).json()["parties"]]
    assert pid not in anon and pid not in outsider
    host = [row["id"] for row in client.get("/api/parties", headers=auth["Justin"]).json()["parties"]]
    assert pid in host
    assert client.get(f"/api/parties/{pid}/framing").status_code == 401
    assert client.get(f"/api/parties/{pid}/framing", headers=auth["Amy"]).status_code == 403
    assert client.get(f"/api/parties/{pid}/framing", headers=auth["Justin"]).status_code == 200


def test_stack_routes_deny_pending_denied_and_outsiders(env, monkeypatch, tmp_path):
    client, _old, auth, Session, _ = env
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setattr("app.db.session", Session)
    from fastapi import FastAPI

    from app import engine_routes
    from app.models import User
    from app.security import user_token

    app = FastAPI()
    app.include_router(engine_routes.router)
    stacks = __import__("fastapi.testclient", fromlist=["TestClient"]).TestClient(app)
    made = client.post("/api/parties", json={
        "target": {"name": "M42", "ra": 83.82, "dec": -5.39}, "visibility": "invite", "name": "Stack gate",
        "voting_policy": "One vote.", "acquisition_policy": "Lights.", "export_policy": "Host shares.",
    }, headers=auth["Justin"])
    assert made.status_code == 200, made.text
    pid = made.json()["id"]
    created = stacks.post("/api/stacks", json={"name": "Night", "party_id": pid}, headers=auth["Justin"])
    assert created.status_code == 200, created.text
    sid = created.json()["id"]
    amy = _user(env, "Amy")
    eve = _user(env, "Eve")
    assert client.post(f"/api/parties/{pid}/join", json={"accept_terms": True, "role": "contributor"}, headers=auth["Amy"]).json()["status"] == "pending"
    assert client.post(f"/api/parties/{pid}/join", json={"accept_terms": True, "role": "contributor"}, headers=auth["Eve"]).json()["status"] == "pending"
    assert client.post(f"/api/parties/{pid}/members/{eve}/review", json={"decision": "deny"}, headers=auth["Justin"]).json()["status"] == "denied"

    def denied(who):
        assert stacks.post(f"/api/stacks/{sid}/join", headers=auth[who]).status_code == 403
        assert stacks.get(f"/api/stacks/{sid}/downloads", headers=auth[who]).status_code == 403
        up = stacks.post(f"/api/stacks/{sid}/subs", headers=auth[who], files={"file": ("x.fits", b"not fits", "application/octet-stream")}, data={"rig": "default"})
        assert up.status_code == 403, up.text
        assert sid not in [row["id"] for row in stacks.get(f"/api/stacks?party_id={pid}", headers=auth[who]).json()["stacks"]]

    denied("Amy")   # pending
    denied("Eve")   # denied
    with Session() as db:
        outsider = User(email="out@example.com", password_hash="x", display_name="Out")
        db.add(outsider)
        db.commit()
        out_auth = {"Authorization": f"Bearer {user_token(outsider.id)}"}
    assert stacks.post(f"/api/stacks/{sid}/join", headers=out_auth).status_code == 403
    assert stacks.get(f"/api/stacks/{sid}/downloads", headers=out_auth).status_code == 403
    outsider_up = stacks.post(
        f"/api/stacks/{sid}/subs", headers=out_auth,
        files={"file": ("x.fits", b"not fits", "application/octet-stream")}, data={"rig": "default"})
    assert outsider_up.status_code == 403, outsider_up.text
    assert stacks.post("/api/stacks", json={"name": "Nope", "party_id": pid}, headers=auth["Amy"]).status_code == 403
    assert client.post(f"/api/parties/{pid}/members/{amy}/review", json={"decision": "approve", "role": "contributor"}, headers=auth["Justin"]).json()["role"] == "contributor"
    # An active contributor still cannot open the party's stack. A co-host can.
    assert stacks.post("/api/stacks", json={"name": "Nope", "party_id": pid}, headers=auth["Amy"]).status_code == 403
    assert client.post(f"/api/parties/{pid}/members/{amy}/role", json={"role": "co-host"}, headers=auth["Justin"]).status_code == 200
    opened = stacks.post("/api/stacks", json={"name": "Co-host", "party_id": pid}, headers=auth["Amy"])
    assert opened.status_code == 200, opened.text
    assert eve


def test_score_payload_does_not_carry_home_coordinates(env):
    client, _old, auth, Session, _ = env
    made = _voting(client, auth, name="Sky")
    with Session() as db:
        from app.models import User
        amy = db.query(User).filter(User.display_name == "Amy").one()
        amy.latitude = 12.345678
        amy.longitude = 98.765432
        db.commit()
    client.post(f"/api/parties/{made['id']}/join", headers=auth["Amy"])
    body = client.get(f"/api/parties/{made['id']}", headers=auth["Amy"]).json()
    dumped = str(body["party"]["nominations"])
    assert "12.345678" not in dumped and "98.765432" not in dumped
    score = body["party"]["nominations"][0]["score"]
    assert "latitude" not in score and "longitude" not in score
    assert set(score["parts"]) == {"alt", "moon", "sky", "filters"}


def test_phase2_pages_and_migration_names():
    settings = render_sample("settings", "windows")
    vote = render_sample("vote", "windows")
    phone = render_sample("settings", "phone")
    framing = render_sample("framing", "windows")
    phone_frame = render_sample("framing", "phone")
    assert 'data-testid="party-switcher"' in settings
    assert 'class="ni on"' not in settings
    assert 'data-testid="vote-screen"' in vote and 'data-testid="vote-tally"' in vote
    assert "Most votes win" in vote
    assert "1h 24m" in vote and 'data-phase="leading"' in vote
    assert "SUGGESTED · NOT A COMMAND" not in vote
    assert "SUGGESTED · NOT A COMMAND" in framing
    assert 'data-testid="veto-target"' in vote
    assert "rotate(12deg)" in framing and "aspect-ratio:2.9/1.9" in framing
    assert "M42 Orion Nebula" in vote.split('data-testid="vote-result"')[1][:400]
    assert "before the deadline" not in vote
    assert 'data-testid="join-flow"' in phone and 'data-testid="accept-terms"' in phone
    assert 'data-testid="framing-lock"' in framing and "within 2" in framing
    assert 'data-testid="framing-lock"' in phone_frame
    phone_vote = render_sample("vote", "phone")
    assert "1 vote" in phone_vote and "1 votes" not in phone_vote
    assert "Veto candidate" in phone_vote and 'class="tally"' in phone_vote
    assert "Within 2′. Re-center only if you drift past 2′, then plate solve." in phone_frame
    assert framing.count("HOST ONLY") == 1
    assert "grid-template-columns:minmax(0,1fr) 300px" in vote
    assert 'class="req stack"' in phone and 'class="kn"' in phone
    assert "12.345678" not in settings + vote + framing
    names = {column for _table, column, _typ in _SQLITE_COLUMNS}
    for column in ("visibility", "max_rigs", "tie_break", "role", "join_status", "max_spectators"):
        assert column in names


def _user(env, name: str) -> int:
    _client, _old, _auth, Session, _ = env
    with Session() as db:
        from app.models import User
        return db.query(User).filter(User.display_name == name).one().id


def test_veto_removes_only_votes_for_its_candidate_and_rejects_new_votes(env):
    from sqlalchemy import select

    from app.models import Vote

    client, _old, auth, Session, _ = env
    made = _voting(client, auth)
    pid = made["id"]
    first, second = [candidate["id"] for candidate in made["nominations"][:2]]
    for name, nomination in (("Justin", first), ("Amy", first), ("Eve", second)):
        assert client.post(f"/api/parties/{pid}/join", headers=auth[name]).status_code == 200
        assert client.post(f"/api/parties/{pid}/votes", headers=auth[name],
                           json={"nomination_id": nomination}).status_code == 200

    veto = client.post(f"/api/parties/{pid}/veto", headers=auth["Justin"],
                       json={"nomination_id": first, "reason": "Framing blocked tonight."})
    assert veto.status_code == 200
    assert veto.json()["tally"]["ballots"] == 1
    assert next(row for row in veto.json()["nominations"] if row["id"] == first)["votes"] == 0
    for name in ("Amy", "Eve"):
        rejected = client.post(f"/api/parties/{pid}/votes", headers=auth[name], json={"nomination_id": first})
        assert rejected.status_code == 409
    with Session() as db:
        assert list(db.scalars(select(Vote.nomination_id).where(Vote.party_id == pid))) == [second]
    assert client.post(f"/api/parties/{pid}/votes", headers=auth["Amy"],
                       json={"nomination_id": second}).json()["tally"]["ballots"] == 2


@pytest.mark.parametrize("explicit", [False, True])
def test_discovery_keeps_the_creation_time_framing(env, explicit):
    import json

    from sqlalchemy import select

    from app.models import Rig, User
    from app.rigs import validate

    client, _, auth, Session, _ = env
    spec = validate({
        "name": "Imaging rig",
        "camera": {"model": "Camera", "color": "osc", "width_px": 6000, "height_px": 4000, "pixel_um": 4},
        "telescope": {"model": "Scope", "aperture_mm": 100, "focal_mm": 400},
        "reducer": {"model": "None", "factor": 1}, "binning": 1,
    })
    with Session() as db:
        amy = db.scalar(select(User).where(User.display_name == "Amy"))
        justin = db.scalar(select(User).where(User.display_name == "Justin"))
        host_rig = Rig(user_id=justin.id, name="Host scope", spec=json.dumps(spec), is_default=True)
        db.add_all([host_rig, Rig(user_id=amy.id, name="Viewer scope", spec=json.dumps(spec), is_default=True)])
        db.commit()
        rig_id = host_rig.id
    made = _voting(client, auth, **({"reference_rig_id": rig_id} if explicit else {}))

    def matching_ids():
        response = client.get("/api/parties/discover?view=matches", headers=auth["Amy"])
        assert response.status_code == 200
        return {p["id"] for p in response.json()["parties"]}

    assert made["id"] in matching_ids()
    with Session() as db:
        spec["telescope"]["focal_mm"] = 2400
        db.get(Rig, rig_id).spec = json.dumps(spec)
        db.commit()
    assert made["id"] in matching_ids()
    newer = _voting(client, auth, name="Narrow field")
    assert newer["id"] not in matching_ids()


def test_distance_bands_use_half_degree_cells():
    from types import SimpleNamespace

    from app.party_discovery import distance_band

    viewer = SimpleNamespace(latitude=0.74, longitude=0)
    # Both sites quantize to zero. Quarter-degree cells would put the
    # second site 17 miles closer, into a different distance band.
    for site in (0.01, 0.24):
        party = SimpleNamespace(latitude=site, longitude=0, visibility="public")
        assert distance_band(viewer, party) == 50
