"""RC v5 regressions: Windows manifest.json sharing errors (WinError 5) must not drop lights or fail saves."""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import engine_routes
from app.engine import atomic_io
from app.engine.atomic_io import atomic_replace, read_json_retry
from app.engine.session import StackSession
from engine_helpers import justin_rig, write_calibration, write_lights
from test_stack_api import H, _who


def _client(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setattr(engine_routes, "RECALIBRATE_SYNC", True)
    monkeypatch.setattr(engine_routes, "ASYNC_INGEST", True)
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def test_atomic_replace_retries_transient_permission_errors(tmp_path, monkeypatch):
    src, dst = tmp_path / "a.tmp", tmp_path / "a.json"
    src.write_text("{}")
    dst.write_text("old")
    real = os.replace
    calls = {"n": 0}

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] <= 4:
            err = PermissionError(13, "Access is denied", str(b), 5)
            raise err
        return real(a, b)

    monkeypatch.setattr(atomic_io.os, "replace", flaky)
    atomic_replace(src, dst)
    assert dst.read_text() == "{}" and calls["n"] == 5


def test_read_json_retry_survives_transient_errors(tmp_path, monkeypatch):
    p = tmp_path / "manifest.json"
    p.write_text('{"a": 1}')
    real = Path.read_text
    calls = {"n": 0}

    def flaky(self, *a, **k):
        calls["n"] += 1
        if calls["n"] <= 3:
            raise PermissionError(13, "Access is denied", str(self), 5)
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", flaky)
    assert read_json_retry(p) == {"a": 1}


def test_manifest_reader_loop_during_ingest_recalibration_and_preview(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    manifest = engine_routes._open(sid).root / "manifest.json"
    stop = threading.Event()
    errors: list[str] = []
    reads = {"n": 0}

    def reader():
        while not stop.is_set():
            try:
                with open(manifest, "rb") as fh:  # hold it open like a Windows reader would
                    fh.read()
                r = client.get(f"/api/stacks/{sid}", headers=H("justin"))
                if r.status_code >= 500:
                    errors.append(f"GET {r.status_code}")
                reads["n"] += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(repr(exc))

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    # simulate Windows: the first replace of each manifest save fails while a reader holds it
    real = os.replace
    state = {"n": 0}

    def win_replace(a, b):
        if str(b).endswith("manifest.json"):
            state["n"] += 1
            if state["n"] % 2 == 1:
                raise PermissionError(13, "Access is denied", str(b), 5)
        return real(a, b)

    monkeypatch.setattr(atomic_io.os, "replace", win_replace)
    try:
        rig = justin_rig(vignetting=0.35)
        lights = write_lights(tmp_path / "l", rig, 3)
        for p in lights:
            with open(p, "rb") as fh:
                r = client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair"},
                                files={"file": (p.name, fh, "application/fits")}, headers=H("justin"))
            assert r.status_code in (200, 202), r.text
        engine_routes.wait_ingest()
        engine_routes.wait_integrations()
        cal = write_calibration(tmp_path / "c", rig, n=3)
        for kind, key in (("bias", "bias"), ("dark", "darks"), ("flat", "flats")):
            files = [("files", (p.name, p.read_bytes(), "application/fits")) for p in cal[key]]
            r = client.post(f"/api/stacks/{sid}/calibration", data={"kind": kind, "rig": "asiair"}, files=files,
                            headers=H("justin"))
            assert r.status_code == 200, r.text
        engine_routes.wait_recalibrations()
        engine_routes.wait_integrations()
        s = engine_routes._open(sid)
        subs = list(s.m["subs"].values())
        assert len([x for x in subs if x["status"] == "accepted"]) == 3, [(x["status"], x.get("reason")) for x in subs]
        assert not any(x.get("recalibrate_error") for x in subs)
        assert all(x.get("calibrated") == ["bias", "dark", "flat"] for x in subs), [x.get("calibrated") for x in subs]
    finally:
        stop.set()
        t.join(5)
    assert reads["n"] > 0
    assert errors == [], errors


def test_persistent_permission_error_keeps_raw_light_and_retries(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    root = engine_routes._open(sid).root
    rig = justin_rig()
    light = write_lights(tmp_path / "l", rig, 1)[0]
    real = atomic_io.atomic_replace
    block = {"on": True}

    def blocked(src, dst, **kw):
        if block["on"] and str(dst).endswith("manifest.json"):
            raise PermissionError(13, "Access is denied", str(dst), 5)
        return real(src, dst, **kw)

    monkeypatch.setattr(atomic_io, "atomic_replace", blocked)
    import app.engine.session as session_mod
    monkeypatch.setattr(session_mod, "atomic_replace", blocked)
    with open(light, "rb") as fh:
        r = client.post(f"/api/stacks/{sid}/subs", data={"rig": "asiair"},
                        files={"file": (light.name, fh, "application/fits")}, headers=H("justin"))
    assert r.status_code in (200, 202), r.text
    engine_routes.wait_ingest()
    time.sleep(0.5)
    incoming = list((root / "incoming").glob("*.fits")) if (root / "incoming").exists() else []
    failed = list((root / "failed").glob("*.fits")) if (root / "failed").exists() else []
    subs = engine_routes._open(sid).m["subs"].values()
    assert not any(x["status"] == "failed" for x in subs), [x.get("reason") for x in subs]
    assert incoming and not failed, (incoming, failed)
    block["on"] = False
    end = time.time() + 60
    while time.time() < end:
        subs = list(engine_routes._open(sid).m["subs"].values())
        if any(x["status"] == "accepted" for x in subs):
            break
        time.sleep(0.3)
    engine_routes.wait_ingest()
    subs = list(engine_routes._open(sid).m["subs"].values())
    assert [x["status"] for x in subs] == ["accepted"], [(x["status"], x.get("reason")) for x in subs]


def test_uvicorn_error_logs_land_in_host_log_once(tmp_path):
    from host.core.log import configure_host_log
    logs = tmp_path / "logs"
    configure_host_log(logs, [])
    configure_host_log(logs, [])
    try:
        raise RuntimeError("boom in request")
    except RuntimeError:
        logging.getLogger("uvicorn.error").exception("Exception in ASGI application")
    logging.getLogger("fastapi").error("fastapi problem")
    for h in logging.getLogger("uvicorn.error").handlers:
        h.flush()
    text = (logs / "host.log").read_text()
    assert text.count("Exception in ASGI application") == 1, text
    assert "RuntimeError: boom in request" in text
    assert text.count("fastapi problem") == 1
