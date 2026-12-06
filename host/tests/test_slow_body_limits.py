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


def test_a_half_sent_body_is_408_on_a_real_socket(monkeypatch):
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
            data = _read(client, 4.0)
            from host.core.upload_guard import cut_limit
            assert time.monotonic() - started < cut_limit(0.4)
            found = _responses(data)
            assert found and found[0][0] == 408
            assert b"The upload was too slow. It will retry." in found[0][1]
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
            assert _responses(data)[0][0] == 408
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
            assert _responses(data)[0][0] == 408
            assert b"too slow" in _responses(data)[0][1].lower()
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
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "12")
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


def test_a_live_body_keeps_its_slot_and_an_abandoned_one_does_not(monkeypatch):
    """Reclaim must not free a slot that is still receiving. A quiet one still goes."""
    monkeypatch.setenv("STARPARTY_LAN_SLOTS", "1")
    monkeypatch.setenv("STARPARTY_BODY_PER_ADDRESS", "8")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "0.15")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "0.45")
    monkeypatch.setenv("STARPARTY_SLOT_MARGIN_S", "0.1")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "0")
    monkeypatch.setenv("STARPARTY_BODY_TOTAL_S", "8")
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
    first = None
    try:
        assert server.started
        first = socket.create_connection(("127.0.0.1", port), timeout=2)
        first.sendall(
            b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Length: 80\r\nConnection: close\r\n\r\n"
        )

        def drip() -> None:
            for _ in range(12):
                try:
                    first.sendall(b"x")
                except OSError:
                    return
                time.sleep(0.2)

        threading.Thread(target=drip, daemon=True).start()
        time.sleep(0.9)
        second = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            second.sendall(
                b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: 2\r\nConnection: close\r\n\r\n"
            )
            time.sleep(0.35)
            assert _responses(_read(second, 1.5))[0][0] == 503
        finally:
            second.close()
        first.close()
        time.sleep(0.8)
        third = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            body = b'{"events":[]}'
            third.sendall(
                b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
            )
            time.sleep(0.35)
            third.sendall(body)
            assert _responses(_read(third, 2.0))[0][0] == 200
        finally:
            third.close()
    finally:
        if first is not None:
            first.close()
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()


def test_a_drip_below_the_minimum_rate_is_cut_and_a_faster_trickle_finishes(monkeypatch):
    """Idle re-arms on each byte. A byte every half second is still too slow.

    A faster trickle, one byte every tenth of a second, is not cut by that rule.
    """
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "3")
    monkeypatch.setenv("STARPARTY_BODY_TOTAL_S", "8")
    monkeypatch.setenv("STARPARTY_BODY_MIN_WINDOW_S", "0.6")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "4")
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
        slow = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            slow.sendall(
                b"POST /host/api/public/redeem HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: 40\r\nConnection: close\r\n\r\n"
            )
            started = time.monotonic()
            for _ in range(6):
                time.sleep(0.5)
                try:
                    slow.sendall(b"x")
                except OSError:
                    break
            assert _responses(_read(slow, 2.0))[0][0] == 408
            assert time.monotonic() - started < 4.0
        finally:
            slow.close()
        fast = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            fast.sendall(
                b"POST /host/api/public/redeem HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: 16\r\nConnection: close\r\n\r\n"
            )
            for _ in range(16):
                time.sleep(0.1)
                fast.sendall(b"y")
            assert _responses(_read(fast, 2.0))[0][0] == 200
        finally:
            fast.close()
    finally:
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()


def test_default_minimum_rate_cuts_a_large_drip_and_spares_a_small_trickle():
    from host.core.upload_guard import _BodyClock

    attack = _BodyClock(200_000)
    attack.bump(1)
    attack.window_started -= 30
    assert attack.expired(time.monotonic()) == "slow"
    small = _BodyClock(180)
    small.bump(120)
    small.window_started -= 30
    assert small.expired(time.monotonic()) is None
    quiet = _BodyClock(180)
    quiet.idle_until = time.monotonic() - 1
    assert quiet.expired(time.monotonic()) == "timeout"
    moving = _BodyClock(6 * 1024 * 1024)
    moving.bump(150 * 1024)
    moving.window_started -= 30
    assert moving.expired(time.monotonic()) is None


def test_temp_files_count_and_a_released_one_frees_the_budget(monkeypatch):
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "4")
    monkeypatch.setenv("STARPARTY_CONN_LOOPBACK_RESERVE", "2")
    from host.core.http_limits import note_spool_fd, release_spool_fd, reset_connection_caps, spool_room

    reset_connection_caps()
    try:
        note_spool_fd()
        note_spool_fd()
        assert spool_room(privileged=False) is False
        assert spool_room(privileged=True) is True
        release_spool_fd()
        assert spool_room(privileged=False) is True
    finally:
        reset_connection_caps()


def test_a_full_temp_budget_is_503_and_the_next_upload_works(monkeypatch):
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "1")
    monkeypatch.setenv("STARPARTY_CONN_LOOPBACK_RESERVE", "0")
    from host.core.http_limits import note_spool_fd, release_spool_fd, reset_connection_caps

    api = FastAPI()

    @api.post("/api/diag/events")
    async def diag(request: Request):
        await request.body()
        return {"ok": True}

    reset_connection_caps()
    reset_body_slots()
    note_spool_fd()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server, thread = _serve(UploadCap(api, cap_bytes=1024 * 1024, host_port=1), [sock])
    try:
        assert server.started
        blocked = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            blocked.sendall(
                b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: 2\r\nConnection: close\r\n\r\n{}"
            )
            assert _responses(_read(blocked, 2.0))[0][0] == 503
        finally:
            blocked.close()
        release_spool_fd()
        again = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            body = b'{"events":[]}'
            again.sendall(
                b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                + body
            )
            assert _responses(_read(again, 2.0))[0][0] == 200
        finally:
            again.close()
    finally:
        server.should_exit = True
        thread.join(timeout=3)
        reset_connection_caps()
        reset_body_slots()


def test_the_oldest_unfinished_connection_is_closed_not_the_one_in_flight(monkeypatch):
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "3")
    monkeypatch.setenv("STARPARTY_CONN_PER_ADDRESS", "8")
    monkeypatch.setenv("STARPARTY_CONN_LOOPBACK_RESERVE", "0")
    from host.core.http_limits import _OPEN, reset_connection_caps

    class _Sock:
        def __init__(self) -> None:
            self.closed = False

        def close(self) -> None:
            self.closed = True

    class _Proto:
        def __init__(self) -> None:
            self.transport = _Sock()

    reset_connection_caps()
    bind_connection_limits(None)
    try:
        oldest, middle, busy = _Proto(), _Proto(), _Proto()
        first = _OPEN.add(oldest, 80, "10.1.1.1")
        second = _OPEN.add(middle, 80, "10.1.1.2")
        third = _OPEN.add(busy, 80, "10.1.1.3")
        assert first is not None and second is not None and third is not None
        first.when -= 30
        second.when -= 10
        third.headed = True
        newer = _Proto()
        assert _OPEN.add(newer, 80, "10.1.1.4") is not None
        assert oldest.transport.closed
        assert not middle.transport.closed
        assert not busy.transport.closed
    finally:
        reset_connection_caps()


def test_tunnel_keepalives_leave_room_for_the_host(monkeypatch):
    """Cloudflared is loopback, but it must not spend the main-port reserve."""
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "4")
    monkeypatch.setenv("STARPARTY_CONN_LOOPBACK_RESERVE", "2")
    monkeypatch.setenv("STARPARTY_TUNNEL_CONN_CAP", "8")
    monkeypatch.setenv("STARPARTY_CONN_PER_ADDRESS", "100")
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "5")

    class State:
        port = 0
        tunnel_origin_port = 0

    state = State()
    api = FastAPI()

    @api.get("/health")
    def health():
        return {"ok": True}

    @api.get("/api/me")
    def me():
        return {"ok": True}

    main = socket.socket()
    main.bind(("127.0.0.1", 0))
    origin = socket.socket()
    origin.bind(("127.0.0.1", 0))
    state.port = main.getsockname()[1]
    state.tunnel_origin_port = origin.getsockname()[1]
    bind_connection_limits(state)
    reset_connection_caps()
    server, thread = _serve(api, [main, origin], protocol=HeaderWatchProtocol)
    held = []
    try:
        assert server.started
        for _ in range(4):
            client = socket.create_connection(("127.0.0.1", state.tunnel_origin_port), timeout=2)
            client.sendall(b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: keep-alive\r\n\r\n")
            assert _responses(_read(client, 2.0))[0][0] == 200
            held.append(client)
        time.sleep(0.1)
        started = time.monotonic()
        guest = socket.create_connection(("127.0.0.1", state.port), timeout=2)
        try:
            guest.sendall(b"GET /api/me HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            page = _read(guest, 2.0)
            assert time.monotonic() - started < 1.0
            assert _responses(page)[0][0] == 200
        finally:
            guest.close()
    finally:
        for client in held:
            client.close()
        server.should_exit = True
        thread.join(timeout=3)
        reset_connection_caps()
        bind_connection_limits(None)


def test_the_hosts_own_address_is_allowed_and_a_phone_is_not():
    import asyncio

    from host.core.upload_guard import UploadCap, client_is_this_computer

    assert client_is_this_computer("192.168.77.10", on_tunnel=False, interfaces={"192.168.77.10"})
    assert client_is_this_computer("::ffff:192.168.77.10", on_tunnel=False, interfaces={"192.168.77.10"})
    assert not client_is_this_computer("10.1.1.8", on_tunnel=False, interfaces={"192.168.77.10"})
    assert not client_is_this_computer("127.0.0.1", on_tunnel=True, interfaces={"192.168.77.10"})

    reads = {"n": 0}

    async def inner(scope, receive, send):
        await receive()
        reads["n"] += 1
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    guard = UploadCap(inner, host_port=80, interfaces={"192.168.77.10"})

    async def call(peer: str):
        scope = {
            "type": "http", "method": "POST", "path": "/host/api/invites",
            "headers": [(b"content-length", b"2"), (b"authorization", b"Bearer host-key")],
            "query_string": b"", "client": (peer, 1), "server": ("192.168.77.10", 80),
        }
        sent = []

        async def receive():
            reads["n"] += 1
            return {"type": "http.request", "body": b"{}", "more_body": False}

        async def send(message):
            sent.append(message)

        before = reads["n"]
        await guard(scope, receive, send)
        return sent, reads["n"] - before

    async def both():
        return await call("192.168.77.10"), await call("10.1.1.8")

    own, phone = asyncio.run(both())
    assert own[0][0]["status"] == 200
    assert own[1] >= 1
    assert phone[0][0]["status"] == 403
    assert phone[1] == 0


def test_tunnel_off_still_reports_off_when_the_origin_close_raises():
    from host.network.manager import NetworkManager

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    class Platform:
        def cloudflared_path(self):
            return None

        def lan_addresses(self):
            return []

    manager = NetworkManager(config={"port": port}, platform=Platform(), port=port)

    def boom() -> None:
        raise TimeoutError("stalled origin connections")

    manager._quiet_origin = boom  # type: ignore[method-assign]
    try:
        info = manager.stop_tunnel()
    finally:
        manager._release_origin_socket()
    assert info.state == "off"


def test_a_slow_cut_is_408_and_the_retry_stacks_once(monkeypatch):
    """Idle and rate cuts are 408, so the client retries. The same bytes stack once.

    A body that actually ends short of Content-Length is still 400. The 408 path
    closes, drops the temp file, and releases the slot before that retry.
    """
    import hashlib
    import os
    import tempfile

    from host.core.http_limits import reset_connection_caps, spool_fd_count
    from host.core.upload_guard import _SLOTS, reset_body_slots
    from host.uploader.stream import _decide

    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "0.35")
    monkeypatch.setenv("STARPARTY_BODY_TOTAL_S", "30")
    monkeypatch.setenv("STARPARTY_BODY_MIN_WINDOW_S", "0.45")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "8")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "5")
    created = []
    real_mkstemp = tempfile.mkstemp

    def tracking(*args, **kwargs):
        found = real_mkstemp(*args, **kwargs)
        created.append(found[1])
        return found

    monkeypatch.setattr(tempfile, "mkstemp", tracking)
    stacked: dict[str, int] = {}
    api = FastAPI()

    @api.put("/api/stacks/abc/subs/stream/tok")
    async def put_stream(request: Request):
        body = await request.body()
        digest = hashlib.sha256(body).hexdigest()
        stacked[digest] = stacked.get(digest, 0) + 1
        return {"ok": True, "duplicate": stacked[digest] > 1, "sha256": digest}

    reset_body_slots()
    reset_connection_caps()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server, thread = _serve(UploadCap(api, cap_bytes=1024 * 1024), [sock])
    frame = b"fits-bytes-for-one-light"
    try:
        assert server.started
        idle = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            idle.sendall(
                b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: 40\r\nConnection: close\r\n\r\n"
                b"fits"
            )
            data = _read(idle, 2.0)
            found = _responses(data)
            assert found and found[0][0] == 408, found
            assert b"too slow" in found[0][1].lower()
            assert b"connection: close" in data.split(b"\r\n\r\n", 1)[0].lower()
        finally:
            idle.close()
        assert stacked == {}
        assert _SLOTS.counts() == {"host": 0, "tunnel": 0, "lan": 0}
        assert spool_fd_count() == 0
        assert created and all(not os.path.exists(path) for path in created)

        slow = _decide(408, {}, {"detail": "The upload was too slow. It will retry."}, len(frame))
        assert slow.kind == "retry"
        rejected = _decide(400, {}, {"detail": "Content-Length does not match the body."}, len(frame))
        assert rejected.kind == "rejected"

        def put_all() -> bytes:
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            try:
                client.sendall(
                    b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                    + f"Content-Length: {len(frame)}\r\nConnection: close\r\n\r\n".encode()
                    + frame
                )
                return _read(client, 2.0)
            finally:
                client.close()

        first = _responses(put_all())
        assert first and first[0][0] == 200, first
        assert b'"duplicate":false' in first[0][1].replace(b" ", b"") or b'"duplicate": false' in first[0][1]
        again = _responses(put_all())
        assert again and again[0][0] == 200, again
        assert list(stacked.values()) == [2]
        assert _SLOTS.counts()["lan"] == 0

        rate = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            rate.sendall(
                b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: 80\r\nConnection: close\r\n\r\n"
            )
            started = time.monotonic()
            for _ in range(6):
                time.sleep(0.2)
                try:
                    rate.sendall(b"x")
                except OSError:
                    break
            found = _responses(_read(rate, 4.0))
            assert found and found[0][0] == 408, found
            from host.core.upload_guard import cut_limit
            assert time.monotonic() - started < cut_limit(0.4)
        finally:
            rate.close()
        assert list(stacked.values()) == [2]
        assert _SLOTS.counts()["lan"] == 0
        assert spool_fd_count() == 0

        import asyncio

        sent_mismatch = []

        async def mismatch_app(scope, receive, send):
            stacked["called"] = stacked.get("called", 0) + 1
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        guard = UploadCap(mismatch_app, cap_bytes=1024 * 1024)

        async def short_body():
            scope = {
                "type": "http", "method": "PUT", "path": "/api/stacks/abc/subs/stream/tok",
                "headers": [(b"content-length", b"80")],
                "query_string": b"", "client": ("10.1.1.9", 1), "server": ("127.0.0.1", 9),
            }

            async def receive():
                return {"type": "http.request", "body": b"abcd", "more_body": False}

            async def send(message):
                sent_mismatch.append(message)

            await guard(scope, receive, send)

        asyncio.run(short_body())
        assert sent_mismatch and sent_mismatch[0]["status"] == 400
        assert b"Content-Length" in sent_mismatch[1]["body"]
        assert "called" not in stacked
        assert list(v for k, v in stacked.items() if k != "called") == [2]
    finally:
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()
        reset_connection_caps()


def test_a_drip_is_cut_when_the_rate_window_ends(monkeypatch):
    """A byte that resets the idle timer must not push the rate cut out past the window."""
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "30")
    monkeypatch.setenv("STARPARTY_BODY_TOTAL_S", "600")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "1024")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "60")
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
    try:
        assert server.started
        client = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            client.sendall(
                b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: 200000\r\nConnection: close\r\n\r\n"
                b"x"
            )
            started = time.monotonic()
            time.sleep(20)
            try:
                client.sendall(b"y")
            except OSError:
                pass
            data = _read(client, 22)
            elapsed = time.monotonic() - started
            found = _responses(data)
            assert found and found[0][0] == 408, found
            assert 25 <= elapsed <= 40, elapsed
        finally:
            client.close()
    finally:
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()


def _ws_handshake(port: int, token: str | None) -> socket.socket:
    cookie = f"Cookie: st_session={token}\r\n" if token else ""
    raw = (
        "GET /ws/parties/1 HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        f"{cookie}\r\n"
    ).encode()
    client = socket.create_connection(("127.0.0.1", port), timeout=2)
    client.sendall(raw)
    return client


async def _party_socket(websocket):
    """Echo, and promote a decoded auth frame. Deflate is the server's job."""
    import json

    from host.core.http_limits import promote_socket

    await websocket.accept()
    try:
        while True:
            text = await websocket.receive_text()
            try:
                body = json.loads(text)
            except (TypeError, ValueError):
                body = None
            if isinstance(body, dict) and body.get("type") == "auth":
                token = body.get("token") if isinstance(body.get("token"), str) else ""
                if not promote_socket(websocket.scope, token):
                    await websocket.close()
                    return
            await websocket.send_text(text)
    except Exception:
        return


def _ws_text(payload: bytes) -> bytes:
    mask = b"\x01\x02\x03\x04"
    masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
    return bytes([0x81, 0x80 | len(payload)]) + mask + masked


def test_unsigned_tunnel_bodies_leave_room_for_a_guest(monkeypatch):
    """A drip just above the floor cannot take the guest's tunnel slots or connections.

    The same silence on a signed-in upload is not cut by the unsigned  deadline.
    A body that ends over the unsigned size cap is 413; a signed-in one is not.
    """
    monkeypatch.setenv("STARPARTY_TUNNEL_SLOTS", "4")
    monkeypatch.setenv("STARPARTY_TUNNEL_AUTH_SLOTS", "2")
    monkeypatch.setenv("STARPARTY_TUNNEL_CONN_CAP", "4")
    monkeypatch.setenv("STARPARTY_TUNNEL_AUTH_CONNS", "2")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "0.15")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "5")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "0")
    monkeypatch.setenv("STARPARTY_TUNNEL_UNAUTH_TOTAL_S", "8")
    monkeypatch.setenv("STARPARTY_TUNNEL_UNAUTH_BYTES", "1000")
    monkeypatch.setenv("STARPARTY_BODY_PER_ADDRESS", "8")
    api = FastAPI()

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
        return {"n": len(body)}

    class State:
        port = 0
        tunnel_origin_port = 0

    state = State()
    origin = socket.socket()
    origin.bind(("127.0.0.1", 0))
    state.tunnel_origin_port = origin.getsockname()[1]
    state.port = state.tunnel_origin_port + 1
    bind_connection_limits(state, authorize=lambda token: token == "guest-token")
    reset_connection_caps()
    reset_body_slots()
    app = UploadCap(
        api, cap_bytes=8 * 1024 * 1024, tunnel_port=state.tunnel_origin_port,
        authorize=lambda token: token == "guest-token",
    )
    server, thread = _serve(app, [origin], protocol=HeaderWatchProtocol)
    held = []
    try:
        assert server.started
        for index in range(2):
            client = socket.create_connection(("127.0.0.1", state.tunnel_origin_port), timeout=2)
            client.sendall(
                b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"CF-Connecting-IP: 8.8.8.{index + 1}\r\n".encode()
                + b"Content-Length: 800\r\nConnection: keep-alive\r\n\r\nx"
            )
            held.append(client)
        time.sleep(0.4)
        extra = socket.create_connection(("127.0.0.1", state.tunnel_origin_port), timeout=2)
        try:
            extra.sendall(
                b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"CF-Connecting-IP: 1.1.1.1\r\nContent-Length: 800\r\n"
                b"Connection: close\r\n\r\n"
            )
            extra.settimeout(1.5)
            try:
                blocked = extra.recv(1024)
            except socket.timeout:
                blocked = b"open"
            assert blocked == b"" or (b"200" not in blocked.split(b"\r\n", 1)[0])
        finally:
            extra.close()

        redeem_sock = socket.create_connection(("127.0.0.1", state.tunnel_origin_port), timeout=2)
        try:
            body = b'{"token":"spi_x","device_name":"Sam"}'
            redeem_sock.sendall(
                b"POST /host/api/public/redeem HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                + body
            )
            assert _responses(_read(redeem_sock, 2.0))[0][0] == 200
        finally:
            redeem_sock.close()

        upload = socket.create_connection(("127.0.0.1", state.tunnel_origin_port), timeout=2)
        try:
            total = 6 * 1024 * 1024
            upload.sendall(
                b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Authorization: Bearer guest-token\r\n"
                + f"Content-Length: {total}\r\nConnection: close\r\n\r\n".encode()
                + (b"x" * 1024)
            )
            time.sleep(0.35)
            left = total - 1024
            chunk = b"y" * (256 * 1024)
            while left:
                piece = chunk if left >= len(chunk) else b"y" * left
                upload.sendall(piece)
                left -= len(piece)
            found = _responses(_read(upload, 8.0))
            assert found and found[0][0] == 200, found
            assert b"6291456" in found[0][1]
        finally:
            upload.close()

    finally:
        for client in held:
            client.close()
        server.should_exit = True
        thread.join(timeout=3)
        reset_body_slots()
        reset_connection_caps()
        bind_connection_limits(None)

    # Size cap and the signed-in exception, on their own so the stalls are gone.
    monkeypatch.setenv("STARPARTY_TUNNEL_UNAUTH_TOTAL_S", "30")
    reset_body_slots()
    origin2 = socket.socket()
    origin2.bind(("127.0.0.1", 0))
    state.tunnel_origin_port = origin2.getsockname()[1]
    bind_connection_limits(state, authorize=lambda token: token == "guest-token")
    app2 = UploadCap(
        api, cap_bytes=8 * 1024 * 1024, tunnel_port=state.tunnel_origin_port,
        authorize=lambda token: token == "guest-token",
    )
    server2, thread2 = _serve(app2, [origin2], protocol=HeaderWatchProtocol)
    try:
        assert server2.started
        big = b"z" * 1200
        plain = socket.create_connection(("127.0.0.1", state.tunnel_origin_port), timeout=2)
        try:
            plain.sendall(
                b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"Content-Length: {len(big)}\r\nConnection: close\r\n\r\n".encode()
                + big
            )
            assert _responses(_read(plain, 2.0))[0][0] == 413
        finally:
            plain.close()
        signed = socket.create_connection(("127.0.0.1", state.tunnel_origin_port), timeout=2)
        try:
            signed.sendall(
                b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Authorization: Bearer guest-token\r\n"
                + f"Content-Length: {len(big)}\r\nConnection: close\r\n\r\n".encode()
                + big
            )
            assert _responses(_read(signed, 2.0))[0][0] == 200
        finally:
            signed.close()
        monkeypatch.setenv("STARPARTY_TUNNEL_UNAUTH_TOTAL_S", "0.4")
        monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "5")
        quick = socket.create_connection(("127.0.0.1", state.tunnel_origin_port), timeout=2)
        try:
            quick.sendall(
                b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: 50\r\nConnection: close\r\n\r\n"
            )
            started = time.monotonic()
            status = _responses(_read(quick, 2.0))[0][0]
            assert status == 408
            assert time.monotonic() - started < 1.2
        finally:
            quick.close()
        signed_slow = socket.create_connection(("127.0.0.1", state.tunnel_origin_port), timeout=2)
        try:
            signed_slow.sendall(
                b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Authorization: Bearer guest-token\r\n"
                b"Content-Length: 100\r\nConnection: close\r\n\r\nx"
            )
            time.sleep(0.6)
            signed_slow.settimeout(0.2)
            try:
                early = signed_slow.recv(64)
            except socket.timeout:
                early = b""
            assert not early.startswith(b"HTTP/1.1 408"), early
        finally:
            signed_slow.close()
    finally:
        server2.should_exit = True
        thread2.join(timeout=3)
        reset_body_slots()
        reset_connection_caps()
        bind_connection_limits(None)


def test_guest_websockets_stay_up_when_the_tunnel_is_flooded(monkeypatch):
    """A party socket is not an idle keep-alive, and an unsigned flood cannot close it."""
    monkeypatch.setenv("STARPARTY_TUNNEL_CONN_CAP", "8")
    monkeypatch.setenv("STARPARTY_TUNNEL_AUTH_CONNS", "2")
    monkeypatch.setenv("STARPARTY_WS_CAP", "40")
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "200")
    monkeypatch.setenv("STARPARTY_CONN_LOOPBACK_RESERVE", "4")
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "5")
    monkeypatch.setenv("STARPARTY_CONN_PER_ADDRESS", "100")

    from starlette.routing import WebSocketRoute

    api = FastAPI()
    api.router.routes.append(WebSocketRoute("/ws/parties/{party_id}", _party_socket))

    @api.get("/api/me")
    def me():
        return {"ok": True}

    @api.put("/api/stacks/abc/subs/stream/tok")
    async def put_stream(request: Request):
        body = await request.body()
        return {"n": len(body)}

    class State:
        port = 0
        tunnel_origin_port = 0

    state = State()
    origin = socket.socket()
    origin.bind(("127.0.0.1", 0))
    state.tunnel_origin_port = origin.getsockname()[1]
    state.port = 1
    bind_connection_limits(state, authorize=lambda token: token.startswith("guest-"))
    reset_connection_caps()
    server, thread = _serve(api, [origin], protocol=HeaderWatchProtocol)
    guests = []
    flood = []
    try:
        assert server.started
        port = state.tunnel_origin_port
        for index in range(40):
            guest = _ws_handshake(port, f"guest-{index}")
            data = _read(guest, 2.0)
            assert data.startswith(b"HTTP/1.1 101"), data[:120]
            guest.sendall(_ws_text(b"hi"))
            guest.settimeout(2)
            assert guest.recv(64), "guest socket closed during handshake"
            guests.append(guest)

        again = _ws_handshake(port, "guest-0")
        second = _read(again, 1.0)
        assert second.startswith(b"HTTP/1.1 101"), second[:80]
        try:
            guests[0].close()
        except OSError:
            pass
        guests[0] = again
        again.settimeout(2)
        again.sendall(_ws_text(b"still"))
        assert again.recv(64)

        for _ in range(20):
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            try:
                client.sendall(b"GET /api/me HTTP/1.1\r\nHost: x\r\n")
            except OSError:
                pass
            flood.append(client)
        me_sock = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            me_sock.sendall(
                b"GET /api/me HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Cookie: st_session=guest-1\r\nConnection: close\r\n\r\n"
            )
            assert _responses(_read(me_sock, 2.0))[0][0] == 200
        finally:
            me_sock.close()
        up = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            payload = b"frame-bytes"
            up.sendall(
                b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Authorization: Bearer guest-1\r\n"
                + f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n".encode()
                + payload
            )
            assert _responses(_read(up, 2.0))[0][0] == 200
        finally:
            up.close()
        for guest in guests:
            guest.settimeout(2)
            guest.sendall(_ws_text(b"ok"))
            assert guest.recv(64), "a guest socket was closed by the flood"
    finally:
        for client in guests + flood:
            try:
                client.close()
            except OSError:
                pass
        server.should_exit = True
        thread.join(timeout=3)
        reset_connection_caps()
        bind_connection_limits(None)
