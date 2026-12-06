"""One phone redeeming a multi-use invite must not collect a token per tap.

QA 6375a09 P2: each redeem minted a device token, and with the per-address cap
gone a guest could hold 12 tokens times 4 slots. The same client gets one token.
Thirty different guests on one venue address can still each redeem.
"""

from __future__ import annotations

import socket
import threading
import time

from host.core.http_limits import HeaderWatchProtocol
from host.core.invites import token_hash
from host.tests.test_admission import _plan_app, _read, _responses, _stop
from host.tests.test_invites import _app
from host.tests.test_slow_body_limits import _serve


def _open_party(tmp_path):
    client, state = _app(tmp_path)
    made = client.post("/host/api/invites", json={"label": "Door", "ttl_minutes": 60, "max_uses": 40})
    assert made.status_code == 201, made.text
    return client, state, made.json()["token"]


def test_twelve_redeems_from_one_client_hold_one_token(tmp_path):
    client, state, invite = _open_party(tmp_path)
    tokens = []
    for _ in range(12):
        response = client.post(
            "/host/api/public/redeem",
            json={"token": invite, "device_name": "Sam", "client_id": "phone-sam"},
        )
        assert response.status_code == 200, response.text
        tokens.append(response.json()["token"])
    latest = tokens[-1]
    assert state.invites.token_usable(latest)
    assert sum(1 for token in tokens if state.invites.token_usable(token)) == 1
    assert any(row["uses"] == 1 for row in state.invites._by_id.values())
    assert state.invites.devices[token_hash(latest)]["user_id"] is not None

    app, server_state, origin = _plan_app(lambda token: token == latest)
    from host.core.upload_guard import set_guest_identity
    set_guest_identity(lambda token: "user:sam" if token == latest else None)
    server, thread = _serve(app, [origin], protocol=HeaderWatchProtocol)
    held = []
    try:
        assert server.started
        port = server_state.tunnel_origin_port
        body = b"z" * 1100
        for _index in range(8):
            sock = socket.create_connection(("127.0.0.1", port), timeout=2)
            sock.sendall(
                b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"Authorization: Bearer {latest}\r\n".encode()
                + b"CF-Connecting-IP: 198.51.100.50\r\n"
                + b"Content-Length: 4000\r\nConnection: keep-alive\r\n\r\n"
                + body
            )
            held.append(sock)
        time.sleep(0.4)
        from host.core.upload_guard import _SLOTS
        assert _SLOTS._pool.get("signed", 0) <= 4
    finally:
        set_guest_identity(None)
        _stop(server, thread, held)


def test_thirty_guests_on_one_nat_each_redeem(tmp_path):
    client, state, invite = _open_party(tmp_path)
    tokens = []
    for index in range(30):
        response = client.post(
            "/host/api/public/redeem",
            json={"token": invite, "device_name": f"Guest {index}", "client_id": f"phone-{index}"},
            headers={"CF-Connecting-IP": "198.51.100.50"},
        )
        assert response.status_code == 200, response.text
        tokens.append(response.json()["token"])
    assert len(set(tokens)) == 30
    assert all(state.invites.token_usable(token) for token in tokens)
    wanted = set(tokens)
    app, server_state, origin = _plan_app(lambda token: token in wanted)
    server, thread = _serve(app, [origin], protocol=HeaderWatchProtocol)
    try:
        assert server.started
        port = server_state.tunnel_origin_port

        def one(index: int) -> int:
            sock = socket.create_connection(("127.0.0.1", port), timeout=2)
            try:
                body = b"frame"
                sock.sendall(
                    b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                    + f"Authorization: Bearer {tokens[index]}\r\n".encode()
                    + b"CF-Connecting-IP: 198.51.100.50\r\n"
                    + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                    + body
                )
                found = _responses(_read(sock, 2.0))
                return found[0][0] if found else 0
            finally:
                sock.close()

        results: list[int] = []

        def run(index: int) -> None:
            results.append(one(index))

        workers = [threading.Thread(target=run, args=(index,)) for index in range(30)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=8)
        assert results == [200] * 30, results
    finally:
        _stop(server, thread, [])


def test_twelve_tokens_on_three_ips_leave_guest_b_a_slot(tmp_path, monkeypatch):
    """Twelve redeems of one invite, spread over three addresses, must not take the pool.

    QA: from three IPs those tokens held all 48 signed slots and guest B was reset.
    """
    monkeypatch.setenv("STARPARTY_TUNNEL_CONN_CAP", "120")
    monkeypatch.setenv("STARPARTY_TUNNEL_AUTH_SLOTS", "48")
    monkeypatch.setenv("STARPARTY_SIGNED_SLOTS_PER_TOKEN", "4")
    monkeypatch.setenv("STARPARTY_BODY_SLOT_AFTER_S", "0.05")
    monkeypatch.setenv("STARPARTY_BODY_IDLE_S", "8")
    monkeypatch.setenv("STARPARTY_BODY_MIN_BYTES", "0")
    monkeypatch.setenv("STARPARTY_CONN_GLOBAL", "400")
    monkeypatch.setenv("STARPARTY_HEADER_IDLE_S", "15")
    client, _state, invite = _open_party(tmp_path)
    tokens = []
    for index in range(12):
        response = client.post(
            "/host/api/public/redeem",
            json={"token": invite, "device_name": f"A{index}", "client_id": f"phone-{index}"},
        )
        assert response.status_code == 200, response.text
        tokens.append(response.json()["token"])
    other = client.post("/host/api/invites", json={"label": "Other", "ttl_minutes": 60, "max_uses": 2})
    assert other.status_code == 201, other.text
    guest_b = client.post(
        "/host/api/public/redeem",
        json={"token": other.json()["token"], "device_name": "Bee", "client_id": "phone-b"},
    )
    assert guest_b.status_code == 200, guest_b.text
    token_b = guest_b.json()["token"]
    owned = set(tokens)

    def invite_of(token: str):
        if token in owned:
            return "invite-a"
        if token == token_b:
            return "invite-b"
        return None

    from host.core.upload_guard import set_guest_invite
    set_guest_invite(invite_of)
    app, server_state, origin = _plan_app(lambda token: token in owned or token == token_b)
    server, thread = _serve(app, [origin], protocol=HeaderWatchProtocol)
    held = []
    try:
        assert server.started
        port = server_state.tunnel_origin_port
        body = b"z" * 1100
        addresses = ("198.51.100.1", "198.51.100.2", "198.51.100.3")
        for index, token in enumerate(tokens):
            for _slot in range(4):
                sock = socket.create_connection(("127.0.0.1", port), timeout=2)
                sock.sendall(
                    b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                    + f"Authorization: Bearer {token}\r\n".encode()
                    + f"CF-Connecting-IP: {addresses[index % 3]}\r\n".encode()
                    + b"Content-Length: 4000\r\nConnection: keep-alive\r\n\r\n"
                    + body
                )
                held.append(sock)
        time.sleep(0.6)
        from host.core.upload_guard import _SLOTS, signed_slots_per_invite
        assert _SLOTS._by_invite.get("invite-a", 0) <= signed_slots_per_invite()
        assert _SLOTS._by_invite.get("invite-a", 0) < 48
        sock = socket.create_connection(("127.0.0.1", port), timeout=2)
        try:
            sock.sendall(
                b"PUT /api/stacks/abc/subs/stream/tok HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"Authorization: Bearer {token_b}\r\n".encode()
                + b"CF-Connecting-IP: 198.51.100.9\r\nContent-Length: 5\r\n"
                + b"Connection: close\r\n\r\nframe"
            )
            found = _responses(_read(sock, 2.0))
            assert found and found[0][0] == 200, found
        finally:
            sock.close()
    finally:
        set_guest_invite(None)
        _stop(server, thread, held)
