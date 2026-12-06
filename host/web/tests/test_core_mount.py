"""Core serves host/web/static at /host/. No socket is bound.

host/core/app.py _static_index (the web index) and _static_root (css, js, and
the favicon) already do this on host-app-alpha. These checks fail if that
preference is removed and the placeholder page is served instead.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform

PORT = 32112


def _client(tmp_path) -> TestClient:
    cfg = default_config()
    cfg["port"] = PORT
    cfg["disk_cap_gb"] = 0
    cfg["min_free_gb"] = 0
    save_config(tmp_path / "config.json", cfg)
    secrets = load_or_create_secrets(tmp_path / "secrets.json")
    state = build_state(
        root=tmp_path,
        config=cfg,
        secrets_data=secrets,
        port=PORT,
        platform=FakePlatform(),
        stubs=True,
    )
    return TestClient(create_app(state, mount_backend=False), base_url=f"http://127.0.0.1:{PORT}")


def test_host_page_is_the_web_ui_and_assets_are_served(tmp_path) -> None:
    client = _client(tmp_path)
    page = client.get("/host/")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    assert "Connect to ASIAIR" in page.text
    assert 'src="js/app.js"' in page.text
    assert 'href="css/host.css"' in page.text
    assert str(PORT) in page.text
    assert "This host is running on port" not in page.text

    css = client.get("/host/css/host.css")
    assert css.status_code == 200
    assert css.headers["content-type"].startswith("text/css")
    assert "color-scheme" in css.text

    script = client.get("/host/js/app.js")
    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]
    assert "/host/api/status" in script.text

    icon = client.get("/host/favicon.svg")
    assert icon.status_code == 200
    assert icon.headers["content-type"].startswith("image/svg+xml")
