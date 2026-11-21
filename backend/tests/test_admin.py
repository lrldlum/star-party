"""Admin-only deletes: refused for normal users and tunnelled requests; account delete needs confirm_email,
only @example.com by default, never an admin or a party host."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import admin_routes, engine_routes
from app.db import Base
from app.models import Device, Party, PartyMember, PartyMessage, User, utcnow
from app.security import user_token


@pytest.fixture()
def env(monkeypatch, tmp_path):
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(admin_routes, "session", Session)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setenv("ADMIN_EMAILS", "boss@polaroytech.com")
    monkeypatch.setenv("ADMIN_LOCAL", "0")
    db = Session()
    boss = User(email="boss@polaroytech.com", password_hash="x", display_name="Boss")
    host = User(email="justin@gmail.com", password_hash="x", display_name="Justin")
    qa = User(email="qa-1@example.com", password_hash="x", display_name="QA")
    other = User(email="eve@example.com", password_hash="x", display_name="Eve")
    db.add_all([boss, host, qa, other])
    db.commit()
    party = Party(host_user_id=host.id, status="live", night_label="Nov 21", vote_closes_at=utcnow())
    db.add(party)
    db.commit()
    db.add_all([PartyMember(party_id=party.id, user_id=qa.id), Device(user_id=qa.id, name="d", token_hash="h"),
                PartyMessage(party_id=party.id, user_id=qa.id, kind="user", body="hi")])
    db.commit()
    app = FastAPI()
    app.include_router(admin_routes.router)
    return TestClient(app), Session, {"boss": boss, "host": host, "qa": qa, "other": other, "party": party}


def A(u):
    return {"Authorization": f"Bearer {user_token(u.id)}"}


def test_normal_users_and_tunnel_are_refused(env, monkeypatch):
    c, _S, u = env
    assert c.delete(f"/api/admin/users/{u['qa'].id}?confirm_email=qa-1@example.com", headers=A(u["other"])).status_code == 403
    assert c.delete(f"/api/admin/users/{u['qa'].id}?confirm_email=qa-1@example.com").status_code == 403
    monkeypatch.setenv("ADMIN_LOCAL", "1")
    r = c.delete(f"/api/admin/users/{u['qa'].id}?confirm_email=qa-1@example.com", headers={"cf-connecting-ip": "1.2.3.4"})
    assert r.status_code == 403


def test_admin_deletes_test_account_with_cascade(env):
    c, S, u = env
    assert c.delete(f"/api/admin/users/{u['qa'].id}?confirm_email=wrong@example.com", headers=A(u["boss"])).status_code == 409
    r = c.delete(f"/api/admin/users/{u['qa'].id}?confirm_email=qa-1@example.com", headers=A(u["boss"]))
    assert r.status_code == 200, r.text
    assert r.json()["rows"]["party_members"] == 1 and r.json()["rows"]["devices"] == 1
    db = S()
    assert db.get(User, u["qa"].id) is None
    assert db.scalar(select(PartyMessage.user_id)) is None  # history kept, unattributed
    assert db.get(Party, u["party"].id) is not None


def test_guards_real_accounts_hosts_and_admins(env):
    c, _S, u = env
    assert c.delete(f"/api/admin/users/{u['host'].id}?confirm_email=justin@gmail.com", headers=A(u["boss"])).status_code == 409
    assert c.delete(f"/api/admin/users/{u['host'].id}?confirm_email=justin@gmail.com&allow_real=1", headers=A(u["boss"])).status_code == 409  # hosts a party
    assert c.delete(f"/api/admin/users/{u['boss'].id}?confirm_email=boss@polaroytech.com&allow_real=1", headers=A(u["boss"])).status_code == 409


def test_local_admin_deletes_standalone_stack_but_not_party_stack(env, monkeypatch):
    c, _S, u = env
    monkeypatch.setenv("ADMIN_LOCAL", "1")
    from app.engine.session import StackSession
    root = engine_routes.stacks_root()
    root.mkdir(parents=True, exist_ok=True)
    StackSession.create(root / "aaaaaaaaaaaa", name="t")
    StackSession.create(root / "bbbbbbbbbbbb", name="p", party_id=3)
    assert c.delete("/api/admin/stacks/bbbbbbbbbbbb", headers={"cf-ray": "x"}).status_code == 403
    assert c.delete("/api/admin/stacks/bbbbbbbbbbbb").status_code == 409
    r = c.delete("/api/admin/stacks/aaaaaaaaaaaa")
    assert r.status_code == 200 and not (root / "aaaaaaaaaaaa").exists()
    assert (root / "bbbbbbbbbbbb").exists()


def _test_party(S, host, members=()):
    db = S()
    p = Party(host_user_id=host.id, status="live", night_label="Nov 21", vote_closes_at=utcnow())
    db.add(p)
    db.commit()
    db.add_all([PartyMember(party_id=p.id, user_id=host.id)] + [PartyMember(party_id=p.id, user_id=m.id) for m in members]
               + [PartyMessage(party_id=p.id, user_id=host.id, kind="user", body="hello")])
    db.commit()
    pid = p.id
    db.close()
    return pid


def test_admin_party_delete_test_party_only(env, monkeypatch, tmp_path):
    c, S, u = env
    pid = _test_party(S, u["qa"], [u["other"]])
    # its engine stack on disk goes too
    from app.engine.session import StackSession
    StackSession.create(tmp_path / "stacks" / "abcdef123456", party_id=pid)
    assert c.delete(f"/api/admin/parties/{pid}?confirm_host_email=qa-1@example.com", headers=A(u["other"])).status_code == 403
    assert c.delete(f"/api/admin/parties/{pid}?confirm_host_email=wrong@example.com", headers=A(u["boss"])).status_code == 409
    r = c.delete(f"/api/admin/parties/{pid}?confirm_host_email=qa-1@example.com", headers=A(u["boss"]))
    assert r.status_code == 200, r.text
    assert r.json()["stacks"] == ["abcdef123456"] and r.json()["rows"]["party_members"] == 2
    db = S()
    assert db.get(Party, pid) is None
    assert db.scalar(select(User).where(User.email == "qa-1@example.com")) is not None  # host account kept
    db.close()
    assert not (tmp_path / "stacks" / "abcdef123456").exists()


def test_admin_party_delete_refuses_real_people_and_protected(env, monkeypatch):
    c, S, u = env
    # a real host (the fixture party, host justin@gmail.com)
    real = u["party"].id
    assert c.delete(f"/api/admin/parties/{real}?confirm_host_email=justin@gmail.com", headers=A(u["boss"])).status_code == 409
    # a test host but a real member joined
    mixed = _test_party(S, u["qa"], [u["host"]])
    assert c.delete(f"/api/admin/parties/{mixed}?confirm_host_email=qa-1@example.com", headers=A(u["boss"])).status_code == 409
    # protected id (party 3 by default)
    assert 3 in admin_routes.PROTECTED_PARTIES
    monkeypatch.setattr(admin_routes, "PROTECTED_PARTIES", {mixed})
    r = c.delete(f"/api/admin/parties/{mixed}?confirm_host_email=qa-1@example.com", headers=A(u["boss"]))
    assert r.status_code == 409 and "protected" in r.text
