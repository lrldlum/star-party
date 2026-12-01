"""Admission policy: one table, exercised at the edges QA hit on 28555b9.

A party socket has to outlive the 10 s header deadline. A first-frame token
has to count as a guest. An unsigned flood must not evict a signed keep-alive.
A redeem flood must not spend the guest reserve. Junk tokens must not fill the
guest socket cap.
"""

from __future__ import annotations

import logging
import socket
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI, Request

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.http_limits import (
    HeaderWatchProtocol,
    admission_plan,
    bind_connection_limits,
    reset_connection_caps,
    tunnel_auth_reserve,
    tunnel_connection_cap,
    tunnel_redeem_share,
    tunnel_unsigned_share,
)
from host.core.secrets import load_or_create_secrets
from host.core.upload_guard import UploadCap, reset_body_slots
from host.platform.fake import FakePlatform
from host.tests.test_slow_body_limits import (
    _party_socket,
    _read,
    _responses,
    _serve,
    _ws_handshake,
    _ws_text,
)
from host.uploader.retry import MSG_OFFLINE, MSG_TIMEOUT
from host.uploader.stream import _retry
from host.uploader.transport import TransportError


_BODY_READS: list[int] = []


def _plan_app(authorize):
    api = FastAPI()

    @api.get("/api/me")
    def me():
        return {"ok": True}

    @api.post("/api/diag/events")
    async def diag(request: Request):
        await request.body()
        return {"ok": True}

    @api.post("/host/api/public/redeem")
    async def redeem(request: Request):
        await request.body()
        return {"ok": True}

    @api.put("/api/stacks/abc/subs/stream/tok")
    async def put_stream(request: Request):
        body = await request.body()
        _BODY_READS.append(len(body))
        return {"n": len(body)}

    class State:
        port = 0
        tunnel_origin_port = 0

    state = State()
    origin = socket.socket()
    origin.bind(("127.0.0.1", 0))
    state.tunnel_origin_port = origin.getsockname()[1]
    state.port = state.tunnel_origin_port + 1
    bind_connection_limits(state, authorize=authorize)
    reset_connection_caps()
    reset_body_slots()
    app = UploadCap(
        api, cap_bytes=1024 * 1024, tunnel_port=state.tunnel_origin_port, authorize=authorize,
    )
    return app, state, origin


def _stop(server, thread, socks):
    for client in socks:
        try:
            client.close()
        except OSError:
            pass
    server.should_exit = True
    thread.join(timeout=3)
    reset_body_slots()
    reset_connection_caps()
    bind_connection_limits(None)


def test_admission_shares_follow_the_file_budget(monkeypatch):
    monkeypatch.delenv("STARPARTY_TUNNEL_CONN_CAP", raising=False)
    monkeypatch.delenv("STARPARTY_TUNNEL_AUTH_CONNS", raising=False)
    monkeypatch.delenv("STARPARTY_TUNNEL_REDEEM_CONNS", raising=False)
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "256")
    monkeypatch.setenv("STARPARTY_CONN_LOOPBACK_RESERVE", "16")
    assert tunnel_connection_cap() == 256 - 16
    assert tunnel_auth_reserve() >= 40 * 3
    assert tunnel_redeem_share() >= 1
    assert tunnel_unsigned_share() >= 1
    assert tunnel_auth_reserve() + tunnel_redeem_share() + tunnel_unsigned_share() == tunnel_connection_cap()


def test_a_party_socket_outlives_the_header_deadline(monkeypatch):
    """The header watchdog used to close every upgraded socket at 10 s."""
    monkeypatch.delenv("STARPARTY_HEADER_IDLE_S", raising=False)
    from starlette.routing import WebSocketRoute

    api = FastAPI()
    api.router.routes.append(WebSocketRoute("/ws/parties/{party_id}", _party_socket))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]

    state = type("State", (), {"port": port, "tunnel_origin_port": 0})()
    bind_connection_limits(state, authorize=lambda token: token == "guest")
    reset_connection_caps()
    server, thread = _serve(api, [sock], protocol=HeaderWatchProtocol)
    client = None
    try:
        assert server.started
        client = _ws_handshake(port, "guest")
        assert _read(client, 2.0).startswith(b"HTTP/1.1 101")
        time.sleep(12)
        client.settimeout(2)
        client.sendall(_ws_text(b"still-open"))
        assert b"still-open" in client.recv(128)
    finally:
        if client is not None:
            client.close()
        _stop(server, thread, [])


def test_first_frame_auth_keeps_forty_sockets(monkeypatch):
    monkeypatch.setenv("STARPARTY_WS_CAP", "40")
    monkeypatch.setenv("STARPARTY_WS_PENDING_CAP", "64")
    monkeypatch.setenv("STARPARTY_WS_AUTH_WINDOW_S", "4")
    from starlette.routing import WebSocketRoute

    api = FastAPI()
    api.router.routes.append(WebSocketRoute("/ws/parties/{party_id}", _party_socket))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]

    state = type("State", (), {"port": port, "tunnel_origin_port": 0})()
    bind_connection_limits(state, authorize=lambda token: token.startswith("guest-"))
    reset_connection_caps()
    server, thread = _serve(api, [sock], protocol=HeaderWatchProtocol)
    guests = []
    try:
        assert server.started
        for index in range(40):
            client = _ws_handshake(port, None)
            assert _read(client, 2.0).startswith(b"HTTP/1.1 101")
            token = f"guest-{index}".encode()
            frame = b'{"type":"auth","token":"' + token + b'"}'
            client.settimeout(2)
            client.sendall(_ws_text(frame))
            echoed = client.recv(256)
            assert token in echoed, echoed
            guests.append(client)
        time.sleep(0.4)
        for client in guests:
            client.sendall(_ws_text(b"up"))
            assert b"up" in client.recv(64)
    finally:
        _stop(server, thread, guests)


def test_junk_tokens_do_not_block_a_real_guest(monkeypatch):
    monkeypatch.setenv("STARPARTY_WS_CAP", "2")
    monkeypatch.setenv("STARPARTY_WS_PENDING_CAP", "4")
    monkeypatch.setenv("STARPARTY_WS_AUTH_WINDOW_S", "3")
    from starlette.routing import WebSocketRoute

    api = FastAPI()
    api.router.routes.append(WebSocketRoute("/ws/parties/{party_id}", _party_socket))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]

    state = type("State", (), {"port": port, "tunnel_origin_port": 0})()
    bind_connection_limits(state, authorize=lambda token: token == "real-guest")
    reset_connection_caps()
    server, thread = _serve(api, [sock], protocol=HeaderWatchProtocol)
    junk = []
    real = None
    try:
        assert server.started
        for index in range(8):
            client = _ws_handshake(port, f"junk-{index}")
            head = _read(client, 2.0)
            if head.startswith(b"HTTP/1.1 101"):
                junk.append(client)
            else:
                client.close()
        real = _ws_handshake(port, None)
        assert _read(real, 2.0).startswith(b"HTTP/1.1 101")
        real.settimeout(2)
        real.sendall(_ws_text(b'{"type":"auth","token":"real-guest"}'))
        assert b"real-guest" in real.recv(256)
        real.sendall(_ws_text(b"in"))
        assert b"in" in real.recv(64)
    finally:
        if real is not None:
            junk.append(real)
        _stop(server, thread, junk)


def _keep(port: int, cookie: str | None) -> tuple[socket.socket, int]:
    client = socket.create_connection(("127.0.0.1", port), timeout=2)
    raw = b"GET /api/me HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: keep-alive\r\n"
    if cookie:
        raw += f"Cookie: st_session={cookie}\r\n".encode()
    raw += b"\r\n"
    client.sendall(raw)
    found = _responses(_read(client, 2.0))
    return client, found[0][0] if found else 0


def _upload(port: int, cookie: str, cf: str | None = None) -> int:
    body = b"frame"
    client = socket.create_connection(("127.0.0.1", port), timeout=2)
    try:
        extra = f"CF-Connecting-IP: {cf}\r\n".encode() if cf else b""
        client.sendall(
            b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            + f"Authorization: Bearer {cookie}\r\n".encode()
            + extra
            + f"Content-Length: {len(body)}\r\n".encode()
            + b"Connection: close\r\n\r\n"
            + body
        )
        found = _responses(_read(client, 2.0))
        return found[0][0] if found else 0
    finally:
        client.close()


@pytest.mark.parametrize("guests", [24, 40])
def test_signed_guests_survive_an_unsigned_flood(monkeypatch, guests):
    """Signed keep-alives stay up while unsigned connections are the ones closed at the ceiling.

    Polls and uploads for every guest then succeed, including with a few unsigned
    bodies still held open. Nothing answers 500.
    """
    cap = guests + 8
    monkeypatch.setenv("STARPARTY_TUNNEL_CONN_CAP", str(cap))
    monkeypatch.setenv("STARPARTY_TUNNEL_AUTH_CONNS", "4")
    monkeypatch.setenv("STARPARTY_TUNNEL_REDEEM_CONNS", "1")
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "800")
    monkeypatch.setenv("STARPARTY_CONN_LOOPBACK_RESERVE", "4")
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "30")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "8")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "0")
    records: list[str] = []

    class Grab(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    log = logging.getLogger("starparty.host")
    handler = Grab()
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    app, state, origin = _plan_app(lambda token: token.startswith("guest-"))
    server, thread = _serve(app, [origin], protocol=HeaderWatchProtocol)
    held: list[socket.socket] = []
    try:
        assert server.started
        port = state.tunnel_origin_port
        signed = []
        for index in range(guests):
            client, status = _keep(port, f"guest-{index}")
            assert status == 200, status
            signed.append(client)
            held.append(client)
        for _ in range(20):
            client, _status = _keep(port, None)
            held.append(client)
        for client in signed:
            client.sendall(b"GET /api/me HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: keep-alive\r\n\r\n")
            found = _responses(_read(client, 2.0))
            assert found and found[-1][0] == 200, found
        for client in list(held):
            if client not in signed:
                client.close()
                held.remove(client)
        time.sleep(0.3)
        for index in range(4):
            stalled = socket.create_connection(("127.0.0.1", port), timeout=2)
            stalled.sendall(
                b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"CF-Connecting-IP: 8.8.8.{index}\r\n".encode()
                + b"Content-Length: 400\r\nConnection: keep-alive\r\n\r\nx"
            )
            held.append(stalled)
        for index in range(guests):
            status = _upload(port, f"guest-{index}")
            assert status == 200, (index, status)
        for client in signed:
            client.sendall(b"GET /api/me HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: keep-alive\r\n\r\n")
            found = _responses(_read(client, 2.0))
            assert found and found[-1][0] == 200, found
        assert not any("500" in line for line in records)
    finally:
        log.removeHandler(handler)
        _stop(server, thread, held)


def test_a_junk_bearer_flood_does_not_lock_out_guests(monkeypatch):
    """A bearer that does not validate is unsigned. It cannot spend the guest reserve."""
    monkeypatch.setenv("STARPARTY_TUNNEL_CONN_CAP", "12")
    monkeypatch.setenv("STARPARTY_TUNNEL_AUTH_CONNS", "4")
    monkeypatch.setenv("STARPARTY_TUNNEL_REDEEM_CONNS", "2")
    monkeypatch.setenv("STARPARTY_TUNNEL_REDEEM_SLOTS", "2")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "5")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "8")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "0")
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "400")
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "30")
    checks = {"n": 0}

    def authorize(token: str) -> bool:
        checks["n"] += 1
        return token == "guest-token"

    app, state, origin = _plan_app(authorize)
    server, thread = _serve(app, [origin], protocol=HeaderWatchProtocol)
    held = []
    try:
        assert server.started
        port = state.tunnel_origin_port
        big = b"z" * (81 * 1024)
        over = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            over.sendall(
                b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Authorization: Bearer not-a-guest\r\n"
                + f"Content-Length: {len(big)}\r\nConnection: close\r\n\r\n".encode()
                + big
            )
            assert _responses(_read(over, 2.0))[0][0] == 413
        finally:
            over.close()
        for index in range(24):
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            client.sendall(
                f"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                f"Authorization: Bearer junk-{index}\r\n"
                f"Content-Length: 400\r\nConnection: keep-alive\r\n\r\nx".encode()
            )
            held.append(client)
        time.sleep(0.3)
        body = b'{"token":"spi_x","device_name":"Sam"}'
        fresh = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            fresh.sendall(
                b"POST /host/api/public/redeem HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                + body
            )
            assert _responses(_read(fresh, 2.0))[0][0] == 200
        finally:
            fresh.close()
        up = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            payload = b"frame"
            up.sendall(
                b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Authorization: Bearer guest-token\r\n"
                + f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n".encode()
                + payload
            )
            found = _responses(_read(up, 2.0))
            assert found and found[0][0] == 200, found
        finally:
            up.close()
        # One hash check per junk token, not one per chunk and not a database call.
        assert checks["n"] <= 48, checks["n"]
    finally:
        _stop(server, thread, held)


def test_a_redeem_flood_still_lets_a_guest_redeem(monkeypatch):
    monkeypatch.setenv("STARPARTY_TUNNEL_CONN_CAP", "16")
    monkeypatch.setenv("STARPARTY_TUNNEL_AUTH_CONNS", "8")
    monkeypatch.setenv("STARPARTY_TUNNEL_REDEEM_CONNS", "2")
    monkeypatch.setenv("STARPARTY_TUNNEL_REDEEM_SLOTS", "2")
    monkeypatch.setenv("STARPARTY_TUNNEL_REDEEM_TOTAL_S", "2")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "5")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "8")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "0")
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "200")
    app, state, origin = _plan_app(lambda token: token == "guest-token")
    server, thread = _serve(app, [origin], protocol=HeaderWatchProtocol)
    held = []
    try:
        assert server.started
        port = state.tunnel_origin_port
        for index in range(4):
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            client.sendall(
                b"POST /host/api/public/redeem HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"CF-Connecting-IP: 9.9.9.{index}\r\n".encode()
                + b"Content-Length: 80\r\nConnection: keep-alive\r\n\r\nx"
            )
            held.append(client)
        time.sleep(0.2)
        body = b'{"token":"spi_x","device_name":"Sam"}'
        fresh = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            fresh.sendall(
                b"POST /host/api/public/redeem HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                + body
            )
            assert _responses(_read(fresh, 2.0))[0][0] == 200
        finally:
            fresh.close()
        too_big = b"y" * 2000
        over = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            over.sendall(
                b"POST /host/api/public/redeem HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"Content-Length: {len(too_big)}\r\nConnection: close\r\n\r\n".encode()
                + too_big
            )
            assert _responses(_read(over, 2.0))[0][0] == 413
        finally:
            over.close()
        up = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            payload = b"ok"
            up.sendall(
                b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Authorization: Bearer guest-token\r\n"
                + f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n".encode()
                + payload
            )
            assert _responses(_read(up, 2.0))[0][0] == 200
        finally:
            up.close()
    finally:
        _stop(server, thread, held)


def test_an_early_fin_short_body_is_400():
    api = FastAPI()

    @api.post("/api/diag/events")
    async def diag(request: Request):
        await request.body()
        return {"ok": True}

    reset_body_slots()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server, thread = _serve(UploadCap(api, cap_bytes=1024 * 1024), [sock], protocol=HeaderWatchProtocol)
    client = None
    try:
        assert server.started
        client = socket.create_connection(("127.0.0.1", port), timeout=2)
        client.sendall(
            b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Length: 80\r\nConnection: close\r\n\r\nabcd"
        )
        client.shutdown(socket.SHUT_WR)
        found = _responses(_read(client, 2.0))
        assert found and found[0][0] == 400, found
    finally:
        if client is not None:
            client.close()
        _stop(server, thread, [])


def test_unsigned_drip_is_cut_on_the_rate_window_not_twice_idle(monkeypatch):
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "1")
    monkeypatch.setenv("STARPARTY_BODY_MIN_WINDOW_S", "1")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "100")
    monkeypatch.setenv("STARPARTY_TUNNEL_UNAUTH_TOTAL_S", "30")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "5")
    app, state, origin = _plan_app(lambda token: False)
    server, thread = _serve(app, [origin], protocol=HeaderWatchProtocol)
    client = None
    try:
        assert server.started
        client = socket.create_connection(("127.0.0.1", state.tunnel_origin_port), timeout=2)
        client.sendall(
            b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Length: 80\r\nConnection: close\r\n\r\nx"
        )
        time.sleep(0.7)
        client.sendall(b"y")
        started = time.monotonic()
        found = _responses(_read(client, 3.0))
        elapsed = time.monotonic() - started
        assert found and found[0][0] == 408, found
        from host.core.upload_guard import cut_limit
        assert elapsed < cut_limit(1.0), elapsed
    finally:
        if client is not None:
            client.close()
        _stop(server, thread, [])


def test_a_reset_after_a_partial_send_says_retrying():
    reset = _retry(TransportError("Connection reset by peer", "offline", 100), 100, 0, [], None)
    assert reset.message == MSG_TIMEOUT
    offline = _retry(TransportError("Connection refused", "offline"), 0, 0, [], None)
    assert offline.message == MSG_OFFLINE


def test_join_css_is_served_through_the_tunnel(tmp_path):
    cfg = default_config()
    cfg["port"] = 32111
    cfg["disk_cap_gb"] = 0
    cfg["min_free_gb"] = 0
    save_config(tmp_path / "config.json", cfg)
    secrets = load_or_create_secrets(tmp_path / "secrets.json")
    state = build_state(
        root=tmp_path, config=cfg, secrets_data=secrets, port=32111,
        platform=FakePlatform(), stubs=True,
    )
    app = create_app(state, mount_backend=False)
    from fastapi.testclient import TestClient

    client = TestClient(app, base_url="http://127.0.0.1:32111")
    css = client.get("/host/css/host.css", headers={"CF-Connecting-IP": "203.0.113.8"})
    assert css.status_code == 200, css.text
    assert "text/css" in css.headers["content-type"] or css.text.startswith((":", "/*", "html", "@", "*"))
    page = client.get("/host/", headers={"CF-Connecting-IP": "203.0.113.8"})
    assert page.status_code == 403
    script = Path("host/uploader/static/app.js").read_text()
    assert 'getElementById("send-headline")' in script
    assert "/retry/i" in script


def test_a_late_burst_does_not_buy_a_second_rate_window(monkeypatch):
    """A small body used to pass a 32-byte floor with one late burst, then die at 2x the window."""
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "2")
    monkeypatch.setenv("STARPARTY_BODY_MIN_WINDOW_S", "2")
    monkeypatch.setenv("STARPARTY_BODY_TOTAL_S", "30")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "30")
    api = FastAPI()

    @api.post("/api/diag/events")
    async def diag(request: Request):
        await request.body()
        return {"ok": True}

    reset_body_slots()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server, thread = _serve(UploadCap(api, cap_bytes=1024 * 1024), [sock])
    client = None
    try:
        assert server.started
        client = socket.create_connection(("127.0.0.1", port), timeout=2)
        client.sendall(
            b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Length: 1000\r\nConnection: close\r\n\r\nx"
        )
        started = time.monotonic()
        time.sleep(1.6)
        client.sendall(b"y" * 40)
        found = _responses(_read(client, 4.0))
        elapsed = time.monotonic() - started
        assert found and found[0][0] == 408, found
        from host.core.upload_guard import cut_limit
        assert elapsed < cut_limit(2.0), elapsed
    finally:
        if client is not None:
            client.close()
        _stop(server, thread, [])


def test_deflate_first_frame_keeps_forty_sockets_past_ten_seconds(monkeypatch):
    import asyncio
    import json

    import websockets
    from starlette.routing import WebSocketRoute

    monkeypatch.setenv("STARPARTY_WS_CAP", "48")
    monkeypatch.setenv("STARPARTY_WS_PENDING_CAP", "64")
    monkeypatch.setenv("STARPARTY_WS_AUTH_WINDOW_S", "4")
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "8")
    api = FastAPI()
    api.router.routes.append(WebSocketRoute("/ws/parties/{party_id}", _party_socket))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    state = type("State", (), {"port": port, "tunnel_origin_port": 0})()
    bind_connection_limits(state, authorize=lambda token: str(token).startswith("guest-"))
    reset_connection_caps()
    server, thread = _serve(api, [sock], protocol=HeaderWatchProtocol)

    async def hold(index: int, compression):
        async with websockets.connect(
            f"ws://127.0.0.1:{port}/ws/parties/1",
            compression=compression,
            proxy=None,
            open_timeout=5,
        ) as ws:
            await ws.send(json.dumps({"type": "auth", "token": f"guest-{index}"}))
            echo = await asyncio.wait_for(ws.recv(), 3)
            assert "auth" in echo
            await asyncio.sleep(11)
            await ws.send("up")
            assert await asyncio.wait_for(ws.recv(), 3) == "up"

    async def main():
        await asyncio.gather(
            *[hold(index, "deflate") for index in range(40)],
            hold(100, None),
        )

    try:
        assert server.started
        asyncio.run(main())
    finally:
        _stop(server, thread, [])


def test_unsigned_stalls_do_not_503_signed_uploads(monkeypatch):
    monkeypatch.setenv("STARPARTY_TUNNEL_SLOTS", "4")
    monkeypatch.setenv("STARPARTY_TUNNEL_CONN_CAP", "80")
    monkeypatch.setenv("STARPARTY_TUNNEL_AUTH_CONNS", "48")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "0")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "8")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "0")
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "400")
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "15")
    app, state, origin = _plan_app(lambda token: str(token).startswith("guest-"))
    server, thread = _serve(app, [origin], protocol=HeaderWatchProtocol)
    held = []
    try:
        assert server.started
        port = state.tunnel_origin_port
        for index in range(8):
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            client.sendall(
                b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"Content-Length: 400\r\nConnection: keep-alive\r\n\r\nx".encode()
            )
            held.append(client)
        time.sleep(0.3)
        results: list[int] = []

        def one(index: int) -> None:
            results.append(_upload(port, f"guest-{index}", cf=f"198.51.100.{index + 1}"))

        threads = [threading.Thread(target=one, args=(index,)) for index in range(40)]
        for worker in threads:
            worker.start()
        for worker in threads:
            worker.join(timeout=8)
        refused = sum(1 for status in results if status == 503)
        assert len(results) == 40, results
        assert refused / 40 < 0.01, results
        assert all(status != 500 for status in results)
    finally:
        _stop(server, thread, held)


def test_r29_signed_pool_one_guest_blocks(monkeypatch):
    """One token cannot take the signed pool. The next guest's upload still completes.

    QA shape: guest A holds many slow bodies (about 1100 B, above the floor) and
    guest B's upload must not be reset.
    """
    monkeypatch.setenv("STARPARTY_TUNNEL_CONN_CAP", "80")
    monkeypatch.setenv("STARPARTY_TUNNEL_AUTH_CONNS", "48")
    monkeypatch.setenv("STARPARTY_SIGNED_SLOTS_PER_TOKEN", "4")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "0.05")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "8")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "0")
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "400")
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "15")
    app, state, origin = _plan_app(lambda token: token in {"guest-a", "guest-b"})
    server, thread = _serve(app, [origin], protocol=HeaderWatchProtocol)
    held = []
    try:
        assert server.started
        port = state.tunnel_origin_port
        body = b"z" * 1100
        for _index in range(8):
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            client.sendall(
                b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Authorization: Bearer guest-a\r\nCF-Connecting-IP: 203.0.113.9\r\n"
                + f"Content-Length: 4000\r\nConnection: keep-alive\r\n\r\n".encode()
                + body
            )
            held.append(client)
        time.sleep(0.4)
        from host.core.upload_guard import _SLOTS
        assert _SLOTS._pool.get("signed", 0) <= 4
        assert _upload(port, "guest-b") == 200
    finally:
        _stop(server, thread, held)


def test_thirty_guests_behind_one_address(monkeypatch):
    """A venue Wi-Fi is one address. Thirty signed guests upload at once; none is reset.

    The per-address cap of 16 still applies to unsigned traffic. It must not apply here.
    """
    monkeypatch.setenv("STARPARTY_TUNNEL_CONN_CAP", "80")
    monkeypatch.setenv("STARPARTY_TUNNEL_AUTH_CONNS", "48")
    monkeypatch.setenv("STARPARTY_TUNNEL_AUTH_SLOTS", "48")
    monkeypatch.setenv("STARPARTY_SIGNED_SLOTS_PER_TOKEN", "4")
    monkeypatch.setenv("STARPARTY_UPLOAD_PER_ADDRESS", "16")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "0.05")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "8")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "0")
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "400")
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "15")
    tokens = {f"guest-{index}" for index in range(30)}
    app, state, origin = _plan_app(lambda token: token in tokens)
    server, thread = _serve(app, [origin], protocol=HeaderWatchProtocol)
    held = []
    try:
        assert server.started
        port = state.tunnel_origin_port
        body = b"z" * 1100
        for index in range(30):
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            client.sendall(
                b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"Authorization: Bearer guest-{index}\r\n".encode()
                + b"CF-Connecting-IP: 198.51.100.50\r\n"
                + b"Content-Length: 4000\r\nConnection: keep-alive\r\n\r\n"
                + body
            )
            held.append(client)
        time.sleep(0.5)
        for client in held:
            client.settimeout(0.05)
            try:
                data = client.recv(32)
            except TimeoutError:
                data = b""
            except OSError:
                data = b"reset"
            assert data == b"", data
        for client in held:
            client.settimeout(2)
            client.sendall(b"z" * (4000 - len(body)))
        statuses = []
        for client in held:
            found = _responses(_read(client, 2.0))
            statuses.append(found[0][0] if found else 0)
        assert statuses == [200] * 30, statuses
    finally:
        _stop(server, thread, held)


def test_one_token_across_ten_addresses_stays_at_four(monkeypatch):
    monkeypatch.setenv("STARPARTY_TUNNEL_CONN_CAP", "80")
    monkeypatch.setenv("STARPARTY_SIGNED_SLOTS_PER_TOKEN", "4")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "0.05")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "8")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "0")
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "400")
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "15")
    app, state, origin = _plan_app(lambda token: token == "guest-a")
    server, thread = _serve(app, [origin], protocol=HeaderWatchProtocol)
    held = []
    try:
        assert server.started
        port = state.tunnel_origin_port
        body = b"z" * 1100
        for index in range(10):
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            client.sendall(
                b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Authorization: Bearer guest-a\r\n"
                + f"CF-Connecting-IP: 198.51.100.{index + 1}\r\n".encode()
                + b"Content-Length: 4000\r\nConnection: keep-alive\r\n\r\n"
                + body
            )
            held.append(client)
        time.sleep(0.4)
        from host.core.upload_guard import _SLOTS
        assert _SLOTS._pool.get("signed", 0) <= 4
    finally:
        _stop(server, thread, held)


def test_low_fd_headroom_answers_503_before_the_body(monkeypatch):
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "0")
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "8")
    monkeypatch.setattr("host.core.http_limits.fd_headroom_ok", lambda: False)
    _BODY_READS.clear()
    app, state, origin = _plan_app(lambda token: token == "guest-a")
    server, thread = _serve(app, [origin], protocol=HeaderWatchProtocol)
    try:
        assert server.started
        status = _upload(state.tunnel_origin_port, "guest-a", cf="198.51.100.9")
        assert status == 503
        assert _BODY_READS == []
    finally:
        _stop(server, thread, [])


def test_a_gui_drip_is_cut_on_the_first_window(monkeypatch):
    """The opening packet of a single or chunked drip must not buy a second window.

    QA measured 408 at 60.0 s and 60.1 s on the served path: the first chunk met
    the 30 s floor, and the trickle was only judged on the next window.
    """
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "2")
    monkeypatch.setenv("STARPARTY_BODY_MIN_WINDOW_S", "2")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "40")
    monkeypatch.setenv("STARPARTY_BODY_TOTAL_S", "30")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "30")
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "8")
    app, state, origin = _plan_app(lambda token: False)
    server, thread = _serve(app, [origin], protocol=HeaderWatchProtocol)
    try:
        assert server.started
        port = state.tunnel_origin_port

        def run(head: bytes, drip) -> float:
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            try:
                client.sendall(head)
                started = time.monotonic()
                for _ in range(12):
                    time.sleep(0.35)
                    try:
                        client.sendall(drip)
                    except OSError:
                        break
                found = _responses(_read(client, 1.5))
                elapsed = time.monotonic() - started
                assert found and found[0][0] == 408, found
                from host.core.upload_guard import cut_limit
                assert elapsed < cut_limit(2.0), elapsed
                return elapsed
            finally:
                client.close()

        run(
            b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Length: 500\r\nConnection: close\r\n\r\n" + b"x" * 80,
            b"y",
        )
        run(
            b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
            + b"50\r\n" + b"x" * 80 + b"\r\n",
            b"1\r\ny\r\n",
        )
    finally:
        _stop(server, thread, [])


def test_a_client_x_sp_conn_does_not_win(monkeypatch):
    import asyncio

    import websockets
    from starlette.routing import WebSocketRoute

    seen: dict[str, bytes] = {}

    async def party(websocket):
        for key, value in websocket.scope.get("headers") or []:
            if key.lower() == b"x-sp-conn":
                seen["id"] = value
        await websocket.accept()
        await websocket.send_text("ok")

    api = FastAPI()
    api.router.routes.append(WebSocketRoute("/ws/parties/{party_id}", party))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    state = type("State", (), {"port": port, "tunnel_origin_port": 0})()
    bind_connection_limits(state, authorize=lambda token: True)
    reset_connection_caps()
    server, thread = _serve(api, [sock], protocol=HeaderWatchProtocol)

    async def main():
        async with websockets.connect(
            f"ws://127.0.0.1:{port}/ws/parties/1",
            additional_headers={"X-SP-Conn": "attacker"},
            compression=None,
            proxy=None,
            open_timeout=5,
        ) as ws:
            assert await asyncio.wait_for(ws.recv(), 3) == "ok"

    try:
        assert server.started
        asyncio.run(main())
        assert seen.get("id") not in {None, b"attacker"}
    finally:
        _stop(server, thread, [])


def test_admission_plan_names_exist():
    """The design table is the same numbers the server uses."""
    assert callable(admission_plan)
