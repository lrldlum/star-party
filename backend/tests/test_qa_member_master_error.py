"""QA 42aad06 B1 (P1): a failed member-master build never reached state=error. build_member_master swallowed
OSError (e.g. Permission denied on a cache .npy), the worker treated it as success, and the next GET
re-queued the same stale member, tight-looping heavy.slot.

The build must raise, the worker must persist state=error with the message, and the member must not be
re-queued until GET ?retry=true or that member's input actually changes.
"""
from __future__ import annotations

import inspect
import time

from app import engine_routes
from app.engine import heavy
from app.engine.session import StackSession

from test_member_masters import H, _built, client, party  # noqa: F401


def _member_npy(sid: str, member: str, channel: str = "color"):
    return StackSession(engine_routes.stacks_root() / sid)._member_dir(member, channel) / "master_linear.npy"


def _row(client, sid, member="amy"):
    r = client.get(f"/api/stacks/{sid}/masters/members", headers=H("amy"))
    assert r.status_code == 200, r.text
    return next(m for m in r.json()["members"] if m["member"] == member)


def test_failed_member_master_reaches_error_and_does_not_tight_loop(client, party, monkeypatch):
    _built(client, party, "amy")
    path = _member_npy(party, "amy")
    assert path.is_file()
    path.unlink()

    real_frames = StackSession._frames

    def boom(self, ids):
        if any(fr.function == "build_member_master" for fr in inspect.stack()):
            if any((self.m["subs"].get(i) or {}).get("member") == "amy" for i in ids):
                raise OSError("Permission denied: cache npy is not readable")
        return real_frames(self, ids)

    monkeypatch.setattr(StackSession, "_frames", boom)
    if hasattr(engine_routes, "_MEMBER_FAIL_BACKOFF_S"):
        monkeypatch.setattr(engine_routes, "_MEMBER_FAIL_BACKOFF_S", 0.05)

    runs0 = heavy.stats["runs"]
    first = _row(client, party)
    assert first["state"] in ("queued", "running", "error")
    engine_routes.wait_member_masters(timeout=30)
    err = _row(client, party)
    assert err["state"] == "error", err
    assert "Permission denied" in (err.get("error") or ""), err

    # Polling GET must not re-queue the same failed build (the 42aad06 tight loop).
    t0 = time.monotonic()
    while time.monotonic() - t0 < 1.5:
        again = _row(client, party)
        assert again["state"] == "error", again
        assert "Permission denied" in (again.get("error") or "")
        time.sleep(0.15)
    engine_routes.wait_member_masters(timeout=10)
    delta = heavy.stats["runs"] - runs0
    assert delta <= 3, f"member master tight-looped heavy.slot ({delta} runs)"

    # ?retry=true re-queues; with the same failing input it lands in error again.
    r = client.get(f"/api/stacks/{party}/masters/members?retry=true", headers=H("amy"))
    assert r.status_code == 200, r.text
    retried = next(m for m in r.json()["members"] if m["member"] == "amy")
    assert retried["state"] in ("queued", "running", "error"), retried
    engine_routes.wait_member_masters(timeout=30)
    again = _row(client, party)
    assert again["state"] == "error" and "Permission denied" in (again.get("error") or "")

    monkeypatch.setattr(StackSession, "_frames", real_frames)
    client.get(f"/api/stacks/{party}/masters/members?retry=true", headers=H("amy"))
    engine_routes.wait_member_masters(timeout=30)
    ready = _row(client, party)
    assert ready["state"] == "ready" and ready.get("error") is None, ready
    assert _member_npy(party, "amy").is_file()
