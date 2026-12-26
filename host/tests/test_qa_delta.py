"""QA delta on 06de5dd: NEW-16, NEW-6, NEW-18, NEW-19.

Each test fails on host-core-3 86ff602 and passes after the fix.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import time

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform

PORT = 32111
CHUNK = 64 * 1024

ROUTES = [
    ("POST", "/api/stacks/abc123abc123/subs"),
    ("PUT", "/api/stacks/abc123abc123/subs/stream/tok"),
    ("POST", "/api/stacks/abc123abc123/calibration"),
    ("POST", "/api/me/rigs/1/photo"),
    ("PUT", "/api/uploads/1"),
    ("POST", "/api/uploads/file"),
    ("POST", "/api/stacks/abc123abc123/quick_preview"),
]


def _scope(method: str, path: str, token: str | None) -> dict:
    headers = []
    if token is not None:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    return {
        "type": "http",
        "method": method,
        "path": path,
        "headers": headers,
        "query_string": b"",
    }


def test_missing_or_unknown_token_is_rejected_before_the_body_is_read():
    """NEW-16: auth runs before any receive(), for every upload route."""
    from host.core.upload_guard import UploadCap

    async def scenario(method, path, token):
        read = {"n": 0}

        async def inner(scope, receive, send):
            read["called"] = True
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        async def receive():
            read["n"] += 1
            return {"type": "http.request", "body": b"x" * 1024, "more_body": False}

        sent = []

        async def send(message):
            sent.append(message)

        kwargs = {"cap_bytes": 1024 * 1024, "max_upload_mb": 1}
        if "authorize" in inspect.signature(UploadCap).parameters:
            kwargs["authorize"] = lambda presented: presented == "good"
        guard = UploadCap(inner, **kwargs)
        await guard(_scope(method, path, token), receive, send)
        return sent, read["n"]

    async def all_routes():
        outcomes = []
        for method, path in ROUTES:
            for token in (None, "not-a-real-token"):
                sent, reads = await scenario(method, path, token)
                outcomes.append((method, path, token, sent[0]["status"] if sent else None, reads))
        return outcomes

    os.environ["HOST_MODE"] = "1"
    try:
        outcomes = asyncio.run(all_routes())
    finally:
        os.environ.pop("HOST_MODE", None)
    for method, path, token, status, reads in outcomes:
        assert status == 401, (method, path, token, status, reads)
        assert reads == 0, (method, path, token, reads)


def test_allowed_body_is_replayed_in_small_chunks_not_buffered():
    """NEW-16: an allowed body is not held in one buffer. Peak chunk is 64 KiB."""
    from host.core.upload_guard import UploadCap

    payload = b"x" * (2 * 1024 * 1024)

    async def inner(scope, receive, send):
        while True:
            message = await receive()
            if message.get("type") != "http.request":
                break
            sizes.append(len(message.get("body") or b""))
            if not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    sizes: list[int] = []

    async def scenario():
        handed = {"n": 0}

        async def receive():
            if handed["n"]:
                return {"type": "http.request", "body": b"", "more_body": False}
            handed["n"] = 1
            return {"type": "http.request", "body": payload, "more_body": False}

        sent = []

        async def send(message):
            sent.append(message)

        kwargs = {"cap_bytes": 4 * 1024 * 1024, "max_upload_mb": 4}
        if "authorize" in inspect.signature(UploadCap).parameters:
            kwargs["authorize"] = lambda presented: presented == "good"
        guard = UploadCap(inner, **kwargs)
        await guard(_scope("POST", "/api/stacks/abc123abc123/subs", "good"), receive, send)
        return sent

    os.environ["HOST_MODE"] = "1"
    try:
        sent = asyncio.run(scenario())
    finally:
        os.environ.pop("HOST_MODE", None)
    assert sent and sent[0]["status"] == 200
    assert sizes and max(sizes) <= CHUNK, sizes
    assert sum(sizes) == len(payload)
    from host.core import upload_guard
    assert upload_guard.peak_buffered <= CHUNK
    assert upload_guard.bytes_written == len(payload)


def test_diag_events_rejects_a_lying_content_length():
    """POST /api/diag/events used to answer 200 or 422 when Content-Length was a lie."""
    from host.core.upload_guard import UploadCap

    called = {"yes": False}

    async def inner(scope, receive, send):
        called["yes"] = True
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    scope = _scope("POST", "/api/diag/events", None)
    scope["headers"].append((b"content-length", b"80"))

    async def receive():
        return {"type": "http.request", "body": b"abcd", "more_body": False}

    sent = []

    async def send(message):
        sent.append(message)

    guard = UploadCap(inner, authorize=lambda _token: True)

    async def run():
        await guard(scope, receive, send)

    asyncio.run(run())
    assert sent and sent[0]["status"] == 400
    assert called["yes"] is False
    assert b"Content-Length" in sent[1]["body"]


def test_diag_events_stops_at_its_own_cap_without_buffering_the_rest():
    """NEW-16: /api/diag/events (no auth) never takes the whole body into RAM."""
    from host.core.upload_guard import UploadCap

    async def inner(scope, receive, send):
        called["yes"] = True
        total = 0
        while True:
            message = await receive()
            if message.get("type") != "http.request":
                break
            piece = message.get("body") or b""
            total += len(piece)
            peak["n"] = max(peak["n"], len(piece))
            if not message.get("more_body"):
                break
        held["n"] = total
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    called = {"yes": False}
    peak = {"n": 0}
    held = {"n": 0}

    async def scenario():
        remaining = {"n": 1024 * 1024}

        async def receive():
            if remaining["n"] <= 0:
                return {"type": "http.request", "body": b"", "more_body": False}
            piece = b"y" * min(64 * 1024, remaining["n"])
            remaining["n"] -= len(piece)
            return {"type": "http.request", "body": piece, "more_body": remaining["n"] > 0}

        sent = []

        async def send(message):
            sent.append(message)

        kwargs = {}
        if "authorize" in inspect.signature(UploadCap).parameters:
            kwargs["authorize"] = lambda presented: False
        guard = UploadCap(inner, **kwargs)
        await guard(_scope("POST", "/api/diag/events", None), receive, send)
        return sent

    os.environ["HOST_MODE"] = "1"
    try:
        sent = asyncio.run(scenario())
    finally:
        os.environ.pop("HOST_MODE", None)
    assert sent and sent[0]["status"] == 413
    assert called["yes"] is False
    assert peak["n"] <= CHUNK
    assert held["n"] <= 256 * 1024 + 1


def _host(tmp_path, monkeypatch, stubs=True):
    monkeypatch.setenv("HOST_MODE", "1")
    monkeypatch.setenv("STARPARTY_PUBLIC_PER_TOKEN", "2")
    monkeypatch.setenv("STARPARTY_PUBLIC_GLOBAL", "50")
    monkeypatch.setenv("STARPARTY_REDEEM_PER_TOKEN", "10")
    monkeypatch.setenv("STARPARTY_REDEEM_GLOBAL", "100")
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-not-the-default")
    data = tmp_path / "data"
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str((data / "db" / "host.sqlite").resolve()))
    monkeypatch.setenv("DATA_DIR", str(data.resolve()))
    monkeypatch.setenv("STACKS_DIR", str((data / "stacks").resolve()))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("STACK_BACKEND", "cpu")
    from app.config import get_settings
    get_settings.cache_clear()
    cfg = default_config()
    cfg["port"] = PORT
    cfg["disk_cap_gb"] = 0
    cfg["min_free_gb"] = 0
    cfg["limits"]["max_upload_mb"] = 1
    save_config(tmp_path / "config.json", cfg)
    secrets = load_or_create_secrets(tmp_path / "secrets.json")
    state = build_state(
        root=tmp_path, config=cfg, secrets_data=secrets, port=PORT, platform=FakePlatform(), stubs=stubs,
        data_dir=data,
    )
    app = create_app(state, mount_backend=False)
    from app import diag_routes, engine_routes, rigs_routes
    app.include_router(engine_routes.router)
    app.include_router(rigs_routes.router)
    app.include_router(diag_routes.router)
    client = TestClient(app, base_url=f"http://127.0.0.1:{PORT}")
    client.host_key = secrets["host_key"]
    client.host_state = state
    return client


def _track_spool(monkeypatch):
    from starlette import formparsers
    written = {"n": 0}
    real = formparsers.SpooledTemporaryFile

    class Tracking(real):
        def write(self, data):
            written["n"] += len(data)
            return super().write(data)

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", Tracking)
    return written


@pytest.mark.parametrize(
    "path",
    [
        "/api/stacks/abc123abc123/calibration",
        "/api/me/rigs/1/photo",
    ],
)
def test_multipart_upload_without_a_token_writes_nothing(tmp_path, monkeypatch, path):
    """NEW-16: calibration and rig photos must not spool before auth."""
    written = _track_spool(monkeypatch)
    client = _host(tmp_path, monkeypatch)
    body = b"x" * (2 * 1024 * 1024)
    response = client.post(path, files={"file": ("big.bin", body, "application/octet-stream")})
    assert response.status_code == 401, response.text
    assert written["n"] == 0, written["n"]


def test_diag_http_does_not_read_the_whole_body(tmp_path, monkeypatch):
    """NEW-16: POST /api/diag/events checks the cap while streaming."""
    sizes = []
    real = Request.body

    async def wrapped(self):
        data = await real(self)
        sizes.append(len(data))
        return data

    monkeypatch.setattr(Request, "body", wrapped)
    client = _host(tmp_path, monkeypatch)
    payload = b"{" + b"x" * (1024 * 1024)
    response = client.post(
        "/api/diag/events",
        content=payload,
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 413, response.text
    assert sizes == [] or max(sizes) <= 256 * 1024 + 1


def test_random_invite_tokens_cannot_exhaust_the_redeem_ceiling(tmp_path, monkeypatch):
    """NEW-6: junk redeems stay on the client IP and leave a real invite usable."""
    client = _host(tmp_path, monkeypatch)
    signed = client.post("/host/api/session", json={"key": client.host_key})
    assert signed.status_code == 200, signed.text
    opened = client.put("/host/api/party", json={"name": "Friday"})
    assert opened.status_code == 200, opened.text
    created = client.post("/host/api/invites", json={"label": "Sam", "max_uses": 2})
    assert created.status_code == 201, created.text
    token = created.json()["token"]
    for i in range(105):
        junk = client.post(
            "/host/api/public/redeem",
            json={"token": f"junk-{i}", "device_name": "nope"},
        )
        assert junk.status_code in {404, 429}, junk.text
    real = client.post(
        "/host/api/public/redeem",
        json={"token": token, "device_name": "Sam"},
    )
    assert real.status_code == 200, real.text


def test_new6h_forged_connecting_ip_shares_the_origin_counter(tmp_path, monkeypatch):
    """NEW-6h: a non-global Cf-Connecting-IP does not get its own failure counter."""
    client = _host(tmp_path, monkeypatch, stubs=False)
    origin = client.host_state.network.origin_port
    tunnel = TestClient(client.app, base_url=f"http://127.0.0.1:{origin}")
    forged = [
        "192.168.1.1", "192.168.1.2", "10.0.0.1", "10.1.2.3", "172.16.0.4",
        "172.20.1.5", "127.0.0.1", "127.0.0.2", "169.254.1.1", "169.254.8.8",
        "::1", "fd00::1", "fd12:3456::2", "fc00::9", "fe80::1",
        "not-an-ip", "localhost", "::ffff:10.0.0.8", "::ffff:192.168.0.4",
        "224.0.0.1", "0.0.0.0", "255.255.255.255", "::", "ff02::1",
        "100.64.0.1", "192.0.0.1", "203.0.113.5", "198.51.100.9", "192.0.2.1",
        "192.168.9.9",
    ]
    assert len(forged) == 30

    def redeem(ip: str | None):
        headers = {} if ip is None else {"Cf-Connecting-Ip": ip}
        return tunnel.post(
            "/host/api/public/redeem",
            json={"token": "junk-not-real", "device_name": "guest"},
            headers=headers,
        ).status_code

    codes = [redeem(ip) for ip in forged]
    assert 429 in codes
    assert redeem(None) == 429
    assert redeem("8.8.8.8") == 404


def test_tunnel_origin_port_comes_from_the_manager_and_keys_per_client(tmp_path, monkeypatch):
    """NEW-18: Cf-Connecting-IP is per client on the tunnel origin, and ignored on the main port."""
    client = _host(tmp_path, monkeypatch, stubs=False)
    origin = client.host_state.network.origin_port
    assert isinstance(origin, int)
    assert origin not in {PORT, 8741}
    assert client.host_state.tunnel_origin_port == origin
    tunnel = TestClient(client.app, base_url=f"http://127.0.0.1:{origin}")

    def hit(ip):
        return tunnel.get("/health", headers={"Cf-Connecting-Ip": ip}).status_code

    assert hit("8.8.8.8") == 200
    assert hit("8.8.8.8") == 200
    assert hit("8.8.8.8") == 429
    assert hit("1.1.1.1") == 200
    main = [
        client.get("/host/api/health", headers={"Cf-Connecting-Ip": f"203.0.113.{n}"}).status_code
        for n in (1, 2, 3)
    ]
    assert main == [200, 200, 429]


def _response_ready(blob: bytes) -> bool:
    """True once the first response has its Content-Length body, not merely its headers."""
    if not blob.startswith(b"HTTP/1.1 "):
        return False
    head, sep, tail = blob.partition(b"\r\n\r\n")
    if not sep:
        return False
    for line in head.split(b"\r\n")[1:]:
        if line.lower().startswith(b"content-length:"):
            return len(tail) >= int(line.split(b":", 1)[1].strip())
    return False


def _http_responses(blob: bytes) -> list[tuple[int, bytes]]:
    found = []
    rest = blob
    while rest.startswith(b"HTTP/1.1 "):
        head, sep, tail = rest.partition(b"\r\n\r\n")
        if not sep:
            break
        status = int(head.split(b" ", 2)[1])
        length = 0
        for line in head.split(b"\r\n")[1:]:
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":", 1)[1].strip())
        found.append((status, tail[:length]))
        rest = tail[length:]
    return found


def test_a_short_body_does_not_become_an_empty_400_on_the_next_request():
    """A lying Content-Length must not leave the next keep-alive request as an empty 400."""
    import socket
    import threading

    import uvicorn

    from host.core.upload_guard import UploadCap

    async def inner(scope, receive, send):
        while True:
            message = await receive()
            if message.get("type") != "http.request" or not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b'{"ok":true}'})

    app = UploadCap(inner, authorize=lambda _token: True)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    deadline = time.time() + 5
    while time.time() < deadline and not server.started:
        time.sleep(0.02)
    raw = (
        "POST /api/diag/events HTTP/1.1\r\n"
        "Host: 127.0.0.1\r\n"
        "Content-Length: 80\r\n"
        "Connection: keep-alive\r\n"
        "\r\n"
        "abcd"
        "POST /api/diag/events HTTP/1.1\r\n"
        "Host: 127.0.0.1\r\n"
        "Content-Length: 2\r\n"
        "Connection: close\r\n"
        "\r\n"
        "{}"
    ).encode()
    try:
        assert server.started
        for _ in range(20):
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            try:
                client.sendall(raw)
                client.settimeout(2)
                data = b""
                while True:
                    try:
                        piece = client.recv(4096)
                    except socket.timeout:
                        break
                    if not piece:
                        break
                    data += piece
            finally:
                client.close()
            responses = _http_responses(data)
            assert responses, data
            assert all(body != b"" for status, body in responses if status == 400), responses
            assert responses[0][0] == 400
            assert b"Content-Length" in responses[0][1]
    finally:
        server.should_exit = True
        thread.join(timeout=3)


def test_a_long_body_keeps_one_status_across_thirty_runs(tmp_path, monkeypatch):
    """A body longer than Content-Length keeps one closed answer, thirty times.

    A lying-low diag body (declared length at or under 240 KiB, Connection: close,
    and more bytes still coming) is 422 when the guard can answer first. Uvicorn's
    parser can still reject those extra bytes with its own 400 before that 422 is
    written, because they are no longer part of the ASGI body. That one case accepts
    either status. A short body that never finishes is 408, so the client retries.
    A body that ends short of Content-Length is still 400. The connection is always closed.
    """
    import socket
    import threading

    import uvicorn
    from fastapi import FastAPI

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-0123456789abcdef")
    from app.config import get_settings
    get_settings.cache_clear()
    from app.diag_routes import router
    from host.core.upload_guard import UploadCap

    api = FastAPI()
    api.include_router(router)
    app = UploadCap(api)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    deadline = time.time() + 5
    while time.time() < deadline and not server.started:
        time.sleep(0.02)
    big = b"x" * (1024 * 1024 + 128)
    over = b"y" * (2 * 1024 * 1024)
    cases = (
        [(80, b"abcd", 408)] * 10
        + [(128, b"x" * 4096, 422)] * 10
        + [(200 * 1024, big, 422)] * 5
        + [(len(over) - 64, over, 413)] * 5
    )
    assert len(cases) == 30
    try:
        assert server.started
        for declared, body, expect in cases:
            lying_low = expect == 422 and declared <= 240 * 1024 and len(body) > declared
            raw = (
                "POST /api/diag/events HTTP/1.1\r\n"
                "Host: 127.0.0.1\r\n"
                f"Content-Length: {declared}\r\n"
                f"Connection: {'close' if lying_low else 'keep-alive'}\r\n"
                "\r\n"
            ).encode() + body
            client = socket.create_connection(("127.0.0.1", port), timeout=5)
            try:
                try:
                    client.sendall(raw)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                # A short body stays open until the idle timeout, then 408 so the client retries.
                # A finished short body, and the lying-low row, are not this case.
                client.settimeout(40 if expect == 408 else 5)
                data = b""
                while True:
                    try:
                        piece = client.recv(65536)
                    except (socket.timeout, ConnectionResetError):
                        break
                    if not piece:
                        break
                    data += piece
                    if _response_ready(data):
                        break
            finally:
                client.close()
            responses = _http_responses(data)
            assert responses, data[:200]
            allowed = (400, 422) if lying_low else (expect,)
            assert responses[0][0] in allowed, (declared, len(body), responses[0][0], responses[0][1][:120])
            head = data.split(b"\r\n\r\n", 1)[0].lower()
            assert b"connection: close" in head
            assert all(payload != b"" for status, payload in responses if status in {400, 408})
            if expect == 408:
                assert b"The upload was too slow. It will retry." in responses[0][1]
    finally:
        server.should_exit = True
        thread.join(timeout=3)


def _serve(app):
    import socket
    import threading

    import uvicorn

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    deadline = time.time() + 5
    while time.time() < deadline and not server.started:
        time.sleep(0.02)
    return server, thread, port


def _exchange(port: int, raw: bytes, *, pause_at: int | None = None, pause_s: float = 0.0) -> bytes:
    import socket

    client = socket.create_connection(("127.0.0.1", port), timeout=10)
    try:
        if pause_at is None:
            try:
                client.sendall(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            client.sendall(raw[:pause_at])
            time.sleep(pause_s)
            try:
                client.sendall(raw[pause_at:])
            except (BrokenPipeError, ConnectionResetError):
                pass
        client.settimeout(10)
        data = b""
        while True:
            try:
                piece = client.recv(65536)
            except (socket.timeout, ConnectionResetError):
                break
            if not piece:
                break
            data += piece
            if _response_ready(data):
                break
        return data
    finally:
        client.close()


def test_a_slow_two_part_body_on_a_normal_route_returns_200():
    """A guest stream-init split by 1, 2 or 5 s is the route's 200, not a 400 from a short wait."""
    from fastapi import FastAPI, Request

    from host.core.upload_guard import UploadCap

    api = FastAPI()

    @api.post("/api/stacks/abc/subs/stream")
    async def start(request: Request):
        body = await request.body()
        return {"n": len(body)}

    app = UploadCap(api, cap_bytes=8 * 1024 * 1024)
    server, thread, port = _serve(app)
    payload = b'{"upload_id":"slow","filename":"Light_M42.fit","size":128}'
    try:
        assert server.started
        for pause in (1, 2, 5):
            raw = (
                "POST /api/stacks/abc/subs/stream HTTP/1.1\r\n"
                "Host: 127.0.0.1\r\n"
                f"Content-Length: {len(payload)}\r\n"
                "Content-Type: application/json\r\n"
                "Connection: close\r\n"
                "\r\n"
            ).encode() + payload
            split = raw.index(b"\r\n\r\n") + 4 + len(payload) // 2
            data = _exchange(port, raw, pause_at=split, pause_s=pause)
            responses = _http_responses(data)
            assert responses, data[:200]
            assert responses[0][0] == 200, (pause, responses[0][0], responses[0][1][:160])
            assert str(len(payload)).encode() in responses[0][1]
    finally:
        server.should_exit = True
        thread.join(timeout=3)


def test_a_slow_diag_body_is_not_cut_off_before_the_declared_length(tmp_path, monkeypatch):
    """The diag lying-low row stays 422 when the body pauses. A short wall clock must not answer 400."""
    from fastapi import FastAPI

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-0123456789abcdef")
    from app.config import get_settings
    get_settings.cache_clear()
    from app.diag_routes import router
    from host.core.upload_guard import UploadCap

    api = FastAPI()
    api.include_router(router)
    app = UploadCap(api)
    server, thread, port = _serve(app)
    declared = 200 * 1024
    body = b"x" * (declared + 4096)
    raw = (
        "POST /api/diag/events HTTP/1.1\r\n"
        "Host: 127.0.0.1\r\n"
        f"Content-Length: {declared}\r\n"
        "Connection: close\r\n"
        "\r\n"
    ).encode() + body
    split = raw.index(b"\r\n\r\n") + 4 + (64 * 1024)
    try:
        assert server.started
        data = _exchange(port, raw, pause_at=split, pause_s=0.7)
        responses = _http_responses(data)
        assert responses, data[:200]
        assert responses[0][0] == 422, (responses[0][0], responses[0][1][:160])
        head = data.split(b"\r\n\r\n", 1)[0].lower()
        assert b"connection: close" in head
    finally:
        server.should_exit = True
        thread.join(timeout=3)


def test_content_length_and_chunked_together_is_400():
    """Both body headers, in either order, are 400 on a stream PUT and on a normal POST."""
    from host.core.upload_guard import UploadCap

    called = {"n": 0}

    async def inner(scope, receive, send):
        called["n"] += 1
        total = 0
        while True:
            message = await receive()
            if message.get("type") != "http.request":
                break
            total += len(message.get("body") or b"")
            if not message.get("more_body"):
                break
        body = b'{"n":%d}' % total
        await send({
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        })
        await send({"type": "http.response.body", "body": body})

    app = UploadCap(inner, cap_bytes=8 * 1024 * 1024)
    server, thread, port = _serve(app)
    chunk = b"A" * 100 + b"B" * 40
    encoded = f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n0\r\n\r\n"
    orders = (
        ("Content-Length: 100", "Transfer-Encoding: chunked"),
        ("Transfer-Encoding: chunked", "Content-Length: 100"),
    )
    targets = (
        ("PUT", "/api/stacks/abc/subs/stream/tok"),
        ("POST", "/api/stacks/abc/subs"),
    )
    try:
        assert server.started
        for method, path in targets:
            for first, second in orders:
                raw = (
                    f"{method} {path} HTTP/1.1\r\n"
                    "Host: 127.0.0.1\r\n"
                    f"{first}\r\n"
                    f"{second}\r\n"
                    "Connection: close\r\n"
                    "\r\n"
                ).encode() + encoded
                called["n"] = 0
                data = _exchange(port, raw)
                responses = _http_responses(data)
                assert responses, (method, first, data[:200])
                assert responses[0][0] == 400, (method, first, responses[0][0], responses[0][1][:160])
                head = data.split(b"\r\n\r\n", 1)[0].lower()
                assert b"connection: close" in head
                assert called["n"] == 0
    finally:
        server.should_exit = True
        thread.join(timeout=3)


def _stall_app():
    from fastapi import FastAPI

    from app.diag_routes import router
    from host.core.upload_guard import UploadCap

    api = FastAPI()
    api.include_router(router)

    @api.get("/api/me")
    def me():
        return {"ok": True}

    @api.post("/host/api/public/redeem")
    async def redeem(request):
        await request.json()
        return {"ok": True}

    return UploadCap(api)


def _open_stall(port: int, path: str, declared: int, first: bytes = b"", *, headers: str = "") -> "socket.socket":
    import socket

    raw = (
        f"POST {path} HTTP/1.1\r\n"
        "Host: 127.0.0.1\r\n"
        f"Content-Length: {declared}\r\n"
        "Connection: keep-alive\r\n"
        f"{headers}"
        "\r\n"
    ).encode() + first
    client = socket.create_connection(("127.0.0.1", port), timeout=2)
    client.sendall(raw)
    return client


def _read_for(client, seconds: float) -> bytes:
    import socket

    client.settimeout(seconds)
    data = b""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            piece = client.recv(65536)
        except socket.timeout:
            break
        if not piece:
            break
        data += piece
        if _response_ready(data):
            break
    return data


def test_a_diag_stall_with_no_body_closes(monkeypatch, tmp_path):
    """Content-Length and no bytes must be answered from the first read, not left open."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-0123456789abcdef")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "0.3")
    from app.config import get_settings
    get_settings.cache_clear()
    from host.core.upload_guard import reset_body_slots

    reset_body_slots()
    server, thread, port = _serve(_stall_app())
    client = None
    try:
        assert server.started
        client = _open_stall(port, "/api/diag/events", 2000)
        started = time.monotonic()
        data = _read_for(client, 1.5)
        elapsed = time.monotonic() - started
        responses = _http_responses(data)
        assert responses, data[:200]
        assert responses[0][0] == 408
        assert b"The upload was too slow. It will retry." in responses[0][1]
        from host.core.upload_guard import cut_limit
        assert elapsed < cut_limit(0.3)
        assert b"connection: close" in data.split(b"\r\n\r\n", 1)[0].lower()
    finally:
        if client is not None:
            client.close()
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()


def test_a_partial_redeem_body_closes(monkeypatch, tmp_path):
    """A JSON body that stops halfway is closed by the same idle timer."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-0123456789abcdef")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "0.3")
    from app.config import get_settings
    get_settings.cache_clear()
    from host.core.upload_guard import reset_body_slots

    reset_body_slots()
    server, thread, port = _serve(_stall_app())
    client = None
    try:
        assert server.started
        client = _open_stall(port, "/host/api/public/redeem", 40, b'{"token":')
        started = time.monotonic()
        data = _read_for(client, 1.5)
        elapsed = time.monotonic() - started
        responses = _http_responses(data)
        assert responses, data[:200]
        assert responses[0][0] == 408
        assert b"The upload was too slow. It will retry." in responses[0][1]
        from host.core.upload_guard import cut_limit
        assert elapsed < cut_limit(0.3)
        assert b"connection: close" in data.split(b"\r\n\r\n", 1)[0].lower()
    finally:
        if client is not None:
            client.close()
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()


def test_the_ninth_stall_from_one_ip_is_503_and_me_stays_fast(monkeypatch, tmp_path):
    """Eight stalls fill the per-IP cap. The next one is 503, and /api/me is still quick."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-0123456789abcdef")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "5")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "0.2")
    from app.config import get_settings
    get_settings.cache_clear()
    from host.core.upload_guard import reset_body_slots

    reset_body_slots()
    server, thread, port = _serve(_stall_app())
    held = []
    try:
        assert server.started
        for index in range(8):
            held.append(_open_stall(
                port, "/api/diag/events", 2000, headers=f"CF-Connecting-IP: 8.8.8.{index}\r\n",
            ))
        time.sleep(0.45)
        extra = _open_stall(port, "/api/diag/events", 2000, headers="CF-Connecting-IP: 1.1.1.1\r\n")
        held.append(extra)
        started = time.monotonic()
        data = _read_for(extra, 1.0)
        assert time.monotonic() - started < 1.0
        responses = _http_responses(data)
        assert responses, data[:200]
        assert responses[0][0] == 503
        assert b"connection: close" in data.split(b"\r\n\r\n", 1)[0].lower()
        import socket
        guest = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            t0 = time.monotonic()
            guest.sendall(b"GET /api/me HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            page = _read_for(guest, 1.0)
            assert time.monotonic() - t0 < 1.0
            assert _http_responses(page)[0][0] == 200
        finally:
            guest.close()
    finally:
        for client in held:
            client.close()
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()


def test_cf_connecting_ip_counts_only_on_the_tunnel_port():
    from host.core.upload_guard import body_client_ip

    scope = {
        "client": ("127.0.0.1", 9),
        "server": ("127.0.0.1", 9000),
        "headers": [(b"cf-connecting-ip", b"8.8.8.8")],
    }
    assert body_client_ip(scope, 9000) == "8.8.8.8"
    assert body_client_ip(scope, 8000) == "127.0.0.1"
    direct = dict(scope, client=("198.51.100.9", 9))
    assert body_client_ip(direct, 9000) == "198.51.100.9"


def test_startup_logs_the_open_file_limit():
    import logging

    from host.core.run import raise_open_file_limit

    logger = logging.getLogger("starparty.host")
    logger.setLevel(logging.INFO)
    found: list[str] = []

    class Grab(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            found.append(record.getMessage())

    handler = Grab()
    logger.addHandler(handler)
    try:
        raise_open_file_limit()
    finally:
        logger.removeHandler(handler)
    assert any("open-file limit" in message for message in found)


def test_startup_tries_to_raise_the_soft_limit_toward_4096(monkeypatch):
    import logging
    import resource

    monkeypatch.setattr(resource, "getrlimit", lambda _which: (256, resource.RLIM_INFINITY))
    seen: dict[str, tuple] = {}

    def record(_which, pair):
        seen["pair"] = pair

    monkeypatch.setattr(resource, "setrlimit", record)
    logger = logging.getLogger("starparty.host")
    found: list[str] = []

    class Grab(logging.Handler):
        def emit(self, record_: logging.LogRecord) -> None:
            found.append(record_.getMessage())

    handler = Grab()
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        from host.core.run import raise_open_file_limit
        raise_open_file_limit()
    finally:
        logger.removeHandler(handler)
    assert seen["pair"][0] == 4096
    assert any("4096" in message for message in found)


def test_connection_budget_keeps_an_ingest_reserve(monkeypatch):
    import resource

    monkeypatch.delenv("STARPARTY_CONN_GLOBAL", raising=False)
    monkeypatch.setenv("INGEST_WORKERS", "2")
    monkeypatch.setattr(resource, "getrlimit", lambda _which: (256, 8192))
    from host.core.http_limits import global_connection_cap, ingest_fd_reserve

    assert ingest_fd_reserve() == 2 * 4 + 8
    assert global_connection_cap() == 256 - 64 - ingest_fd_reserve()


def _diag_scope(body: bytes, *, client=("10.2.0.8", 4000)) -> dict:
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/diag/events",
        "headers": [(b"content-length", str(len(body)).encode())],
        "query_string": b"",
        "client": client,
        "server": ("127.0.0.1", 9),
    }
    return scope


def _run_guard(guard, scope, body: bytes):
    sent = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    async def run():
        await guard(scope, receive, send)

    try:
        asyncio.run(run())
    except OSError:
        return sent
    return sent


def test_a_failed_temp_file_does_not_keep_the_slot(monkeypatch):
    """ENOSPC and EMFILE happen while pulling is paused. The slot must not stick."""
    import errno
    import tempfile

    from host.core.upload_guard import UploadCap, _SLOTS, reset_body_slots

    reset_body_slots()

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    guard = UploadCap(inner)
    body = b'{"events":[]}'
    scope = _diag_scope(body)

    def fail(code):
        def boom(*args, **kwargs):
            raise OSError(code, "full")
        return boom

    for code in (errno.ENOSPC, errno.EMFILE, errno.ENFILE):
        monkeypatch.setattr(tempfile, "mkstemp", fail(code))
        for _ in range(35):
            sent = _run_guard(guard, scope, body)
            assert sent and sent[0]["status"] == 503, code
        assert _SLOTS.counts() == {"host": 0, "tunnel": 0, "lan": 0}, code
    monkeypatch.undo()
    sent = _run_guard(guard, scope, body)
    assert sent and sent[0]["status"] == 200
    assert _SLOTS.counts() == {"host": 0, "tunnel": 0, "lan": 0}


def test_seventy_temp_file_failures_then_a_normal_upload(monkeypatch):
    import errno
    import tempfile

    from host.core.upload_guard import UploadCap, _SLOTS, reset_body_slots

    reset_body_slots()

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    guard = UploadCap(inner)
    body = b'{"events":[]}'
    scope = _diag_scope(body, client=("10.2.0.9", 1))

    def boom(*args, **kwargs):
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(tempfile, "mkstemp", boom)
    for _ in range(70):
        _run_guard(guard, scope, body)
    assert _SLOTS.counts()["lan"] == 0
    monkeypatch.undo()
    sent = _run_guard(guard, scope, body)
    assert sent and sent[0]["status"] == 200


def test_a_fresh_slot_is_kept_and_an_old_one_is_reclaimed():
    """The safety net must not free a body that is still inside its idle window."""
    from host.core.upload_guard import _SLOTS, reset_body_slots

    reset_body_slots()
    fresh = _SLOTS.take("lan", "10.9.9.9")
    stale = _SLOTS.take("lan", "10.9.9.8")
    assert fresh is not None and stale is not None
    stale.acquired_at -= 10_000
    dropped = _SLOTS.reclaim(limit=30)
    assert dropped == 1
    assert _SLOTS.key_count("lan", "10.9.9.9") == 1
    assert _SLOTS.key_count("lan", "10.9.9.8") == 0
    _SLOTS.give(fresh)
    _SLOTS.give(fresh)
    assert _SLOTS.counts()["lan"] == 0


def test_a_fast_upload_does_not_use_a_slot_even_when_the_pool_is_empty(monkeypatch):
    """Charging immediately would turn a zero pool into a 503 for every upload."""
    monkeypatch.setenv("STARPARTY_LAN_SLOTS", "0")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "1")
    from host.core.upload_guard import UploadCap, reset_body_slots

    reset_body_slots()

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    sent = _run_guard(UploadCap(inner), _diag_scope(b'{"events":[]}'), b'{"events":[]}')
    assert sent and sent[0]["status"] == 200


def test_ipv6_in_one_prefix_shares_one_bucket_and_tunnel_unknown_is_not_loopback():
    from host.core.upload_guard import _SLOTS, address_key, pool_for, reset_body_slots

    reset_body_slots()
    first = None
    for index in range(66):
        slot = _SLOTS.take("lan", address_key(f"2001:db8:1::{index}"))
        if index == 0:
            first = slot
    bucket = address_key("2001:db8:1::1")
    assert _SLOTS.key_count("lan", bucket) == 8
    other = address_key("2001:db8:2::1")
    assert other != bucket
    assert _SLOTS.take("lan", other) is not None
    reset_body_slots()
    assert first is not None and first.released

    tunnel = {
        "type": "http",
        "method": "POST",
        "path": "/api/diag/events",
        "headers": [],
        "client": ("127.0.0.1", 4),
        "server": ("127.0.0.1", 9000),
    }
    assert pool_for(tunnel, 9000) == ("tunnel", "tunnel-unknown")
    with_cf = dict(tunnel, headers=[(b"cf-connecting-ip", b"8.8.8.8")])
    assert pool_for(with_cf, 9000) == ("tunnel", "8.8.8.8")
    lan = dict(tunnel, server=("127.0.0.1", 80))
    assert pool_for(lan, 9000) == ("lan", "127.0.0.1")
    host = dict(tunnel, path="/host/api/session")
    assert pool_for(host, 111, 9000) == ("host", "127.0.0.1")
    public = dict(tunnel, path="/host/api/public/redeem")
    assert pool_for(public, 9000) == ("tunnel", "tunnel-unknown")


def test_tunnel_stalls_do_not_block_the_host_or_a_lan_upload(monkeypatch, tmp_path):
    """A full tunnel pool must leave host sign-in and a direct LAN upload alone."""
    import socket
    import threading

    import uvicorn
    from fastapi import FastAPI, Request

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-0123456789abcdef")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "5")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "0.2")
    monkeypatch.setenv("STARPARTY_TUNNEL_SLOTS", "2")
    from app.config import get_settings
    get_settings.cache_clear()
    from host.core.upload_guard import UploadCap, _SLOTS, reset_body_slots

    reset_body_slots()
    api = FastAPI()

    @api.post("/host/api/session")
    async def session(request: Request):
        await request.body()
        return {"ok": True}

    @api.post("/host/api/invites")
    async def invites(request: Request):
        await request.body()
        return {"ok": True}

    @api.post("/host/api/network/tunnel")
    async def tunnel_off(request: Request):
        await request.body()
        return {"ok": True}

    @api.post("/api/stacks/abc/subs")
    async def upload(request: Request):
        await request.body()
        return {"ok": True}

    tunnel_sock = socket.socket()
    lan_sock = socket.socket()
    tunnel_sock.bind(("127.0.0.1", 0))
    lan_sock.bind(("127.0.0.1", 0))
    tunnel_port = tunnel_sock.getsockname()[1]
    lan_port = lan_sock.getsockname()[1]
    app = UploadCap(api, cap_bytes=8 * 1024 * 1024, tunnel_port=tunnel_port, host_port=lan_port)
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    thread = threading.Thread(target=lambda: server.run(sockets=[tunnel_sock, lan_sock]), daemon=True)
    thread.start()
    deadline = time.time() + 5
    while time.time() < deadline and not server.started:
        time.sleep(0.02)
    held = []
    try:
        assert server.started
        for index in range(2):
            held.append(_open_stall(
                tunnel_port, "/api/diag/events", 2000,
                headers=f"CF-Connecting-IP: 8.8.8.{index + 1}\r\n",
            ))
        time.sleep(0.45)
        assert _SLOTS.counts()["tunnel"] == 2
        assert _SLOTS.counts()["lan"] == 0
        assert _SLOTS.key_count("lan", "127.0.0.1") == 0
        blocked = _open_stall(
            tunnel_port, "/api/diag/events", 2000, headers="CF-Connecting-IP: 1.1.1.1\r\n",
        )
        held.append(blocked)
        data = _read_for(blocked, 1.0)
        assert _http_responses(data)[0][0] == 503

        def post(port, path):
            auth = "" if path.endswith("/session") else "Authorization: Bearer host-key\r\n"
            raw = (
                f"POST {path} HTTP/1.1\r\n"
                "Host: 127.0.0.1\r\n"
                "Content-Length: 2\r\n"
                "Content-Type: application/json\r\n"
                f"{auth}"
                "Connection: close\r\n"
                "\r\n"
                "{}"
            ).encode()
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            try:
                client.sendall(raw)
                return _http_responses(_read_for(client, 2.0))[0][0]
            finally:
                client.close()

        assert post(lan_port, "/host/api/session") == 200
        assert post(lan_port, "/host/api/invites") == 200
        assert post(lan_port, "/host/api/network/tunnel") == 200
        assert post(lan_port, "/api/stacks/abc/subs") == 200
        # A LAN stall is a different pool, so it is not refused while the tunnel is full.
        lan_stall = _open_stall(lan_port, "/api/diag/events", 2000)
        held.append(lan_stall)
        time.sleep(0.45)
        assert _SLOTS.counts()["lan"] == 1
        assert _http_responses(_read_for(lan_stall, 0.2)) == []
    finally:
        for client in held:
            client.close()
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()


def test_off_machine_host_stalls_take_no_slots(monkeypatch):
    """A LAN or tunnel stall on /host/api/session is refused before a slot is charged."""
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "0.2")
    from host.core.upload_guard import UploadCap, _SLOTS, reset_body_slots

    reset_body_slots()

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    guard = UploadCap(inner, host_port=80, tunnel_port=9000)

    async def stall(client, server, path="/host/api/session"):
        scope = {
            "type": "http", "method": "POST", "path": path,
            "headers": [(b"content-length", b"80")],
            "query_string": b"", "client": client, "server": server,
        }

        async def receive():
            await asyncio.sleep(30)
            return {"type": "http.request", "body": b"{}", "more_body": False}

        sent = []

        async def send(message):
            sent.append(message)

        await guard(scope, receive, send)
        return sent

    async def scenario():
        for index in range(8):
            sent = await stall(("10.1.1.8", 1), ("127.0.0.1", 80))
            assert sent and sent[0]["status"] == 403, index
            sent = await stall(("127.0.0.1", 1), ("127.0.0.1", 9000))
            assert sent and sent[0]["status"] == 403, index
        return _SLOTS.counts()

    assert asyncio.run(scenario()) == {"host": 0, "tunnel": 0, "lan": 0}


def test_health_stays_open_and_a_signed_out_get_is_not_a_403():
    """Health is the probe from anywhere. A signed-out GET has no body, so the route answers.

    An unsigned POST still stops before the body is read. Refusing that GET would
    turn the host page's sign-in check from 401 into 403.
    """
    from host.core.upload_guard import UploadCap

    seen = {"receive": 0}

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    guard = UploadCap(inner, host_port=80, tunnel_port=9000)

    async def call(method, path, client, server, *, body=False):
        scope = {
            "type": "http", "method": method, "path": path,
            "headers": [(b"content-length", b"40")] if body else [],
            "query_string": b"", "client": client, "server": server,
        }
        sent = []

        async def receive():
            seen["receive"] += 1
            return {"type": "http.request", "body": b'{"password":"x"}', "more_body": False}

        async def send(message):
            sent.append(message)

        await guard(scope, receive, send)
        return sent

    async def scenario():
        lan_health = await call("GET", "/host/api/health", ("10.4.4.4", 1), ("10.4.4.4", 80))
        origin_health = await call("GET", "/host/api/health", ("127.0.0.1", 1), ("127.0.0.1", 9000))
        status = await call("GET", "/host/api/status", ("127.0.0.1", 1), ("127.0.0.1", 80))
        before = seen["receive"]
        posted = await call(
            "POST", "/host/api/invites", ("127.0.0.1", 1), ("127.0.0.1", 80), body=True,
        )
        return lan_health, origin_health, status, before, posted, seen["receive"]

    lan_health, origin_health, status, before, posted, after = asyncio.run(scenario())
    assert lan_health[0]["status"] == 200
    assert origin_health[0]["status"] == 200
    assert status[0]["status"] == 200
    assert posted[0]["status"] == 403
    assert after == before


def _header_server(monkeypatch, app):
    import socket
    import threading

    import uvicorn

    from host.core.http_limits import HeaderWatchProtocol, reset_connection_caps

    reset_connection_caps()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(
        app, log_level="error", access_log=False, http=HeaderWatchProtocol,
    ))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    deadline = time.time() + 5
    while time.time() < deadline and not server.started:
        time.sleep(0.02)
    return server, thread, port


def test_partial_headers_close_and_a_paused_header_still_completes(monkeypatch):
    """A header timeout must close a half-sent request without cutting a slow but finished one."""
    import socket

    from fastapi import FastAPI

    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "0.4")
    from host.core.http_limits import reset_connection_caps

    api = FastAPI()

    @api.get("/api/me")
    def me():
        return {"ok": True}

    server, thread, port = _header_server(monkeypatch, api)
    try:
        assert server.started
        partial = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            partial.sendall(b"GET /api/me HT")
            started = time.monotonic()
            partial.settimeout(2)
            try:
                data = partial.recv(1024)
            except socket.timeout:
                data = b"still-open"
            assert data == b""
            assert time.monotonic() - started < 1.2
        finally:
            partial.close()
        headers = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            headers.sendall(b"GET /api/me HTTP/1.1\r\nHost: 127.0.0.1\r\n")
            started = time.monotonic()
            headers.settimeout(2)
            try:
                data = headers.recv(1024)
            except socket.timeout:
                data = b"still-open"
            assert data == b""
            assert time.monotonic() - started < 1.2
        finally:
            headers.close()
        slow = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            slow.sendall(b"GET /api/me HTTP/1.1\r\n")
            time.sleep(0.15)
            slow.sendall(b"Host: 127.0.0.1\r\nConnection: close\r\n\r\n")
            page = _read_for(slow, 2.0)
            assert _http_responses(page)[0][0] == 200
        finally:
            slow.close()
    finally:
        server.should_exit = True
        thread.join(timeout=3)
        reset_connection_caps()


def test_the_next_connection_past_the_address_cap_is_refused(monkeypatch):
    """One address fills its open-connection cap. A different address still gets /api/me."""
    import socket

    from fastapi import FastAPI

    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "5")
    monkeypatch.setenv("STARPARTY_CONN_PER_ADDRESS", "3")
    from host.core.http_limits import reset_connection_caps

    api = FastAPI()

    @api.get("/api/me")
    def me():
        return {"ok": True}

    server, thread, port = _header_server(monkeypatch, api)
    held = []
    try:
        assert server.started
        for _ in range(3):
            client = socket.socket()
            client.bind(("127.0.0.1", 0))
            client.connect(("127.0.0.1", port))
            client.sendall(b"GET /api/me HTTP/1.1\r\nHost: x\r\n")
            held.append(client)
        time.sleep(0.1)
        refused = socket.socket()
        refused.bind(("127.0.0.1", 0))
        refused.settimeout(1)
        refused.connect(("127.0.0.1", port))
        try:
            data = refused.recv(1024)
        except socket.timeout:
            data = b"still-open"
        assert data == b""
        other = socket.socket()
        other.bind(("127.0.0.2", 0))
        other.connect(("127.0.0.1", port))
        try:
            started = time.monotonic()
            other.sendall(b"GET /api/me HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            page = _read_for(other, 1.0)
            assert time.monotonic() - started < 1.0
            assert _http_responses(page)[0][0] == 200
        finally:
            other.close()
        refused.close()
        for client in held:
            client.close()
        held.clear()
        time.sleep(0.1)
        again = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            again.sendall(b"GET /api/me HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            assert _http_responses(_read_for(again, 1.0))[0][0] == 200
        finally:
            again.close()
    finally:
        for client in held:
            try:
                client.close()
            except OSError:
                pass
        server.should_exit = True
        thread.join(timeout=3)
        reset_connection_caps()


def test_tunnel_port_is_read_on_each_request():
    """A re-picked origin port changes both body classification and the connection exemption."""
    from types import SimpleNamespace

    from host.core.http_limits import bind_connection_limits, peer_cap_applies
    from host.core.upload_guard import UploadCap, pool_for

    state = SimpleNamespace(port=80, tunnel_origin_port=9000)
    guard = UploadCap(lambda *_args: None, tunnel_port=lambda: state.tunnel_origin_port, host_port=lambda: state.port)
    bind_connection_limits(state)
    scope = {
        "type": "http", "method": "POST", "path": "/api/diag/events", "headers": [],
        "client": ("127.0.0.1", 4), "server": ("127.0.0.1", 9000),
    }
    try:
        assert pool_for(scope, guard._tunnel(), guard._host())[0] == "tunnel"
        assert peer_cap_applies(9000, "127.0.0.1") is False
        state.tunnel_origin_port = 2222
        assert pool_for(scope, guard._tunnel(), guard._host())[0] == "lan"
        assert peer_cap_applies(9000, "127.0.0.1") is True
        assert peer_cap_applies(80, "127.0.0.1") is False
        assert peer_cap_applies(80, "10.1.1.9") is True
    finally:
        bind_connection_limits(None)
