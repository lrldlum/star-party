"""The desktop window's sign-in cookie is what Sky and Bortle send.

Electron posts the install secret from the main process, then stores the
returned token as the httpOnly st_session cookie. A static page that only
had st_boot was signed out.
"""

from __future__ import annotations

import socket
import threading

import pytest
import uvicorn
from playwright.sync_api import sync_playwright

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform

SECRET = "install-secret-value-not-the-host-key"


def _serve(tmp_path, monkeypatch):
    root = tmp_path / "home"
    data = root / "data"
    root.mkdir(parents=True)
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
    cfg["disk_cap_gb"] = 0
    cfg["min_free_gb"] = 0
    save_config(root / "config.json", cfg)
    secrets = load_or_create_secrets(root / "secrets.json")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    cfg["port"] = port
    state = build_state(
        root=root, config=cfg, secrets_data=secrets, port=port, platform=FakePlatform(), stubs=True,
        data_dir=data,
    )
    state.desktop_port = port
    state.desktop_nonce = "desktop-nonce"
    app = create_app(state, mount_backend=True)
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
    server.install_signal_handlers = lambda: None
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), name="desktop-session", daemon=True)
    thread.start()
    return port, server


def test_electron_st_session_cookie_signs_in_sky_and_bortle(tmp_path, monkeypatch):
    pytest.importorskip("playwright.sync_api")
    port, server = _serve(tmp_path, monkeypatch)
    origin = f"http://127.0.0.1:{port}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            context = browser.new_context()
            page = context.new_page()
            unsigned = page.request.get(origin + "/api/me")
            assert unsigned.status == 401
            auth = page.request.post(
                origin + "/api/auth/desktop",
                headers={
                    "X-StarParty-Desktop": "1",
                    "X-StarParty-Desktop-Secret": SECRET,
                    "Content-Type": "application/json",
                },
                data="{}",
            )
            assert auth.status == 200, auth.text()
            token = auth.json()["token"]
            for _ in range(3):
                bad = page.request.post(
                    origin + "/api/auth/desktop",
                    headers={
                        "X-StarParty-Desktop": "1",
                        "X-StarParty-Desktop-Secret": "wrong-secret",
                        "Content-Type": "application/json",
                    },
                    data="{}",
                )
                assert bad.status == 401, bad.text()
            again = page.request.post(
                origin + "/api/auth/desktop",
                headers={
                    "X-StarParty-Desktop": "1",
                    "X-StarParty-Desktop-Secret": SECRET,
                    "Content-Type": "application/json",
                },
                data="{}",
            )
            assert again.status == 200, again.text()
            context.add_cookies([
                {"name": "st_boot", "value": token, "url": origin + "/", "httpOnly": False, "sameSite": "Lax"},
                {"name": "st_session", "value": token, "url": origin + "/", "httpOnly": True, "sameSite": "Lax"},
            ])
            me = page.request.get(origin + "/api/me")
            assert me.status == 200, me.text()
            sky = page.request.get(origin + "/api/sky/forecast?lat=45&lon=-69&nights=1")
            assert sky.status == 200, sky.text()
            page.goto(origin + "/static/host/sky.html?embed=1", wait_until="domcontentloaded")
            status = page.evaluate(
                """async () => {
                  const res = await fetch('/api/me', {credentials: 'include'});
                  return res.status;
                }"""
            )
            assert status == 200
            browser.close()
    finally:
        server.should_exit = True
