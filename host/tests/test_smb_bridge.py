"""The desktop window's ASIAIR connect/browse relays SMB through the local host (read-only forwarding, LAN-only)."""
from __future__ import annotations

import socket
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from host.core import smb_bridge


@pytest.mark.parametrize("host,port,ok", [
    ("192.168.1.20", 445, True), ("10.0.0.5", 1445, True), ("172.16.3.4", 445, True),
    ("127.0.0.1", 445, False), ("169.254.169.254", 445, False), ("8.8.8.8", 445, False),
    ("192.168.1.20", 22, False), ("localhost", 445, False), ("0x0a.0.0.1", 445, False),
    ("010.0.0.1", 445, False), ("172.32.0.1", 445, False), ("::1", 445, False),
])
def test_vet_target(host, port, ok):
    assert smb_bridge.vet_target(host, port)[0] is ok


def test_origin_must_match_host():
    assert smb_bridge.local_origin_ok(None, "127.0.0.1:8741")
    assert smb_bridge.local_origin_ok("http://127.0.0.1:8741", "127.0.0.1:8741")
    assert not smb_bridge.local_origin_ok("https://evil.example", "127.0.0.1:8741")


def _app(gate=lambda ws: True):
    app = FastAPI()
    smb_bridge.register(app, gate)
    return TestClient(app)


def test_no_gate_refuses_everyone(monkeypatch):
    monkeypatch.setattr(smb_bridge, "_is_loopback", lambda c: True)
    with pytest.raises(WebSocketDisconnect):
        with _app(None).websocket_connect("/smb-bridge/?host=192.168.1.20&port=445") as ws:
            ws.receive_text()


@pytest.mark.parametrize("header", ["CF-Connecting-IP", "Cf-Ray", "X-Forwarded-For", "X-Forwarded-Host", "Forwarded", "X-Real-IP"])
def test_proxy_headers_are_refused_even_from_loopback(monkeypatch, header):
    monkeypatch.setattr(smb_bridge, "_is_loopback", lambda c: True)
    with pytest.raises(WebSocketDisconnect):
        with _app().websocket_connect("/smb-bridge/?host=192.168.1.20&port=445", headers={header: "203.0.113.9"}) as ws:
            ws.receive_text()


def test_desktop_host_check():
    assert smb_bridge.desktop_host_ok("127.0.0.1:5001", 5001)
    assert not smb_bridge.desktop_host_ok("127.0.0.1:5000", 5001)
    assert not smb_bridge.desktop_host_ok("app.example.com", 5001)
    assert not smb_bridge.desktop_host_ok("127.0.0.1:5001", None)


def test_ipv4_mapped_loopback_counts_as_loopback():
    assert smb_bridge._is_loopback("::ffff:127.0.0.1")
    assert not smb_bridge._is_loopback("::ffff:192.168.1.20")


def test_lan_bind_is_refused_even_for_a_loopback_client(monkeypatch):
    monkeypatch.setattr(smb_bridge, "_is_loopback", lambda c: True)
    app = FastAPI()
    smb_bridge.register(app, lambda ws: True)
    client = TestClient(app)
    # Force a LAN server address on the websocket scope.
    original = smb_bridge.server_is_loopback
    monkeypatch.setattr(smb_bridge, "server_is_loopback", lambda ws: False)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/smb-bridge/?host=192.168.1.20&port=445") as ws:
            ws.receive_text()
    monkeypatch.setattr(smb_bridge, "server_is_loopback", original)


def test_non_loopback_client_is_refused():
    with pytest.raises(WebSocketDisconnect):
        with _app().websocket_connect("/smb-bridge/?host=192.168.1.20&port=445") as ws:
            ws.receive_text()


def test_bad_target_reports_error_and_relay_works(monkeypatch):
    monkeypatch.setattr(smb_bridge, "_is_loopback", lambda c: True)
    with _app().websocket_connect("/smb-bridge/?host=127.0.0.1&port=445") as ws:
        assert ws.receive_text().startswith("error:")
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def echo():
        c, _ = srv.accept()
        c.sendall(c.recv(16)[::-1])
        c.close()

    threading.Thread(target=echo, daemon=True).start()
    monkeypatch.setattr(smb_bridge, "vet_target", lambda h, p: (True, "127.0.0.1"))
    with _app().websocket_connect(f"/smb-bridge/?host=192.168.1.20&port={port}") as ws:
        assert ws.receive_text() == "open"
        ws.send_bytes(b"abc")
        assert ws.receive_bytes() == b"cba"
    srv.close()


def test_party_epoch_reads_naive_database_time_as_utc():
    from datetime import datetime
    from host.core.invite_store import _epoch
    assert _epoch(datetime(2026, 12, 10, 2, 23, 38)) == 1796869418.0
