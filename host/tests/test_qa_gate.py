"""QA gate findings on host-app-alpha 58b0953. Each test fails before its fix."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform

ROOT = Path(__file__).resolve().parents[2]
PORT = 32111


def _host(tmp_path, monkeypatch, stubs=True):
    monkeypatch.setenv("STARPARTY_PUBLIC_PER_TOKEN", "2")
    monkeypatch.setenv("STARPARTY_PUBLIC_GLOBAL", "50")
    cfg = default_config()
    cfg["port"] = PORT
    cfg["disk_cap_gb"] = 0
    cfg["min_free_gb"] = 0
    save_config(tmp_path / "config.json", cfg)
    secrets = load_or_create_secrets(tmp_path / "secrets.json")
    state = build_state(
        root=tmp_path, config=cfg, secrets_data=secrets, port=PORT, platform=FakePlatform(), stubs=stubs,
    )
    client = TestClient(create_app(state, mount_backend=False), base_url=f"http://127.0.0.1:{PORT}")
    client.host_key = secrets["host_key"]
    client.host_state = state
    return client


def test_oversize_multipart_is_refused_before_the_body_is_spooled(tmp_path, monkeypatch):
    monkeypatch.setenv("HOST_MODE", "1")
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setenv("STACK_BACKEND", "cpu")
    from host.core.disk import DiskMonitor, install_monitor
    from host.core.stubs import StubAsiairSource
    install_monitor(DiskMonitor(
        tmp_path,
        lambda: {"disk_cap_gb": 0, "min_free_gb": 0, "limits": {"max_upload_mb": 1}},
        lambda _path: 10 ** 15,
        StubAsiairSource(),
    ))
    from starlette import formparsers
    from app import engine_routes
    written = {"n": 0}
    real = formparsers.SpooledTemporaryFile

    class Tracking(real):
        def write(self, data):
            written["n"] += len(data)
            return super().write(data)

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", Tracking)
    app = FastAPI()
    app.include_router(engine_routes.router)
    try:
        from host.core.upload_guard import install_upload_guard
        install_upload_guard(app)
    except ImportError:
        pass
    app.dependency_overrides[engine_routes.current_member] = lambda: {"id": "1", "name": "Host"}
    client = TestClient(app)
    body = b"x" * (6 * 1024 * 1024)
    response = client.post(
        "/api/stacks/abc123abc123/subs",
        files={"file": ("big.fits", body, "application/octet-stream")},
    )
    assert response.status_code == 413
    assert written["n"] <= 1024 * 1024, f"spooled {written['n']} bytes before refusing"


def test_chunked_upload_stops_when_the_cap_is_passed():
    import asyncio
    try:
        from host.core.upload_guard import UploadCap
    except ImportError:
        pytest.fail("upload guard is missing; the body is not capped before the app reads it")

    seen = {"n": 0, "called": False}

    async def inner(scope, receive, send):
        seen["called"] = True
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                break
            seen["n"] += len(message.get("body") or b"")
            if not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def scenario():
        chunks = [b"a" * (700 * 1024), b"b" * (700 * 1024)]
        index = {"i": 0}

        async def receive():
            i = index["i"]
            index["i"] += 1
            if i >= len(chunks):
                return {"type": "http.request", "body": b"", "more_body": False}
            return {"type": "http.request", "body": chunks[i], "more_body": True}

        sent = []

        async def send(message):
            sent.append(message)

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/stacks/abc123abc123/subs",
            "headers": [],
            "query_string": b"",
        }
        guard = UploadCap(inner, cap_bytes=1024 * 1024, max_upload_mb=1)
        await guard(scope, receive, send)
        return sent

    monkeypatch_cap = os.environ.get("HOST_MODE")
    os.environ["HOST_MODE"] = "1"
    try:
        sent = asyncio.run(scenario())
    finally:
        if monkeypatch_cap is None:
            os.environ.pop("HOST_MODE", None)
        else:
            os.environ["HOST_MODE"] = monkeypatch_cap
    assert sent and sent[0]["status"] == 413
    assert seen["called"] is False
    assert seen["n"] == 0


def test_config_reload_on_disk_recheck_without_opening_status(tmp_path):
    cfg = default_config()
    cfg["port"] = PORT
    cfg["disk_cap_gb"] = 0
    cfg["min_free_gb"] = 0
    save_config(tmp_path / "config.json", cfg)
    secrets = load_or_create_secrets(tmp_path / "secrets.json")
    state = build_state(
        root=tmp_path, config=cfg, secrets_data=secrets, port=PORT, platform=FakePlatform(), stubs=True,
    )
    assert state.disk.recheck()["full"] is False
    changed = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    changed["min_free_gb"] = 100000
    save_config(tmp_path / "config.json", changed)
    stamped = (tmp_path / "config.json").stat().st_mtime + 5
    os.utime(tmp_path / "config.json", (stamped, stamped))
    assert state.disk.recheck()["full"] is True


def test_cf_connecting_ip_is_ignored_on_the_main_port(tmp_path, monkeypatch):
    client = _host(tmp_path, monkeypatch)
    codes = [
        client.get("/host/api/health", headers={"Cf-Connecting-Ip": f"203.0.113.{n}"}).status_code
        for n in (1, 2, 3)
    ]
    assert codes == [200, 200, 429]


def test_cf_connecting_ip_is_trusted_only_on_the_tunnel_port(tmp_path, monkeypatch):
    client = _host(tmp_path, monkeypatch, stubs=False)
    origin = client.host_state.network.origin_port
    assert client.host_state.tunnel_origin_port == origin
    assert origin not in {PORT, 8741}
    tunnel = TestClient(client.app, base_url=f"http://127.0.0.1:{origin}")

    def hit(ip):
        return tunnel.get("/health", headers={"Cf-Connecting-Ip": ip}).status_code

    assert hit("8.8.8.8") == 200
    assert hit("8.8.8.8") == 200
    assert hit("8.8.8.8") == 429
    assert hit("1.1.1.1") == 200


def test_unknown_bearer_shares_the_client_bucket(tmp_path, monkeypatch):
    client = _host(tmp_path, monkeypatch)
    codes = [
        client.get("/host/api/health", headers={"Authorization": f"Bearer not-a-real-token-{n}"}).status_code
        for n in range(3)
    ]
    assert codes == [200, 200, 429]


def test_stream_put_over_eight_mib_does_not_land_on_disk(tmp_path, monkeypatch):
    monkeypatch.setenv("HOST_MODE", "1")
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setenv("STACK_BACKEND", "cpu")
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-not-the-default")
    from app.engine.session import StackSession
    from app import engine_routes
    root = tmp_path / "stacks" / "abc123abc123"
    StackSession.create(root, name="party", session_id="abc123abc123")
    StackSession(root).join("1", "Host", host=True)
    app = FastAPI()
    app.include_router(engine_routes.router)
    try:
        from host.core.upload_guard import install_upload_guard
        install_upload_guard(app)
    except ImportError:
        pass
    app.dependency_overrides[engine_routes.current_member] = lambda: {"id": "1", "name": "Host"}
    client = TestClient(app)
    started = client.post("/api/stacks/abc123abc123/subs/stream", json={
        "upload_id": "ab" * 32, "filename": "light.fits", "size": 20 * 1024 * 1024,
    })
    assert started.status_code == 200, started.text
    token = started.json()["token"]
    chunk = b"SIMPLE  =" + b"\0" * (9 * 1024 * 1024 - 8)
    response = client.put(
        f"/api/stacks/abc123abc123/subs/stream/{token}",
        content=chunk,
        headers={"Upload-Offset": "0"},
    )
    data = root / "incoming" / f"stream-{token}.stream"
    assert response.status_code == 413
    assert data.stat().st_size == 0


def test_party_end_rejects_a_cross_port_form(tmp_path, monkeypatch):
    client = _host(tmp_path, monkeypatch)
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    assert client.put("/host/api/party", json={"name": "Friday"}).status_code == 200
    forged = client.post(
        "/host/api/party/end",
        content=b"ended=1",
        headers={
            "content-type": "text/plain",
            "origin": "http://127.0.0.1:59999",
        },
    )
    assert forged.status_code in {403, 415}
    assert client.get("/host/api/party").json()["party"]["status"] == "open"


def test_login_page_and_session_refuse_the_tunnel(tmp_path, monkeypatch):
    client = _host(tmp_path, monkeypatch)
    page = client.get("/host/", headers={"Cf-Connecting-Ip": "203.0.113.8"})
    assert page.status_code == 403
    signed = client.post(
        "/host/api/session",
        json={"key": client.host_key},
        headers={"Cf-Connecting-Ip": "203.0.113.8"},
    )
    assert signed.status_code == 403
    assert "sp_host" not in signed.headers.get("set-cookie", "")


def test_ci_installs_browser_and_smb_deps_and_matches_pytest():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    host_reqs = (ROOT / "host" / "requirements-host.txt").read_text(encoding="utf-8")
    assert "impacket==0.12.0" in host_reqs
    assert "impacket" in workflow
    assert "playwright" in workflow
    assert "python -m playwright install --with-deps chromium" in workflow
    web = (ROOT / "host" / "web" / "requirements-web.txt").read_text(encoding="utf-8")
    assert "pytest==8.3.4" not in web
    assert "pytest==9.2.0" in web


def test_copy_wording_units_and_ipv6_address():
    copying = (ROOT / "host" / "asiair" / "copying.py").read_text(encoding="utf-8")
    assert "on this computer" in copying
    assert "on the phone" not in copying
    script = r"""
import { formatBytes, isManualAddress } from "./host/web/static/js/format.js";
const size = formatBytes(52188480);
if (size !== "49.8 MiB") throw new Error("size " + size);
if (!isManualAddress("[fe80::1]")) throw new Error("ipv6");
if (isManualAddress("10.0.0.1/share")) throw new Error("path");
if (!isManualAddress("10.0.0.1")) throw new Error("v4");
"""
    import subprocess
    import sys
    ran = subprocess.run(
        [sys.executable, "-c", "import shutil,sys; sys.exit(0 if shutil.which('node') else 1)"],
    )
    assert ran.returncode == 0
    node = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert node.returncode == 0, node.stderr
