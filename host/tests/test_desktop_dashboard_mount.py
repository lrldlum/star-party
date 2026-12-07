"""With the website mounted, /dashboard stays the login page and the host dashboard is /host/dashboard.

The install secret is accepted only on the private listener. The main port ignores it.
Forwarded and X-Real-IP are still refused.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform

PORT = 32130
DESKTOP = 32131
SECRET = "install-secret-value-not-the-host-key"


def _app(tmp_path, monkeypatch):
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
    app = create_app(state, mount_backend=True)
    assert app is not __import__("app.main", fromlist=["app"]).app
    return app


def _client(app, port: int) -> TestClient:
    return TestClient(app, base_url=f"http://127.0.0.1:{port}", client=("127.0.0.1", 44000))


def test_mounted_backend_dashboard_uses_the_private_listener(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    main = _client(app, PORT)
    legacy = main.get("/dashboard", follow_redirects=False)
    assert legacy.status_code in {302, 303, 307}
    assert legacy.headers["location"].endswith("/login")
    refused = main.get("/host/dashboard", headers={
        "X-StarParty-Desktop": "1",
        "X-StarParty-Desktop-Secret": SECRET,
    })
    assert refused.status_code == 401, refused.text
    proxied = main.get("/host/dashboard", headers={
        "X-StarParty-Desktop": "1",
        "X-StarParty-Desktop-Secret": SECRET,
        "Forwarded": "for=203.0.113.9",
        "X-Real-IP": "203.0.113.9",
    })
    assert proxied.status_code in {401, 403}

    desktop = _client(app, DESKTOP)
    page = desktop.get("/host/dashboard", headers={
        "X-StarParty-Desktop": "1",
        "X-StarParty-Desktop-Secret": SECRET,
    })
    assert page.status_code == 200, page.text
    assert "dashboard-root" in page.text or "Live array" in page.text
    assert "Sign in" not in page.text[:400]
