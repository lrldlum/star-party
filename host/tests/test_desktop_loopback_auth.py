"""The desktop app signs in to its own host on loopback without a host key.

A per-install secret is passed to the child in the environment and sent only on
the loopback request. Tunnel and other-machine requests still need the existing
auth. These failed while /api/auth/desktop required the host key for every caller.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform

PORT = 32112
DESKTOP = 32113
SECRET = "install-secret-value-not-the-host-key"


def _client(tmp_path, monkeypatch):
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
        root=root, config=cfg, secrets_data=secrets, port=PORT, platform=FakePlatform(), stubs=True,
        data_dir=data,
    )
    state.desktop_port = DESKTOP
    app = create_app(state, mount_backend=False)
    client = TestClient(app, base_url=f"http://127.0.0.1:{PORT}")
    client.host_key = secrets["host_key"]
    client.desktop = TestClient(app, base_url=f"http://127.0.0.1:{DESKTOP}", client=("127.0.0.1", 44010))
    return client


def _secret_headers():
    return {
        "X-StarParty-Desktop": "1",
        "X-StarParty-Desktop-Secret": SECRET,
    }


def test_loopback_install_secret_signs_in_without_the_host_key(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    signed = client.desktop.post("/api/auth/desktop", json={}, headers=_secret_headers())
    assert signed.status_code == 200, signed.text
    body = signed.json()
    assert body["ok"] is True
    assert body["token"]
    assert client.host_key not in signed.text
    assert SECRET not in signed.text
    assert "host_key" not in signed.text


def test_loopback_without_the_secret_or_the_key_is_rejected(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    refused = client.desktop.post(
        "/api/auth/desktop",
        json={},
        headers={"X-StarParty-Desktop": "1"},
    )
    assert refused.status_code == 401
    assert "token" not in refused.text


def test_install_secret_is_refused_off_the_machine(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    tunneled = client.post(
        "/api/auth/desktop",
        json={},
        headers={**_secret_headers(), "Cf-Connecting-Ip": "203.0.113.9"},
    )
    assert tunneled.status_code == 403
    assert "token" not in tunneled.text
    assert client.host_key not in tunneled.text

    off = TestClient(client.app, base_url=f"http://127.0.0.1:{PORT}", client=("192.168.40.50", 4450))
    lan = off.post("/api/auth/desktop", json={}, headers=_secret_headers())
    assert lan.status_code == 403
    assert "token" not in lan.text


def test_host_key_still_opens_a_loopback_desktop_session(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    signed = client.post(
        "/api/auth/desktop",
        json={"key": client.host_key},
        headers={"X-StarParty-Desktop": "1"},
    )
    assert signed.status_code == 200, signed.text
    assert signed.json()["token"]
    assert client.host_key not in signed.text


def test_loopback_secret_connects_asiair_without_the_host_key(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    connected = client.desktop.post("/host/api/asiair/connect", json={}, headers=_secret_headers())
    assert connected.status_code == 202, connected.text
    assert client.host_key not in connected.text
    assert SECRET not in connected.text


def test_install_secret_does_not_connect_asiair_off_the_machine(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    tunneled = client.post(
        "/host/api/asiair/connect",
        json={},
        headers={**_secret_headers(), "Cf-Connecting-Ip": "203.0.113.9"},
    )
    assert tunneled.status_code == 403
    assert client.host_key not in tunneled.text

    off = TestClient(client.app, base_url=f"http://127.0.0.1:{PORT}", client=("192.168.40.50", 4450))
    lan = off.post("/host/api/asiair/connect", json={}, headers=_secret_headers())
    assert lan.status_code in {401, 403}
    assert client.host_key not in lan.text
