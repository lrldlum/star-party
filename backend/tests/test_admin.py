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


def test_private_and_docker_addresses_are_not_admin(env, monkeypatch):
    monkeypatch.setenv("ADMIN_LOCAL", "1")
    c, _S, u = env
    lan = TestClient(c.app, client=("192.168.10.20", 50000))
    docker = TestClient(c.app, client=("172.17.0.1", 50000))
    path = f"/api/admin/users/{u['qa'].id}?confirm_email=qa-1@example.com"
    assert lan.delete(path).status_code == 403
    assert docker.delete(path).status_code == 403
    assert c.delete(path).status_code == 200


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


def test_party_delete_stops_running_recalibration_first(env, monkeypatch, tmp_path):
    """QA mem-fixes P3-6: deleting a party whose stack is mid-recalibration used to wait for the whole
    recalibration (~170 s at QA) behind the stack lock. Now the delete stops the stack's background jobs first:
    the job gives way at its next preempt.check() (between strips), the worker does not retry, the debounced
    master rebuild is cancelled, and the delete returns within a couple of seconds."""
    import threading
    import time

    from app.engine import heavy, preempt
    from app.engine.session import StackSession

    c, S, u = env
    pid = _test_party(S, u["qa"])
    sid = "cdef01234567"
    StackSession.create(tmp_path / "stacks" / sid, party_id=pid)
    monkeypatch.setattr(heavy, "MIN_AVAIL_MB", 0)
    calls, steps = [], []

    def slow_recalibrate(self, member_id, rig):  # a 60 s recalibration that checks for preemption like the real one
        calls.append(time.monotonic())
        for _ in range(600):
            preempt.check()
            (self.root / "tmp").mkdir(exist_ok=True)
            (self.root / "tmp" / "band.npy").write_bytes(b"x" * 1024)
            steps.append(1)
            time.sleep(0.1)
        return {"recalibrated": []}

    monkeypatch.setattr(StackSession, "recalibrate", slow_recalibrate)
    engine_routes._schedule_recalibrate(sid, "7", "default")
    monkeypatch.setattr(engine_routes, "CAL_DEBOUNCE_S", 30.0)
    engine_routes._schedule_calibration(sid, "7", "other-rig")  # a pending debounced rebuild must be cancelled
    t_end = time.monotonic() + 10
    while not steps and time.monotonic() < t_end:
        time.sleep(0.05)
    assert steps, "recalibration did not start"
    assert engine_routes._lock(sid).locked()  # it holds the stack lock, like the real one
    try:
        t0 = time.monotonic()
        r = c.delete(f"/api/admin/parties/{pid}?confirm_host_email=qa-1@example.com", headers=A(u["boss"]))
        took = time.monotonic() - t0
        assert r.status_code == 200, r.text
        assert took < 3.0, took
        st = r.json()["stopped"][0]
        assert st["stack"] == sid and not st["lock_timeout"]
        assert st["cancelled"]["rebuilds_cancelled"] == 1
        assert not (tmp_path / "stacks" / sid).exists()
        engine_routes.wait_recalibrations(timeout=5)
        n = len(steps)
        time.sleep(0.5)
        assert len(steps) == n and len(calls) == 1  # stopped for good: no retry after the preemption
        assert not (tmp_path / "stacks" / sid).exists()  # nothing recreated the directory
        with engine_routes._cal_pending_lock:
            assert not [k for k in engine_routes._cal_pending if k[0] == sid]
        engine_routes._schedule_recalibrate(sid, "7", "default")  # new background work for a deleted stack: refused
        assert not engine_routes._recal_state[(sid, "7", "default")]["running"]
    finally:
        engine_routes.stop_stack(sid)
        engine_routes.wait_recalibrations(timeout=5)
        engine_routes.resume_stack(sid)


def test_stop_stack_preempts_a_job_waiting_for_the_heavy_slot(monkeypatch):
    """A job queued behind another stack's heavy job gives up its slot wait as soon as its stack is stopped."""
    import threading
    import time

    from app.engine import heavy, preempt

    sid = "0123456789ab"
    result = {}
    holder_go = threading.Event()

    def holder():
        with heavy.slot("other stack"):
            holder_go.wait(10)

    th = threading.Thread(target=holder)
    th.start()
    time.sleep(0.2)

    def waiter():
        t0 = time.monotonic()
        try:
            with engine_routes._background(sid), heavy.slot(f"recalibrate {sid}", key=("recalibrate", sid)):
                result["ran"] = True
        except preempt.Preempted:
            result["preempted_after"] = time.monotonic() - t0

    tw = threading.Thread(target=waiter)
    tw.start()
    time.sleep(0.5)
    try:
        engine_routes.stop_stack(sid)
        tw.join(5)
        assert "ran" not in result and result["preempted_after"] < 3.0
    finally:
        holder_go.set()
        th.join(5)
        engine_routes.resume_stack(sid)


def test_stop_stack_drops_its_deferral_clocks():
    from app.engine import heavy

    heavy._first_wait[("recalibrate", "abcabcabcabc", "7", "default")] = 1.0
    heavy._first_wait[("integrate", "def0def0def0")] = 2.0
    try:
        engine_routes.stop_stack("abcabcabcabc")
        assert ("recalibrate", "abcabcabcabc", "7", "default") not in heavy._first_wait
        assert ("integrate", "def0def0def0") in heavy._first_wait
    finally:
        heavy._first_wait.pop(("integrate", "def0def0def0"), None)
        engine_routes.resume_stack("abcabcabcabc")
