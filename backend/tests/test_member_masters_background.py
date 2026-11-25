"""QA 9b3ee71 F-2 (P1): GET /masters/members built every member master inside the request, under the stack lock and
outside heavy.slot (100 s and +2.6 GB for 6 lights; every new light invalidated every member). Now the GET returns
status only (queued / running / ready), never blocks on the stack lock, the build runs in one background heavy.slot
worker per stack, repeat GETs and new lights coalesce, and a light only invalidates its own member's master."""
from __future__ import annotations

import threading
import time

from app import engine_routes
from app.engine import heavy
from app.engine.session import StackSession

from engine_helpers import friend_rig, write_lights
from test_member_masters import H, _built, _up, client, party  # noqa: F401  (fixtures)


def _get(c, sid):
    t0 = time.monotonic()
    r = c.get(f"/api/stacks/{sid}/masters/members", headers=H("amy"))
    assert r.status_code == 200, r.text
    return r.json(), time.monotonic() - t0


def test_get_returns_fast_while_a_rebuild_is_pending_and_never_waits_for_the_stack_lock(client, party, monkeypatch):
    release, started, calls = threading.Event(), threading.Event(), []
    real = StackSession.build_member_master
    in_slot = []

    def slow(self, mid):
        calls.append(mid)
        in_slot.append(heavy._slot.locked())
        started.set()
        release.wait(30)
        return real(self, mid)

    monkeypatch.setattr(StackSession, "build_member_master", slow)
    held = threading.Event()
    done = threading.Event()

    def hold_stack_lock():  # an integrate/recalibrate job holding the stack lock for a long time
        with engine_routes._lock(party):
            held.set()
            done.wait(30)

    threading.Thread(target=hold_stack_lock, daemon=True).start()
    held.wait(5)
    try:
        b, dt = _get(client, party)
        assert dt < 2.0, dt
        assert started.wait(10)
        b, dt = _get(client, party)  # while the first member is being built
        assert dt < 2.0, dt
        states = {m["member"]: m["state"] for m in b["members"]}
        assert set(states.values()) <= {"queued", "running"} and "running" in states.values(), states
        for _ in range(5):  # repeat opens of the screen queue nothing twice
            _get(client, party)
        jobs = engine_routes.member_master_states(party)
        assert len(jobs["pending"]) == len(set(jobs["pending"])) <= 1 and jobs["running"] in ("justin", "amy")
    finally:
        release.set()
        done.set()
    engine_routes.wait_member_masters()
    assert sorted(calls) == ["amy", "justin"], calls  # one build per member, no duplicates
    assert all(in_slot), "member masters must be built inside heavy.slot"
    b, _ = _get(client, party)
    assert {m["state"] for m in b["members"]} == {"ready"}
    assert all(c["has_master"] and c["state"] == "ready" for m in b["members"] for c in m["channels"].values())


def test_a_new_light_only_invalidates_its_own_members_master(client, party, tmp_path, monkeypatch):
    _built(client, party, "amy")
    _up(client, party, "amy", write_lights(tmp_path / "a3", friend_rig(), 1, start=7)[0])
    engine_routes.wait_integrations()
    s = StackSession(engine_routes.stacks_root() / party)
    assert s.stale_member_masters() == ["amy"]
    calls = []
    real = StackSession.build_member_master
    monkeypatch.setattr(StackSession, "build_member_master", lambda self, mid: (calls.append(mid), real(self, mid))[1])
    b = _built(client, party, "amy").json()
    assert calls == ["amy"]
    rows = {m["member"]: m for m in b["members"]}
    assert rows["amy"]["channels"]["color"]["subs"] == 3 and rows["amy"]["state"] == "ready"
