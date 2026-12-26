"""Epic Home + Login: unauthenticated / and /login, real auth, CSS braces."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
CSS = Path(__file__).resolve().parents[1] / "app" / "static" / "starboard" / "starboard.css"
MOBILE = ROOT / "mobile"
_TEST_DB = Path(os.environ.get("DATA_DIR", "/tmp")) / "home-login.sqlite"


def _prepare_env() -> None:
    os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-0123456789abcdef0123456789abcdef")
    os.environ["DATABASE_URL"] = "sqlite:///" + str(_TEST_DB.resolve())
    os.environ.setdefault("STORAGE_BACKEND", "local")
    os.environ.setdefault("STACK_BACKEND", "cpu")
    from app.config import get_settings

    get_settings.cache_clear()


def _client():
    _prepare_env()
    from app.db import init_db
    from app.main import app

    init_db()
    return TestClient(app)


def _signup(client: TestClient, email: str, password: str = "correct-horse", name: str = "Ada"):
    return client.post(
        "/api/auth/signup",
        json={"email": email, "password": password, "display_name": name, "share_consent": True},
    )


def test_starboard_css_braces_are_balanced():
    css = CSS.read_text(encoding="utf-8")
    assert css.count("{") == css.count("}")
    assert css.count("{") > 0
    assert ".sb-home-login" in css
    assert ".sb-auth-card" in css
    assert ".sb-sky-stars" in css


def test_unauthenticated_root_and_login_serve_the_app_shell():
    client = _client()
    for path in ("/", "/login"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "text/html" in response.headers["content-type"]
        assert 'id="root"' in response.text
        assert "Host key" not in response.text


def test_signup_signin_invalid_password_session_and_logout():
    client = _client()
    created = _signup(client, "home-login@example.test", name="SkyWatcher")
    assert created.status_code == 200, created.text
    token = created.json()["token"]
    assert token
    me = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["user"]["display_name"] == "SkyWatcher"

    client.post("/api/auth/logout")
    bad = client.post("/api/auth/login", json={"email": "home-login@example.test", "password": "wrong-password"})
    assert bad.status_code == 401
    assert "match" in bad.json()["detail"].lower()

    named = client.post("/api/auth/login", json={"email": "SkyWatcher", "password": "correct-horse", "remember": True})
    assert named.status_code == 200, named.text
    session = named.json()["token"]
    restored = client.get("/api/me", headers={"Authorization": f"Bearer {session}"})
    assert restored.status_code == 200

    out = client.post("/api/auth/logout")
    assert out.status_code == 200
    assert client.get("/api/me").status_code == 401


def test_login_source_has_epic_home_copy_and_auth_tabs():
    source = (MOBILE / "src" / "EpicHomeLogin.tsx").read_text(encoding="utf-8") + (MOBILE / "src" / "loginHero.ts").read_text(encoding="utf-8")
    index = (MOBILE / "app" / "index.tsx").read_text(encoding="utf-8")
    login = (MOBILE / "app" / "login.tsx").read_text(encoding="utf-8")
    assert "One sky. Many telescopes." in source
    assert "Sign In" in source and "Create Account" in source
    assert "login-toggle-password" in source
    assert "Remember me" in source
    assert "Forgot password?" in source
    assert "EpicHomeLogin" in index and "hasValidSession" in index
    assert "EpicHomeLogin" in login
    assert "welcome-signin" not in index
    assert "login_hero_desktop.webp" in source
    assert "login_hero_mobile.webp" in source
    css = CSS.read_text(encoding="utf-8")
    assert "rgba(13, 24, 35, 0.78)" in css


def _shot_dir(tmp_path: Path) -> Path:
    """Screenshot folder: STARPARTY_TEST_ARTIFACTS, else /opt/cursor/artifacts when writable, else tmp_path."""
    candidates = []
    override = os.environ.get("STARPARTY_TEST_ARTIFACTS", "").strip()
    if override:
        candidates.append(Path(override))
    candidates.append(Path("/opt/cursor/artifacts"))
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write-probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return candidate
        except OSError:
            continue
    fallback = tmp_path / "shots"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


@pytest.mark.skipif(os.environ.get("STARPARTY_SKIP_BROWSER") == "1", reason="browser checks skipped")
def test_browser_renders_epic_home_login_and_completes_auth_cycle(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    import socket
    import subprocess
    import sys
    import time
    import urllib.request

    _prepare_env()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(Path(__file__).resolve().parents[1]), env.get("PYTHONPATH", "")]
    ).rstrip(os.pathsep)
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(Path(__file__).resolve().parents[1]),
        env=env,
    )
    origin = f"http://127.0.0.1:{port}"
    deadline = time.time() + 25
    started = False
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        try:
            urllib.request.urlopen(origin + "/api/health", timeout=1)
            started = True
            break
        except Exception:
            time.sleep(0.1)
    assert started, "login test server did not start"
    shots = _shot_dir(tmp_path)
    try:
        with playwright.sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(origin + "/", wait_until="networkidle")
            page.wait_for_selector("[data-testid=auth-card]", timeout=20000)
            assert page.locator("text=One sky. Many telescopes.").count() >= 1
            assert page.locator("[data-testid=starboard-home]").count() == 0
            page.goto(origin + "/login", wait_until="networkidle")
            page.wait_for_selector("[data-testid=login-email]")
            page.fill("[data-testid=login-email]", "nobody@example.test")
            page.fill("[data-testid=login-password]", "bad-password")
            page.click("[data-testid=login-submit]")
            page.wait_for_selector("[data-testid=login-error]")
            page.click("[data-testid=auth-tab-signup]")
            page.fill("[data-testid=signup-name]", "Nova")
            page.fill("[data-testid=signup-email]", "nova-home@example.test")
            page.fill("[data-testid=signup-password]", "correct-horse")
            page.fill("[data-testid=signup-confirm]", "correct-horse")
            page.check("[data-testid=signup-consent]")
            page.click("[data-testid=signup-submit]")
            page.wait_for_url(lambda url: "/login" not in url and "/signup" not in url, timeout=20000)
            page.goto(origin + "/")
            page.wait_for_function(
                "() => document.body.innerText.includes('Tonight') || document.body.innerText.includes('Nova') || !!document.querySelector('[data-testid=starboard-home]')",
                timeout=20000,
            )
            page.evaluate("() => fetch('/api/auth/logout', {method:'POST', credentials:'include'})")
            page.evaluate("() => { localStorage.removeItem('st_token'); }")
            page.goto(origin + "/login")
            page.wait_for_selector("[data-testid=auth-card]")
            for width, height, name in ((1920, 1080, "home-login-1920"), (1280, 800, "home-login-1280"), (393, 852, "home-login-393")):
                page.set_viewport_size({"width": width, "height": height})
                page.goto(origin + "/login", wait_until="networkidle")
                page.wait_for_selector("[data-testid=auth-card]")
                page.screenshot(path=str(shots / f"{name}.png"), full_page=False)
                box = page.locator("[data-testid=login-submit]").bounding_box()
                assert box is not None
                assert box["y"] + box["height"] <= height + 80
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
