"""The install secret is accepted only on the desktop listener.

A request that arrives on the main port or on cloudflared's origin, including a
bare 127.0.0.1 hop with no proxy headers, must not get a session from the
secret. Header names are a backstop, not the boundary. These failed while any
loopback request that omitted Cf-Connecting-IP, Cf-Ray, Cf-Visitor and
X-Forwarded-For was signed in.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from host.core.app import TUNNEL_HEADERS, build_state, create_app
from host.core.config import default_config, save_config
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform

PORT = 32120
DESKTOP = 32121
TUNNEL = 32122
SECRET = "install-secret-value-not-the-host-key"

# name, extra headers, which listener, secret to send (None omits it), accepted
PROBES = [
    ("cf-connecting-ip", {"Cf-Connecting-Ip": "203.0.113.9"}, "desktop", SECRET, False),
    ("cf-ray", {"Cf-Ray": "8a0b0c0d0e0f1a2b-EWR"}, "desktop", SECRET, False),
    ("cf-visitor", {"Cf-Visitor": '{"scheme":"https"}'}, "desktop", SECRET, False),
    ("x-forwarded-for", {"X-Forwarded-For": "203.0.113.9"}, "desktop", SECRET, False),
    ("forwarded", {"Forwarded": "for=203.0.113.9"}, "main", SECRET, False),
    ("x-real-ip", {"X-Real-IP": "203.0.113.9"}, "main", SECRET, False),
    ("via", {"Via": "1.1 cloudflared"}, "main", SECRET, False),
    ("true-client-ip", {"True-Client-IP": "203.0.113.9"}, "main", SECRET, False),
    ("bare-proxy-hop", {}, "main", SECRET, False),
    ("spoofed-host", {"Host": f"127.0.0.1:{DESKTOP}"}, "main", SECRET, False),
    ("no-secret", {}, "desktop", None, False),
    ("wrong-secret", {}, "desktop", "not-the-install-secret", False),
    ("secret-on-main", {}, "main", SECRET, False),
    ("secret-on-tunnel", {}, "tunnel", SECRET, False),
    ("secret-on-private-listener", {}, "desktop", SECRET, True),
]


def _app(tmp_path, monkeypatch, platform=None):
    root = tmp_path / "home"
    data = root / "data"
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOST_MODE", "1")
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-not-the-default")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str((data / "db" / "host.sqlite").resolve()))
    monkeypatch.setenv("DATA_DIR", str(data.resolve()))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("STACK_BACKEND", "cpu")
    monkeypatch.setenv("STARPARTY_DESKTOP_SECRET", SECRET)
    from app.config import get_settings
    get_settings.cache_clear()
    cfg = default_config()
    cfg["port"] = PORT
    cfg["disk_cap_gb"] = 0
    cfg["min_free_gb"] = 0
    save_config(root / "config.json", cfg)
    secrets = load_or_create_secrets(root / "secrets.json")
    state = build_state(
        root=root, config=cfg, secrets_data=secrets, port=PORT, platform=platform or FakePlatform(), stubs=True,
        data_dir=data,
    )
    state.desktop_port = DESKTOP
    state.tunnel_origin_port = TUNNEL
    app = create_app(state, mount_backend=False)
    app.host_key = secrets["host_key"]
    return app


def _call(app, place: str, headers: dict):
    port = {"main": PORT, "desktop": DESKTOP, "tunnel": TUNNEL}[place]
    client = TestClient(
        app,
        base_url=f"http://127.0.0.1:{port}",
        client=("127.0.0.1", 44000),
    )
    sent = {"X-StarParty-Desktop": "1", "Content-Type": "application/json", **headers}
    auth = client.post("/api/auth/desktop", json={}, headers=sent)
    connect = client.post("/host/api/asiair/connect", json={}, headers=sent)
    return auth, connect


@pytest.mark.parametrize("name,extra,place,secret,accepted", PROBES, ids=[row[0] for row in PROBES])
def test_desktop_secret_probe(tmp_path, monkeypatch, name, extra, place, secret, accepted):
    assert len(PROBES) == 15
    assert {"forwarded", "x-real-ip", "via", "true-client-ip"} <= set(TUNNEL_HEADERS)
    app = _app(tmp_path, monkeypatch)
    headers = dict(extra)
    if secret is not None:
        headers["X-StarParty-Desktop-Secret"] = secret
    auth, connect = _call(app, place, headers)
    if accepted:
        assert auth.status_code == 200, auth.text
        assert auth.json()["token"]
        assert SECRET not in auth.text
        assert app.host_key not in auth.text
        assert connect.status_code == 202, connect.text
        return
    assert auth.status_code != 200, name
    assert "token" not in auth.text
    assert connect.status_code != 202, name
    assert app.host_key not in auth.text
    assert app.host_key not in connect.text


def test_desktop_listener_socket_is_loopback_only(monkeypatch):
    from host.core.run import open_desktop_listener

    monkeypatch.delenv("STARPARTY_DESKTOP", raising=False)
    assert open_desktop_listener() is None
    monkeypatch.setenv("STARPARTY_DESKTOP", "1")
    sock = open_desktop_listener()
    try:
        host, port = sock.getsockname()
        assert host == "127.0.0.1"
        assert isinstance(port, int) and port > 0
    finally:
        sock.close()


def test_host_key_on_the_tunnel_origin_is_403(tmp_path, monkeypatch):
    """The host key does not open /api/auth/desktop on cloudflared's port.

    The TCP peer is 127.0.0.1 and the Host header is that port, which is how
    cloudflared connects. The answer is 403, not a session.
    """
    app = _app(tmp_path, monkeypatch)
    client = TestClient(app, base_url=f"http://127.0.0.1:{TUNNEL}", client=("127.0.0.1", 44002))
    signed = client.post(
        "/api/auth/desktop",
        json={"key": app.host_key},
        headers={"X-StarParty-Desktop": "1"},
    )
    assert signed.status_code == 403, signed.text
    assert "token" not in signed.text
    assert app.host_key not in signed.text


def test_host_key_still_signs_in_on_the_main_port(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    client = TestClient(app, base_url=f"http://127.0.0.1:{PORT}", client=("127.0.0.1", 44001))
    signed = client.post(
        "/api/auth/desktop",
        json={"key": app.host_key},
        headers={"X-StarParty-Desktop": "1"},
    )
    assert signed.status_code == 200, signed.text
    assert signed.json()["token"]
    assert app.host_key not in signed.text


def test_windows_equipment_connect_is_desktop_only_and_keeps_ingest_separate(tmp_path, monkeypatch):
    from host.asiair import windows_equipment

    platform = FakePlatform()
    platform.name = "windows"
    app = _app(tmp_path, monkeypatch, platform)
    path = "/host/api/windows-equipment"
    sent = {"X-StarParty-Desktop-Secret": SECRET}

    def probe(action, address):
        assert action == "connect"
        if address == "192.0.2.10":
            return {"host": address}
        return {"error": "wrong_network"}

    monkeypatch.setattr(windows_equipment, "request", probe)
    with (
        TestClient(app, base_url=f"http://127.0.0.1:{PORT}", client=("127.0.0.1", 44000)) as main,
        TestClient(app, base_url=f"http://127.0.0.1:{DESKTOP}", client=("127.0.0.1", 44000)) as desktop,
    ):
        body = {"address": "192.0.2.10"}
        assert main.post(path + "/connect", headers=sent, json=body).status_code in {403, 404}
        assert desktop.post(path + "/connect", json=body).status_code == 404
        cross_site = {**sent, "Sec-Fetch-Site": "cross-site"}
        assert desktop.post(path + "/connect", headers=cross_site, json=body).status_code in {403, 404}
        before = desktop.get("/host/api/asiair", headers=sent).json()
        assert desktop.get(path, headers=sent).json() == {"device": None}
        # Dec 13: a verified device now also points the frame puller at it (it was idle, so it starts).
        assert desktop.post(path + "/connect", headers=sent, json=body).json() == {"host": body["address"], "puller": "started"}
        assert desktop.post(path + "/connect", headers=sent, json={"address": "198.51.100.10"}).json() == {
            "error": "wrong_network",
        }
        assert desktop.get(path, headers=sent).json() == {"device": {"host": "192.0.2.10"}}
        after = desktop.get("/host/api/asiair", headers=sent).json()
        assert set(after) == set(before)  # same status shape; the stub puller is now running on the device
