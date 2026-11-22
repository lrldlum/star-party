"""Lights first: a light lands in the Live view within seconds even while a master rebuild (or any background
stack work) holds the stack lock; the background work gives way at its next chunk and finishes afterwards."""

from __future__ import annotations

import threading
import time

import numpy as np
import pytest

from app import engine_routes
from app.engine import preempt
from app.engine.integrate import IntegrationParams, integrate
from engine_helpers import justin_rig, write_lights
from test_ingest_async import _post, client  # noqa: F401  (fixture)


def test_integrate_stops_between_chunks_when_a_light_waits():
    frames = [np.random.default_rng(i).normal(size=(64, 64, 3)).astype(np.float32) for i in range(4)]
    params = IntegrationParams(chunk_mb=0)  # one chunk per 8 rows
    calls = []

    def should_yield():
        calls.append(1)
        return len(calls) > 2
    with preempt.preemptible(should_yield), pytest.raises(preempt.Preempted):
        integrate(frames, [1, 1, 1, 1], params)
    assert len(calls) == 3
    assert integrate(frames, [1, 1, 1, 1], params).image.shape == (64, 64, 3)  # no hook outside background work


def test_light_lands_while_a_master_rebuild_holds_the_stack_lock(client, tmp_path, monkeypatch):  # noqa: F811
    sid = client.post("/api/stacks", json={}, headers=_hdr()).json()["id"]
    lights = write_lights(tmp_path / "a", justin_rig(), 2)
    assert _post(client, sid, lights[0]).status_code == 202
    engine_routes.wait_ingest()
    engine_routes.wait_integrations()
    v0 = engine_routes._open(sid).m["version"]

    rebuilding, finished, gave_way = threading.Event(), threading.Event(), []

    def slow_rebuild(stack_id, member_id, rig):  # stands in for a 2-minute 15-frame master build
        rebuilding.set()
        end = time.time() + 30
        while time.time() < end:
            try:
                preempt.check()
            except preempt.Preempted:
                gave_way.append(time.time())
                raise
            time.sleep(0.05)
        finished.set()
        return {}
    monkeypatch.setattr(engine_routes, "_rebuild_calibration", lambda *a: (slow_rebuild(*a) if not gave_way else finished.set()) or {})
    monkeypatch.setattr(engine_routes, "_schedule_recalibrate", lambda *a: None)
    key = (sid, "1", "asiair")
    with engine_routes._cal_pending_lock:
        engine_routes._cal_pending[key] = threading.Timer(999, lambda: None)
    t = threading.Thread(target=engine_routes._fire_calibration, args=(key,), daemon=True)
    t.start()
    assert rebuilding.wait(5)
    t0 = time.time()
    assert _post(client, sid, lights[1]).status_code == 202
    engine_routes.wait_ingest()
    landed = time.time() - t0
    s = engine_routes._open(sid)
    assert s.m["version"] > v0 and s.m["live_preview"]["subs"] == 2  # Live view has both lights
    assert landed < 15, f"light waited {landed:.1f}s behind the rebuild"
    assert gave_way, "the rebuild did not give way"
    t.join(10)
    assert finished.is_set()  # the rebuild still ran, after the light
    engine_routes.wait_integrations()


def _hdr():
    from test_stack_api import H
    return H("justin")
