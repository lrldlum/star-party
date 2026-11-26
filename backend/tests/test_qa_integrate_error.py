"""QA 5f0ef89 P2: a background integrate on an unreadable cache never persisted an error and was
re-queued on every GET /masters/members (146 failures in 44 s after chmod 000 on a cache .npy).

The worker must persist the error (and the current accepted-input sig), back off before releasing
the slot, and not re-queue until GET ?retry=true or that stack's accepted input actually changes.
"""
from __future__ import annotations

import time

from app import engine_routes
from app.engine import heavy
from app.engine.session import StackSession

from test_member_masters import H, _built, client, party  # noqa: F401
from test_master_npy_atomic import _group_npy


def test_failed_background_integrate_does_not_tight_loop(client, party, monkeypatch):
    _built(client, party, "amy")
    path = _group_npy(party)
    assert path.is_file()
    path.unlink()

    real_integrate = StackSession.integrate

    def boom(self, *a, **k):
        raise OSError("Permission denied: cache npy is not readable")

    monkeypatch.setattr(StackSession, "integrate", boom)
    if hasattr(engine_routes, "_INTEGRATE_FAIL_BACKOFF_S"):
        monkeypatch.setattr(engine_routes, "_INTEGRATE_FAIL_BACKOFF_S", 0.05)

    runs0 = heavy.stats["runs"]
    r = client.get(f"/api/stacks/{party}/masters/members", headers=H("amy"))
    assert r.status_code == 200, r.text
    engine_routes.wait_integrations(timeout=30)

    err = client.get(f"/api/stacks/{party}/masters/members", headers=H("amy"))
    assert err.status_code == 200, err.text
    group = err.json()["group"]
    assert "Permission denied" in (group.get("error") or ""), group
    assert group.get("has_master") is False

    t0 = time.monotonic()
    while time.monotonic() - t0 < 1.5:
        again = client.get(f"/api/stacks/{party}/masters/members", headers=H("amy"))
        assert again.status_code == 200, again.text
        g = again.json()["group"]
        assert "Permission denied" in (g.get("error") or ""), g
        time.sleep(0.15)
    engine_routes.wait_integrations(timeout=10)
    delta = heavy.stats["runs"] - runs0
    assert delta <= 3, f"background integrate tight-looped heavy.slot ({delta} runs)"

    r = client.get(f"/api/stacks/{party}/masters/members?retry=true", headers=H("amy"))
    assert r.status_code == 200, r.text
    engine_routes.wait_integrations(timeout=30)
    again = client.get(f"/api/stacks/{party}/masters/members", headers=H("amy"))
    assert "Permission denied" in (again.json()["group"].get("error") or "")

    monkeypatch.setattr(StackSession, "integrate", real_integrate)
    client.get(f"/api/stacks/{party}/masters/members?retry=true", headers=H("amy"))
    engine_routes.wait_integrations(timeout=30)
    ready = client.get(f"/api/stacks/{party}/masters/members", headers=H("amy"))
    assert ready.status_code == 200, ready.text
    assert ready.json()["group"].get("has_master") is True
    assert not ready.json()["group"].get("error")
    assert _group_npy(party).is_file()
