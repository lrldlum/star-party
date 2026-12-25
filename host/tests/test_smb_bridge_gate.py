"""Security gate for /smb-bridge: only the installed window (desktop listener + per-install secret) may relay SMB.

Caddy and cloudflared reach the host from loopback, so loopback alone is not enough. A forwarded or proxied
request, a request without the secret, a spoofed Host/Origin, or one on the main/tunnel port is refused before
the socket is accepted. Each test builds its host in tmp_path and leaves nothing behind.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from host.tests.test_desktop_listener import DESKTOP, PORT, SECRET, TUNNEL, _app

GOOD = {"X-StarParty-Desktop-Secret": SECRET}
REFUSED = [
    ("cf-connecting-ip", {"Cf-Connecting-Ip": "203.0.113.9", **GOOD}, "desktop"),
    ("cf-ray", {"Cf-Ray": "8a0b0c0d0e0f1a2b-EWR", **GOOD}, "desktop"),
    ("cf-ipcountry", {"Cf-IpCountry": "US", **GOOD}, "desktop"),
    ("x-forwarded-for", {"X-Forwarded-For": "203.0.113.9", **GOOD}, "desktop"),
    ("x-forwarded-host", {"X-Forwarded-Host": "app.example.com", **GOOD}, "desktop"),
    ("x-forwarded-proto", {"X-Forwarded-Proto": "https", **GOOD}, "desktop"),
    ("forwarded", {"Forwarded": "for=203.0.113.9", **GOOD}, "desktop"),
    ("x-real-ip", {"X-Real-IP": "203.0.113.9", **GOOD}, "desktop"),
    ("no-secret", {}, "desktop"),
    ("wrong-secret", {"X-StarParty-Desktop-Secret": "nope"}, "desktop"),
    ("public-host-header", {"Host": "app.example.com", **GOOD}, "desktop"),
    ("foreign-origin", {"Origin": "https://evil.example", **GOOD}, "desktop"),
    ("secret-on-main-port", GOOD, "main"),
    ("secret-on-tunnel-port", GOOD, "tunnel"),
    ("spoofed-desktop-host-on-main", {"Host": f"127.0.0.1:{DESKTOP}", **GOOD}, "main"),
]


class _Client:
    """TestClient ignores base_url for WebSockets, so every call uses an absolute ws:// URL on the chosen port."""

    def __init__(self, app, place):
        self.port = {"main": PORT, "desktop": DESKTOP, "tunnel": TUNNEL}[place]
        self.client = TestClient(app, client=("127.0.0.1", 44001))

    def websocket_connect(self, path, headers=None):
        return self.client.websocket_connect(f"ws://127.0.0.1:{self.port}{path}", headers=headers)


def _client(app, place):
    return _Client(app, place)


@pytest.mark.parametrize("name,headers,place", REFUSED, ids=[r[0] for r in REFUSED])
def test_bridge_refuses_proxied_or_unsigned(tmp_path, monkeypatch, name, headers, place):
    app = _app(tmp_path, monkeypatch)
    with pytest.raises(WebSocketDisconnect) as err:
        with _client(app, place).websocket_connect("/smb-bridge/?host=192.168.1.20&port=445", headers=headers) as ws:
            ws.receive_text()
    assert err.value.code == 1008, name


def test_bridge_accepts_the_window_and_keeps_lan_limits(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    client = _client(app, "desktop")
    headers = {**GOOD, "Origin": f"http://127.0.0.1:{DESKTOP}"}
    # Accepted, but the target vetting still refuses loopback and non-SMB ports before any connect.
    for target in ("host=127.0.0.1&port=445", "host=192.168.1.20&port=22", "host=8.8.8.8&port=445"):
        with client.websocket_connect("/smb-bridge/?" + target, headers=headers) as ws:
            assert ws.receive_text().startswith("error:")


def test_bridge_can_be_turned_off(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    from host.core import app as host_app  # noqa: F401
    state = None
    for route in app.routes:
        endpoint = getattr(route, "endpoint", None)
        if endpoint and getattr(endpoint, "__closure__", None):
            for cell in endpoint.__closure__:
                if type(cell.cell_contents).__name__ == "HostState":
                    state = cell.cell_contents
                    break
        if state:
            break
    assert state is not None
    state.config.setdefault("asiair", {})["smb_bridge"] = False
    with pytest.raises(WebSocketDisconnect):
        with _client(app, "desktop").websocket_connect("/smb-bridge/?host=192.168.1.20&port=445", headers=GOOD) as ws:
            ws.receive_text()
