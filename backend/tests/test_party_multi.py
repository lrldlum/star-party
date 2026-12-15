"""Many parties at once, any target, host changes the target (Nov 21 2026)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import party_routes
from app.db import Base
from app.models import Nomination, Party, PartyMember, PartyMessage, Target, User, utcnow
from app.pipeline import targets
from app.security import user_token


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(party_routes, "session", Session)
    monkeypatch.setattr(party_routes, "maybe_close_voting", lambda db, party: party)
    db = Session()
    users = [User(email=f"{n.lower()}@example.com", password_hash="x", display_name=n) for n in ("Justin", "Amy", "Eve")]
    db.add_all(users)
    db.commit()
    # An existing live party made the old way (vote on M45), like party 3.
    m45 = Target(name="M45 · Pleiades", center_ra=56.85, center_dec=24.1167)
    db.add(m45)
    db.commit()
    old = Party(host_user_id=users[0].id, status="live", night_label="Saturday 21 November",
                vote_closes_at=utcnow(), target_id=m45.id, created_at=utcnow() - timedelta(hours=1))
    db.add(old)
    db.commit()
    nom = Nomination(party_id=old.id, user_id=None, name="M45 · Pleiades", ra=56.85, dec=24.1167)
    db.add(nom)
    db.commit()
    old.winning_nomination_id = nom.id
    db.add(PartyMember(party_id=old.id, user_id=users[0].id))
    db.commit()
    app = FastAPI()
    app.include_router(party_routes.router)
    client = TestClient(app)
    auth = {u.display_name: {"Authorization": f"Bearer {user_token(u.id)}"} for u in users}
    yield client, old.id, auth, Session, tmp_path / "stacks"
    db.close()


def test_target_search_covers_messier_ngc_ic_and_names():
    assert targets.search("M45")[0]["designation"] == "M45"
    assert targets.search("messier 31")[0]["designation"] == "M31"
    assert targets.search("ngc7000")[0]["name"] == "NGC 7000 · North America Nebula"
    assert targets.search("NGC 7000")[0]["designation"] == "NGC 7000"
    assert targets.search("IC 434")[0]["common_name"] == "Horsehead Nebula"
    assert targets.search("pleiades")[0]["designation"] == "M45"
    assert targets.search("Andromeda")[0]["designation"] == "M31"
    assert targets.search("NGC 1976")[0]["designation"] == "M42"  # alias resolves to the Messier entry
    assert len([r for r in targets._rows() if r["ids"][0].startswith("M ")]) == 110
    assert len(targets._rows()) > 10000
    c = targets.search("05h35m17s -05d23m28s")[0]
    assert c["source"] == "coordinates" and abs(c["ra"] - 83.8208) < 1e-3 and abs(c["dec"] + 5.3911) < 1e-3
    assert targets.search("zzzz nothing") == []


def test_guess_from_fits_object_plan_and_folder():
    assert targets.guess_from_text("M 45")["designation"] == "M45"
    assert targets.guess_from_text(None, "Plan_NGC7000_mosaic")["designation"] == "NGC 7000"
    assert targets.guess_from_text(None, None, "Autorun/Light/IC434")["designation"] == "IC 434"
    assert targets.guess_from_text("Light_M31_300.0s_Bin1_20261121.fit")["designation"] == "M31"
    assert targets.guess_from_text("Pleiades")["designation"] == "M45"
    assert targets.guess_from_text("Light", "", None) is None


def test_search_and_guess_routes(env):
    client = env[0]
    r = client.get("/api/targets/search", params={"q": "north america"}).json()
    assert r["results"][0]["designation"] == "NGC 7000" and "SIMBAD" in r["credit"]
    g = client.get("/api/targets/guess", params={"object": "", "folder": "Light/M42"}).json()
    assert g["suggestion"]["designation"] == "M42"


def test_create_many_parties_any_target_and_list_open(env):
    client, old_id, auth, Session, _ = env
    assert client.post("/api/parties", json={"target": {"name": "M31"}}).status_code == 401
    assert client.post("/api/parties", json={"target": {"name": "nope nothing"}}, headers=auth["Amy"]).status_code == 400
    a = client.post("/api/parties", json={"target": {"name": "NGC 7000"}}, headers=auth["Amy"])
    assert a.status_code == 200, a.text
    a = a.json()
    assert a["status"] == "live" and a["target"]["name"] == "NGC 7000 · North America Nebula" and a["is_host"]
    assert a["member_count"] == 1
    b = client.post("/api/parties", json={"target": {"name": "Veil East", "ra": 312.75, "dec": 30.68}},
                    headers=auth["Eve"]).json()
    assert b["target"]["name"] == "Veil East" and b["status"] == "live"
    v = client.post("/api/parties", json={"voting": True, "target": {"name": "M33"}}, headers=auth["Eve"]).json()
    assert v["status"] == "voting" and v["nominations"][0]["name"].startswith("M33")
    listed = client.get("/api/parties", params={"status": "open"}, headers=auth["Justin"]).json()["parties"]
    assert {p["id"] for p in listed} == {old_id, a["id"], b["id"], v["id"]}
    mine = {p["id"]: p["is_member"] for p in listed}
    assert mine[old_id] is True and mine[a["id"]] is False
    # Justin joins two more parties; he is in three at once.
    for pid in (a["id"], b["id"]):
        assert client.post(f"/api/parties/{pid}/join", headers=auth["Justin"]).status_code == 200
    listed = client.get("/api/parties?status=open", headers=auth["Justin"]).json()["parties"]
    assert sum(p["is_member"] for p in listed) == 3
    assert next(p for p in listed if p["id"] == a["id"])["member_count"] == 2
    assert client.get("/api/parties?status=closed").json()["parties"] == []


def test_current_stays_compatible_for_old_builds(env):
    client, old_id, auth, *_ = env
    before = client.get("/api/parties/current", headers=auth["Justin"]).json()
    assert before["party"]["id"] == old_id and before["party"]["status"] == "live"
    assert before["party"]["target"]["name"] == "M45 · Pleiades"
    newer = client.post("/api/parties", json={"target": {"name": "M31"}}, headers=auth["Amy"]).json()
    # Justin is still pointed at his own party, not the newest one.
    assert client.get("/api/parties/current", headers=auth["Justin"]).json()["party"]["id"] == old_id
    # Amy hosts the newer one; signed-out callers get the newest open party.
    assert client.get("/api/parties/current", headers=auth["Amy"]).json()["party"]["id"] == newer["id"]
    assert client.get("/api/parties/current").json()["party"]["id"] == newer["id"]
    # Eve joins the old party: that is her current one.
    client.post(f"/api/parties/{old_id}/join", headers=auth["Eve"])
    assert client.get("/api/parties/current", headers=auth["Eve"]).json()["party"]["id"] == old_id
    room = client.get(f"/api/parties/{old_id}", headers=auth["Justin"]).json()
    assert room["party"]["id"] == old_id and room["party"]["target_id"] == before["party"]["target_id"]


def test_host_changes_target_old_subs_kept_in_retired_stack(env):
    from app.engine.session import StackSession

    client, old_id, auth, Session, stacks = env
    stacks.mkdir(parents=True)
    s = StackSession.create(stacks / "abcdef123456", name="Star Party stack", session_id="abcdef123456", party_id=old_id)
    s.join("1", "Justin", host=True)
    assert client.patch(f"/api/parties/{old_id}", json={"target": {"name": "M31"}}, headers=auth["Amy"]).status_code == 403
    assert client.patch(f"/api/parties/{old_id}", json={"target": {"name": "xx no"}}, headers=auth["Justin"]).status_code == 400
    r = client.patch(f"/api/parties/{old_id}", json={"target": {"name": "NGC 7000"}}, headers=auth["Justin"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["target"]["name"] == "NGC 7000 · North America Nebula"
    assert body["change"]["retired_stacks"][0]["engine_stack_id"] == "abcdef123456"
    assert body["previous_stacks"][0]["engine_stack_id"] == "abcdef123456"
    m = StackSession(stacks / "abcdef123456").m
    assert m["party_id"] is None and m["retired_party_id"] == old_id  # nothing deleted, just detached
    with Session() as db:
        last = db.scalars(select(PartyMessage).where(PartyMessage.party_id == old_id).order_by(PartyMessage.id)).all()[-1]
        assert "changed the target from M45 · Pleiades to NGC 7000" in last.body
        expect = targets.resolve("NGC 7000")
        assert expect is not None
        assert db.get(Target, db.get(Party, old_id).target_id).center_ra == pytest.approx(expect["ra"], abs=0.02)
        assert db.scalar(select(Target).where(Target.name == "M45 · Pleiades")) is not None
    # Same field again (tiny nudge): no stack is retired.
    r2 = client.patch(f"/api/parties/{old_id}", json={"target": {"name": "North America", "ra": 314.8, "dec": 44.4}},
                      headers=auth["Justin"]).json()
    assert r2["change"]["retired_stacks"] == []


def test_host_picks_target_on_a_voting_party_and_closed_is_refused(env):
    client, old_id, auth, Session, _ = env
    v = client.post("/api/parties", json={"voting": True}, headers=auth["Amy"]).json()
    assert v["status"] == "voting" and len(v["nominations"]) == 4  # the usual suggestions
    r = client.patch(f"/api/parties/{v['id']}", json={"target": {"ra": 83.82, "dec": -5.39}}, headers=auth["Amy"]).json()
    assert r["status"] == "live" and r["target"]["name"].startswith("M42")
    client.post(f"/api/parties/{v['id']}/end", headers=auth["Amy"])
    assert client.patch(f"/api/parties/{v['id']}", json={"target": {"name": "M31"}}, headers=auth["Amy"]).status_code == 409


def test_nominate_any_catalog_object(env):
    client, old_id, auth, *_ = env
    v = client.post("/api/parties", json={"voting": True}, headers=auth["Amy"]).json()
    r = client.post(f"/api/parties/{v['id']}/nominations", json={"name": "NGC 891"}, headers=auth["Amy"])
    assert r.status_code == 200, r.text
    assert any(n["name"].startswith("NGC 891") for n in r.json()["nominations"])


def test_live_party_target_checks_every_live_party(env):
    from app.party_logic import live_party_target

    client, old_id, auth, Session, _ = env
    client.post("/api/parties", json={"target": {"name": "M31"}}, headers=auth["Amy"])
    with Session() as db:
        assert live_party_target(db, 56.85, 24.11).name == "M45 · Pleiades"
        assert live_party_target(db, 10.68, 41.27) is not None
        assert live_party_target(db, 200.0, -60.0) is None


def test_target_change_is_host_only_and_pushed_to_members(env, monkeypatch):
    from app import party_hub

    client, old_id, auth, Session, stacks = env
    sent = []
    monkeypatch.setattr(party_hub.hub, "publish", lambda pid, payload: sent.append((pid, payload)))
    r = client.patch(f"/api/parties/{old_id}", json={"target": {"name": "M31", "ra": 10.68, "dec": 41.27}}, headers=auth["Amy"])
    assert r.status_code == 403 and sent == []
    bad = client.patch(f"/api/parties/{old_id}", json={"target": {"ra": 400, "dec": 0}}, headers=auth["Justin"])
    assert bad.status_code == 400 and "RA must be" in bad.json()["detail"]
    r = client.patch(f"/api/parties/{old_id}", json={"target": {"name": "My field", "ra": 83.822083, "dec": -5.391111}},
                     headers=auth["Justin"])
    assert r.status_code == 200, r.text
    assert sent and sent[-1][0] == old_id
    assert sent[-1][1]["type"] == "party" and sent[-1][1]["event"] == "target"
    assert sent[-1][1]["target"]["ra"] == pytest.approx(83.822083)
