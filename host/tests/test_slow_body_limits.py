"""Connection caps and body timers after the slow-body regressions.

Each test also covers the failure the fix could introduce: a host page reset,
an idle timer that cuts a flowing upload, a half body left unanswered, a host
pool filled from the LAN, a keep-alive header that never times out, and an
upload that 503s the moment its address is full.
"""

from __future__ import annotations

import socket
import threading
import time

import uvicorn
from fastapi import FastAPI, Request

from host.core.http_limits import HeaderWatchProtocol, bind_connection_limits, reset_connection_caps
from host.core.upload_guard import UploadCap, reset_body_slots


def _responses(blob: bytes) -> list[tuple[int, bytes]]:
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


def _read(client: socket.socket, seconds: float) -> bytes:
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
        if b"\r\n\r\n" in data and _responses(data):
            head, _, tail = data.partition(b"\r\n\r\n")
            length = 0
            for line in head.split(b"\r\n")[1:]:
                if line.lower().startswith(b"content-length:"):
                    length = int(line.split(b":", 1)[1].strip())
            if len(tail) >= length:
                break
    return data


def _serve(app, sockets, *, protocol=None):
    kwargs = {"log_level": "error", "access_log": False}
    if protocol is not None:
        kwargs["http"] = protocol
    server = uvicorn.Server(uvicorn.Config(app, **kwargs))
    thread = threading.Thread(target=lambda: server.run(sockets=sockets), daemon=True)
    thread.start()
    deadline = time.time() + 5
    while time.time() < deadline and not server.started:
        time.sleep(0.02)
    return server, thread


def _stall(port: int, path: str, declared: int, headers: str = "") -> socket.socket:
    raw = (
        f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: {declared}\r\n"
        f"Connection: keep-alive\r\n{headers}\r\n"
    ).encode()
    client = socket.create_connection(("127.0.0.1", port), timeout=2)
    client.sendall(raw)
    return client


def test_many_tunnel_connections_do_not_reset_the_host_page(monkeypatch):
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "8")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "0.2")
    monkeypatch.setenv("STARPARTY_CONN_PER_ADDRESS", "32")

    class State:
        port = 0
        tunnel_origin_port = 0

    state = State()
    api = FastAPI()

    @api.get("/host/")
    def page():
        return {"page": True}

    @api.post("/host/api/session")
    async def session(request: Request):
        await request.body()
        return {"ok": True}

    @api.get("/host/api/status")
    def status():
        return {"ok": True}

    @api.post("/host/api/invites")
    async def invites(request: Request):
        await request.body()
        return {"ok": True}

    @api.post("/host/api/network/tunnel")
    async def tunnel(request: Request):
        await request.body()
        return {"ok": True}

    @api.get("/api/me")
    def me():
        return {"ok": True}

    @api.post("/api/diag/events")
    async def diag(request: Request):
        await request.body()
        return {"ok": True}

    host_sock = socket.socket()
    origin_sock = socket.socket()
    host_sock.bind(("127.0.0.1", 0))
    origin_sock.bind(("127.0.0.1", 0))
    state.port = host_sock.getsockname()[1]
    state.tunnel_origin_port = origin_sock.getsockname()[1]
    bind_connection_limits(state)
    reset_connection_caps()
    reset_body_slots()
    app = UploadCap(
        api, cap_bytes=1024 * 1024,
        tunnel_port=lambda: state.tunnel_origin_port, host_port=lambda: state.port,
    )
    server, thread = _serve(app, [host_sock, origin_sock], protocol=HeaderWatchProtocol)
    held = []
    try:
        assert server.started
        for index in range(40):
            held.append(_stall(
                state.tunnel_origin_port, "/api/diag/events", 2000,
                headers=f"CF-Connecting-IP: 8.8.{index // 8}.{(index % 8) + 1}\r\n",
            ))
        time.sleep(0.45)

        def call(port, raw: bytes) -> int:
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            try:
                client.sendall(raw)
                data = _read(client, 2.0)
                found = _responses(data)
                assert found, data[:160]
                return found[0][0]
            finally:
                client.close()

        assert call(state.port, b"GET /host/ HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n") == 200
        assert call(state.port, (
            b"POST /host/api/session HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 2\r\n"
            b"Connection: close\r\n\r\n{}"
        )) == 200
        assert call(state.port, (
            b"GET /host/api/status HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Authorization: Bearer host-key\r\nConnection: close\r\n\r\n"
        )) == 200
        assert call(state.port, (
            b"POST /host/api/invites HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 2\r\n"
            b"Authorization: Bearer host-key\r\nConnection: close\r\n\r\n{}"
        )) == 200
        assert call(state.port, (
            b"POST /host/api/network/tunnel HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 2\r\n"
            b"Authorization: Bearer host-key\r\nConnection: close\r\n\r\n{}"
        )) == 200
        assert call(state.tunnel_origin_port, (
            b"GET /api/me HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"CF-Connecting-IP: 1.1.1.1\r\nConnection: close\r\n\r\n"
        )) == 200
    finally:
        for client in held:
            client.close()
        server.should_exit = True
        thread.join(timeout=3)
        reset_connection_caps()
        bind_connection_limits(None)
        reset_body_slots()


def test_partial_headers_on_the_tunnel_origin_still_close(monkeypatch):
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "0.4")

    class State:
        port = 1
        tunnel_origin_port = 0

    state = State()
    api = FastAPI()

    @api.get("/api/me")
    def me():
        return {"ok": True}

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    state.tunnel_origin_port = sock.getsockname()[1]
    bind_connection_limits(state)
    reset_connection_caps()
    server, thread = _serve(api, [sock], protocol=HeaderWatchProtocol)
    try:
        assert server.started
        client = socket.create_connection(("127.0.0.1", state.tunnel_origin_port), timeout=2)
        try:
            client.sendall(b"GET /api/me HTTP/1.1\r\nHost: 127.0.0.1\r\n")
            started = time.monotonic()
            client.settimeout(2)
            try:
                data = client.recv(1024)
            except socket.timeout:
                data = b"still-open"
            assert data == b""
            assert time.monotonic() - started < 1.2
        finally:
            client.close()
    finally:
        server.should_exit = True
        thread.join(timeout=3)
        reset_connection_caps()
        bind_connection_limits(None)


def test_a_half_sent_body_is_400_on_a_real_socket(monkeypatch):
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "0.4")
    monkeypatch.setenv("STARPARTY_BODY_TOTAL_S", "30")
    api = FastAPI()

    @api.post("/host/api/public/redeem")
    async def redeem(request: Request):
        await request.body()
        return {"ok": True}

    reset_body_slots()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server, thread = _serve(UploadCap(api), [sock])
    try:
        assert server.started
        client = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            client.sendall(
                b"POST /host/api/public/redeem HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: 40\r\nConnection: close\r\n\r\n"
                b'{"token":'
            )
            started = time.monotonic()
            data = _read(client, 2.0)
            assert time.monotonic() - started < 1.5
            found = _responses(data)
            assert found and found[0][0] == 400
            assert b"connection: close" in data.split(b"\r\n\r\n", 1)[0].lower()
        finally:
            client.close()
    finally:
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()


def test_a_trickle_is_cut_only_by_the_total_cap(monkeypatch):
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "3")
    monkeypatch.setenv("STARPARTY_BODY_TOTAL_S", "1.2")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "5")
    api = FastAPI()

    @api.post("/host/api/public/redeem")
    async def redeem(request: Request):
        await request.body()
        return {"ok": True}

    reset_body_slots()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server, thread = _serve(UploadCap(api), [sock])
    try:
        assert server.started
        client = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            client.sendall(
                b"POST /host/api/public/redeem HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: 20\r\nConnection: close\r\n\r\n"
            )
            started = time.monotonic()
            for _ in range(8):
                time.sleep(0.25)
                try:
                    client.sendall(b"x")
                except OSError:
                    break
            data = _read(client, 2.0)
            assert _responses(data)[0][0] == 400
            assert time.monotonic() - started < 2.5
        finally:
            client.close()
    finally:
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()


def test_silence_is_cut_by_the_idle_timer(monkeypatch):
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "0.4")
    monkeypatch.setenv("STARPARTY_BODY_TOTAL_S", "30")
    api = FastAPI()

    @api.post("/host/api/public/redeem")
    async def redeem(request: Request):
        await request.body()
        return {"ok": True}

    reset_body_slots()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server, thread = _serve(UploadCap(api), [sock])
    try:
        assert server.started
        client = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            client.sendall(
                b"POST /host/api/public/redeem HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: 40\r\nConnection: close\r\n\r\n"
            )
            started = time.monotonic()
            data = _read(client, 2.0)
            assert _responses(data)[0][0] == 400
            assert time.monotonic() - started < 1.2
        finally:
            client.close()
    finally:
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()


def test_a_slow_local_host_post_returns_200(monkeypatch):
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "5")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "0.3")
    api = FastAPI()

    @api.post("/host/api/session")
    async def session(request: Request):
        await request.body()
        return {"ok": True}

    reset_body_slots()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server, thread = _serve(UploadCap(api, host_port=port), [sock])
    try:
        assert server.started
        client = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            client.sendall(
                b"POST /host/api/session HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: 2\r\nConnection: close\r\n\r\n"
            )
            time.sleep(1.5)
            client.sendall(b"{}")
            assert _responses(_read(client, 2.0))[0][0] == 200
        finally:
            client.close()
    finally:
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()


def test_twelve_slow_uploads_from_one_address_all_succeed(monkeypatch):
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "5")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "0.2")
    api = FastAPI()

    @api.put("/api/stacks/abc/subs/stream/tok")
    async def put_stream(request: Request):
        await request.body()
        return {"ok": True}

    reset_body_slots()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server, thread = _serve(UploadCap(api, cap_bytes=8 * 1024 * 1024), [sock])
    clients = []
    try:
        assert server.started
        for _ in range(12):
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            client.sendall(
                b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: 4\r\nConnection: close\r\n\r\n"
            )
            clients.append(client)
        time.sleep(0.5)
        for client in clients:
            client.sendall(b"data")
        codes = []
        for client in clients:
            found = _responses(_read(client, 3.0))
            assert found, "upload produced no status"
            codes.append(found[0][0])
        assert codes == [200] * 12
    finally:
        for client in clients:
            client.close()
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()


def test_an_upload_waits_for_a_slot_instead_of_failing_at_once(monkeypatch):
    monkeypatch.setenv("STARPARTY_UPLOAD_PER_ADDRESS", "1")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "0.1")
    monkeypatch.setenv("STARPARTY_SLOT_WAIT_S", "2")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "5")
    api = FastAPI()

    @api.put("/api/stacks/abc/subs/stream/tok")
    async def put_stream(request: Request):
        await request.body()
        return {"ok": True}

    reset_body_slots()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server, thread = _serve(UploadCap(api, cap_bytes=1024 * 1024), [sock])
    first = second = None
    try:
        assert server.started
        first = socket.create_connection(("127.0.0.1", port), timeout=2)
        first.sendall(
            b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Length: 4\r\nConnection: close\r\n\r\n"
        )
        time.sleep(0.3)
        second = socket.create_connection(("127.0.0.1", port), timeout=2)
        second.sendall(
            b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Length: 4\r\nConnection: close\r\n\r\n"
        )
        time.sleep(0.2)
        first.sendall(b"data")
        assert _responses(_read(first, 2.0))[0][0] == 200
        second.sendall(b"data")
        assert _responses(_read(second, 2.0))[0][0] == 200
    finally:
        for client in (first, second):
            if client is not None:
                client.close()
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()


def test_loopback_me_survives_a_crowd_of_partial_headers(monkeypatch):
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "6")
    monkeypatch.setenv("STARPARTY_CONN_LOOPBACK_RESERVE", "2")
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "5")
    monkeypatch.setenv("STARPARTY_CONN_PER_ADDRESS", "100")

    class State:
        port = 0
        tunnel_origin_port = 1

    state = State()
    api = FastAPI()

    @api.get("/api/me")
    def me():
        return {"ok": True}

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    state.port = sock.getsockname()[1]
    bind_connection_limits(state)
    reset_connection_caps()
    server, thread = _serve(api, [sock], protocol=HeaderWatchProtocol)
    held = []
    try:
        assert server.started
        for _ in range(12):
            client = socket.create_connection(("127.0.0.1", state.port), timeout=2)
            try:
                client.sendall(b"GET /api/me HTTP/1.1\r\nHost: x\r\n")
            except OSError:
                pass
            held.append(client)
        time.sleep(0.2)
        started = time.monotonic()
        guest = socket.create_connection(("127.0.0.1", state.port), timeout=2)
        try:
            guest.sendall(b"GET /api/me HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            page = _read(guest, 1.0)
            assert time.monotonic() - started < 1.0
            assert _responses(page)[0][0] == 200
        finally:
            guest.close()
    finally:
        for client in held:
            try:
                client.close()
            except OSError:
                pass
        server.should_exit = True
        thread.join(timeout=3)
        reset_connection_caps()
        bind_connection_limits(None)


def test_a_partial_second_head_on_keep_alive_closes(monkeypatch):
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "0.4")
    api = FastAPI()

    @api.get("/api/me")
    def me():
        return {"ok": True}

    reset_connection_caps()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server, thread = _serve(api, [sock], protocol=HeaderWatchProtocol)
    try:
        assert server.started
        client = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            client.sendall(b"GET /api/me HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: keep-alive\r\n\r\n")
            assert _responses(_read(client, 2.0))[0][0] == 200
            client.sendall(b"GET /api/me HTTP/1.1\r\nHo")
            started = time.monotonic()
            client.settimeout(2)
            try:
                data = client.recv(1024)
            except socket.timeout:
                data = b"still-open"
            assert data == b""
            assert time.monotonic() - started < 1.2
        finally:
            client.close()
    finally:
        server.should_exit = True
        thread.join(timeout=3)
        reset_connection_caps()


def test_six_megabytes_at_150_kib_per_second_is_not_cut(monkeypatch):
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "2")
    api = FastAPI()

    @api.put("/api/stacks/abc/subs/stream/tok")
    async def put_stream(request: Request):
        body = await request.body()
        return {"n": len(body)}

    reset_body_slots()
    total = 6 * 1024 * 1024
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server, thread = _serve(UploadCap(api, cap_bytes=8 * 1024 * 1024), [sock])
    try:
        assert server.started
        client = socket.create_connection(("127.0.0.1", port), timeout=5)
        try:
            client.sendall((
                "PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                f"Content-Length: {total}\r\nConnection: close\r\n\r\n"
            ).encode())
            chunk = 32 * 1024
            sent = 0
            pause = chunk / (150 * 1024)
            while sent < total:
                piece = min(chunk, total - sent)
                client.sendall(b"x" * piece)
                sent += piece
                time.sleep(pause)
            found = _responses(_read(client, 10.0))
            assert found and found[0][0] == 200, found
        finally:
            client.close()
    finally:
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()
