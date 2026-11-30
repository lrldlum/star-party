"""Async ingest: the upload answers 202 once the bytes are stored; lights are processed in the background,
exactly once per content (retries and parallel duplicates fold into one sub), and survive a restart."""

from __future__ import annotations

import json
import shutil
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import engine_routes
from engine_helpers import justin_rig, write_lights
from test_stack_api import H, _who


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setattr(engine_routes, "ASYNC_INGEST", True)
    monkeypatch.setattr(engine_routes, "BACKGROUND_INTEGRATE", True)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def _post(client, sid, p, user="justin", upload_id=None):
    with open(p, "rb") as fh:
        data = {"rig": "asiair", **({"upload_id": upload_id} if upload_id else {})}
        return client.post(f"/api/stacks/{sid}/subs", data=data, files={"file": (p.name, fh, "application/fits")}, headers=H(user))


def test_a_short_body_with_a_longer_content_length_is_400(client):
    """The answer is 400 from this app, not whatever the HTTP stack felt like doing."""
    import asyncio

    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    started = client.post(
        f"/api/stacks/{sid}/subs/stream",
        json={"upload_id": "short", "filename": "a.fits", "size": 80, "rig": "asiair"},
        headers=H("justin"),
    )
    assert started.status_code == 200, started.text
    token = started.json()["token"]
    seen: dict = {}

    async def receive():
        return {"type": "http.request", "body": b"abcd", "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            seen["status"] = message["status"]
        elif message["type"] == "http.response.body":
            seen["body"] = message.get("body", b"")

    path = f"/api/stacks/{sid}/subs/stream/{token}"
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "PUT",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [
            (b"content-length", b"80"),
            (b"upload-offset", b"0"),
            (b"x-test-user", b"justin"),
        ],
        "client": ("127.0.0.1", 1234),
        "server": ("test", 80),
    }
    asyncio.run(client.app(scope, receive, send))
    assert seen.get("status") == 400
    assert b"Content-Length" in seen.get("body", b"")


def test_upload_answers_202_then_stacks_in_background(client, tmp_path):
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    lights = write_lights(tmp_path / "a", justin_rig(), 2)
    gate = threading.Event()
    real = engine_routes._ingest_one
    engine_routes._ingest_one = lambda *a, **k: (gate.wait(10), real(*a, **k))[1]
    try:
        r = _post(client, sid, lights[0], upload_id="item-1")
        assert r.status_code == 202
        body = r.json()
        assert body["sub"]["status"] == "processing" and body["processing"] is True
        assert body["sub"]["upload_id"] == "item-1"
        assert engine_routes.processing_count(sid) == 1
        assert (engine_routes.stacks_root() / sid / "incoming" / f"{body['sub']['sha256']}.json").exists()
    finally:
        gate.set()
        engine_routes._ingest_one = real
    _post(client, sid, lights[1])
    engine_routes.wait_ingest()
    engine_routes.wait_integrations()
    s = engine_routes._open(sid)
    assert [x["status"] for x in s.m["subs"].values()] == ["accepted", "accepted"]
    assert engine_routes.processing_count(sid) == 0
    assert not list((s.root / "incoming").glob("*"))
    assert (s.root / "outputs" / "preview.png").exists()


def test_retry_and_parallel_duplicates_count_once(client, tmp_path):
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    light = write_lights(tmp_path / "d", justin_rig(), 1)[0]
    gate = threading.Event()
    real = engine_routes._ingest_one
    engine_routes._ingest_one = lambda *a, **k: (gate.wait(10), real(*a, **k))[1]
    try:
        first = _post(client, sid, light, upload_id="item-1").json()
        # The phone timed out and re-sent while the first copy is still processing: same pending record.
        again = _post(client, sid, light, upload_id="item-1")
        assert again.status_code == 202 and again.json()["sub"]["duplicate"] is True
        assert again.json()["sub"]["id"] == first["sub"]["id"]
        # Several at once.
        out = []
        ts = [threading.Thread(target=lambda: out.append(_post(client, sid, light).status_code)) for _ in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert out == [202] * 4
    finally:
        gate.set()
        engine_routes._ingest_one = real
    engine_routes.wait_ingest()
    late = _post(client, sid, light)  # after it was stacked: 200 with the stored record
    assert late.status_code == 200 and late.json()["sub"]["duplicate"] is True
    s = engine_routes._open(sid)
    assert len(s.m["subs"]) == 1


def test_stored_lights_resume_after_restart(client, tmp_path):
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    light = write_lights(tmp_path / "r", justin_rig(), 1)[0]
    # Simulate a crash between storing and processing: put the file + sidecar in place by hand.
    import hashlib
    digest = hashlib.sha256(light.read_bytes()).hexdigest()
    inc = engine_routes._incoming(sid)
    shutil.copy(light, inc / f"{digest}.fits")
    (inc / f"{digest}.json").write_text(json.dumps({"id": "p" + digest[:11], "status": "processing", "sha256": digest,
                                                     "member": "justin", "filename": light.name, "rig": "asiair",
                                                     "rig_id": None, "who": {"id": "justin", "name": "Justin"}}))
    (inc / "junk.part").write_bytes(b"x")
    assert engine_routes.resume_incoming() == 1
    engine_routes.wait_ingest()
    s = engine_routes._open(sid)
    assert [x["status"] for x in s.m["subs"].values()] == ["accepted"]
    assert not list(inc.glob("*"))


def test_left_member_gets_409_before_anything_is_stored(client, tmp_path):
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    client.post(f"/api/stacks/{sid}/join", json={}, headers=H("amy"))
    client.post(f"/api/stacks/{sid}/leave", json={}, headers=H("amy"))
    r = _post(client, sid, write_lights(tmp_path / "l", justin_rig(), 1)[0], user="amy")
    assert r.status_code == 409
    assert not list((engine_routes.stacks_root() / sid / "incoming").glob("*")) if (engine_routes.stacks_root() / sid / "incoming").exists() else True


def test_truncated_fits_is_refused_with_the_real_reason(client, tmp_path):
    """A partial copy (phone cut off mid-file) must not be parsed or stacked: 422 naming truncation, nothing kept."""
    from app.engine.fitsio import truncation_problem

    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    whole = write_lights(tmp_path / "t", justin_rig(), 1)[0]
    raw = whole.read_bytes()
    assert truncation_problem(raw[:2880 * 36], len(raw)) is None
    short = tmp_path / "Light_short.fit"
    short.write_bytes(raw[: len(raw) // 3])
    r = _post(client, sid, short)
    assert r.status_code == 422
    assert "truncated" in r.json()["detail"] and "Light_short.fit" in r.json()["detail"]
    s = engine_routes._open(sid)
    assert not s.m["subs"] and not list((s.root / "incoming").glob("*"))
    # calibration frames too
    r = client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair", "frame_type": "dark"},
                    files={"file": ("Dark_short.fit", raw[: len(raw) // 2], "application/fits")}, headers=H("justin"))
    assert r.status_code == 422 and "truncated" in r.json()["detail"]
    # the whole file still goes in
    assert _post(client, sid, whole).status_code == 202
    engine_routes.wait_ingest()


def test_upload_202_does_not_wait_for_the_stack_lock(client, tmp_path):
    """A light arriving while masters are rebuilt (stack lock held for minutes) still gets its 202 right away."""
    import time

    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    light = write_lights(tmp_path / "l", justin_rig(), 1)[0]
    with engine_routes._lock(sid):  # e.g. a calibration rebuild in progress
        t0 = time.monotonic()
        r = _post(client, sid, light)
        assert r.status_code == 202 and time.monotonic() - t0 < 5
        assert _post(client, sid, light).json()["sub"]["duplicate"] is True  # retry folds into the pending one
    engine_routes.wait_ingest()
    engine_routes.wait_integrations()
    s = engine_routes._open(sid)
    assert [x["status"] for x in s.m["subs"].values()] == ["accepted"]


def test_live_preview_is_pushed_as_soon_as_it_is_written(client, tmp_path, monkeypatch):
    """The party room hears about each new preview right away (websocket), before the full-res outputs."""
    from app import party_hub
    sent = []
    monkeypatch.setattr(party_hub.hub, "publish", lambda pid, payload: sent.append(payload))
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    s = engine_routes._open(sid)
    with s._locked():
        s.m["party_id"] = 99
    order = []
    real_fits = engine_routes.StackSession._write_outputs
    def spy(self, image):
        order.append("outputs_start")
        r = real_fits(self, image)
        order.append("outputs_end")
        return r
    monkeypatch.setattr(engine_routes.StackSession, "_write_outputs", spy)
    real_push = engine_routes._push_preview
    monkeypatch.setattr(engine_routes, "_push_preview", lambda s: (order.append("push"), real_push(s)))
    for p in write_lights(tmp_path / "w", justin_rig(), 2):
        _post(client, sid, p)
    engine_routes.wait_ingest()
    engine_routes.wait_integrations()
    previews = [x for x in sent if x.get("type") == "stack" and x.get("preview")]
    assert len(previews) >= 2 and previews[-1]["version"] == engine_routes._open(sid).m["version"]
    assert order.index("push") < order.index("outputs_end")  # pushed before the full-resolution files


def test_streamed_upload_appends_pieces_then_ingests_once(client, tmp_path):
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    light = write_lights(tmp_path / "s", justin_rig(), 1)[0]
    data = light.read_bytes()
    start = {"upload_id": "item-s1", "filename": light.name, "size": len(data), "rig": "asiair"}
    r = client.post(f"/api/stacks/{sid}/subs/stream", json=start, headers=H("justin"))
    assert r.status_code == 200 and r.json()["offset"] == 0
    tok = r.json()["token"]
    half = len(data) // 2
    url = f"/api/stacks/{sid}/subs/stream/{tok}"
    assert client.put(url, content=data[:half], headers={**H("justin"), "Upload-Offset": "0"}).json()["offset"] == half
    # complete too early: refused with the real reason
    early = client.post(url + "/complete", headers=H("justin"))
    assert early.status_code == 409 and "send the rest" in early.json()["detail"]
    # a resumed start reports what the server has; a wrong offset is refused with it
    assert client.post(f"/api/stacks/{sid}/subs/stream", json=start, headers=H("justin")).json()["offset"] == half
    bad = client.put(url, content=data[half:], headers={**H("justin"), "Upload-Offset": "0"})
    assert bad.status_code == 409 and bad.json()["offset"] == half
    assert client.put(url, content=data[half:], headers={**H("justin"), "Upload-Offset": str(half)}).json()["offset"] == len(data)
    # another member cannot touch it
    assert client.put(url, content=b"x", headers={**H("guest"), "Upload-Offset": str(len(data))}).status_code in (403, 404)
    done = client.post(url + "/complete", headers=H("justin"))
    assert done.status_code == 202 and done.json()["sub"]["upload_id"] == "item-s1"
    engine_routes.wait_ingest()
    engine_routes.wait_integrations()
    s = engine_routes._open(sid)
    assert [x["status"] for x in s.m["subs"].values()] == ["accepted"]
    assert not list((s.root / "incoming").glob("stream-*"))
