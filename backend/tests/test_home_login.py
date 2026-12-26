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


def _login(client: TestClient, ident: str, password: str = "correct-horse", remember: bool = True):
    return client.post("/api/auth/login", json={"email": ident, "password": password, "remember": remember})


def test_signup_rejects_duplicate_display_name_ignoring_case():
    client = _client()
    first = _signup(client, "delta-one@example.test", name="DeltaScope")
    assert first.status_code == 200, first.text
    for name in ("DeltaScope", "deltascope", "DELTASCOPE", "  deltascope  "):
        dup = _signup(client, f"delta-{abs(hash(name))}@example.test", name=name)
        assert dup.status_code == 409, (name, dup.status_code, dup.text)
        assert dup.json()["detail"] == "That username is already taken."
    other = _signup(client, "delta-other@example.test", name="DeltaScope2")
    assert other.status_code == 200, other.text


def test_username_login_is_case_insensitive():
    client = _client()
    created = _signup(client, "case-delta@example.test", name="CaseDeltaScope")
    assert created.status_code == 200, created.text
    client.post("/api/auth/logout")
    for ident in ("CaseDeltaScope", "casedeltascope", "CASEDELTASCOPE", " casedeltascope "):
        ok = _login(client, ident)
        assert ok.status_code == 200, (ident, ok.text)
        assert ok.json()["user"]["display_name"] == "CaseDeltaScope"
        client.post("/api/auth/logout")
    bad = _login(client, "casedeltascope", password="wrong-password")
    assert bad.status_code == 401
    assert bad.json()["detail"] == "Email or password does not match."


def test_legacy_duplicate_display_names_ask_for_email():
    client = _client()
    from sqlalchemy import select

    from app.db import session
    from app.models import User
    from app.security import hash_password

    db = session()
    try:
        for email, name, password in (
            ("legacy-a@example.test", "LegacyTwin", "alpha-password"),
            ("legacy-b@example.test", "legacytwin", "beta-password"),
        ):
            if db.scalar(select(User).where(User.email == email)) is None:
                db.add(User(email=email, password_hash=hash_password(password), display_name=name, share_consent=True))
        db.commit()
    finally:
        db.close()

    for password in ("alpha-password", "beta-password", "wrong-password"):
        res = _login(client, "LEGACYTWIN", password=password)
        assert res.status_code == 409, (password, res.status_code, res.text)
        assert res.json()["detail"] == "Several accounts use that name. Sign in with your email."
    a = _login(client, "legacy-a@example.test", password="alpha-password")
    assert a.status_code == 200, a.text
    assert a.json()["user"]["email"] == "legacy-a@example.test"
    b = _login(client, "legacy-b@example.test", password="beta-password")
    assert b.status_code == 200, b.text
    assert b.json()["user"]["email"] == "legacy-b@example.test"


def _token_storage(page):
    return page.evaluate(
        "() => ({local: localStorage.getItem('st_token'), session: sessionStorage.getItem('st_token')})"
    )


def _me_status(page):
    return page.evaluate(
        "async () => { const t = sessionStorage.getItem('st_token') || localStorage.getItem('st_token');"
        " const r = await fetch('/api/me', {credentials: 'include', headers: t ? {Authorization: 'Bearer ' + t} : {}});"
        " return r.status; }"
    )


def _sign_in_ui(page, origin, ident, password, remember):
    page.goto(origin + "/login", wait_until="networkidle")
    page.wait_for_selector("[data-testid=login-email]", timeout=20000)
    page.fill("[data-testid=login-email]", ident)
    page.fill("[data-testid=login-password]", password)
    box = page.locator("[data-testid=login-remember]")
    if remember:
        box.check()
    else:
        box.uncheck()
    assert box.is_checked() == remember
    page.click("[data-testid=login-submit]")
    page.wait_for_url(lambda url: "/login" not in url and "/signup" not in url, timeout=20000)
    page.wait_for_load_state("networkidle")


def _sign_out_ui(page, origin):
    page.evaluate(
        "async () => { await fetch('/api/auth/logout', {method: 'POST', credentials: 'include'});"
        " localStorage.removeItem('st_token'); sessionStorage.removeItem('st_token');"
        " sessionStorage.removeItem('st_token_session_only'); }"
    )


@pytest.mark.skipif(os.environ.get("STARPARTY_SKIP_BROWSER") == "1", reason="browser checks skipped")
def test_browser_remember_me_controls_persistence_across_browser_restart(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    import socket
    import subprocess
    import sys
    import time
    import urllib.request

    _prepare_env()
    client = _client()
    email = "remember-me@example.test"
    created = _signup(client, email, name="RememberMeUser")
    assert created.status_code in (200, 409), created.text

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

    exe = os.environ.get("STARPARTY_CHROME") or None
    try:
        with playwright.sync_playwright() as pw:
            launch = {"headless": True}
            if exe:
                launch["executable_path"] = exe

            # 1-3: Remember me unchecked -> session ends when the browser closes.
            profile = str(tmp_path / "profile-no-remember")
            ctx = pw.chromium.launch_persistent_context(profile, viewport={"width": 1280, "height": 800}, **launch)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                _sign_in_ui(page, origin, email, "correct-horse", remember=False)
                assert _me_status(page) == 200
                stored = _token_storage(page)
                assert not stored["local"], f"session token must not be in localStorage: {stored}"
                assert stored["session"], "session token should be kept for this browser session"
                # Reload keeps the same browser session signed in.
                page.goto(origin + "/", wait_until="networkidle")
                assert _me_status(page) == 200
            finally:
                ctx.close()

            ctx = pw.chromium.launch_persistent_context(profile, viewport={"width": 1280, "height": 800}, **launch)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(origin + "/", wait_until="networkidle")
                page.wait_for_selector("[data-testid=auth-card]", timeout=20000)
                assert page.locator("[data-testid=login-email]").count() == 1
                stored = _token_storage(page)
                assert not stored["local"] and not stored["session"], stored
                assert page.evaluate("async () => (await fetch('/api/me', {credentials: 'include'})).status") == 401
            finally:
                ctx.close()

            # 4: Remember me checked -> stays signed in across close/reopen.
            profile = str(tmp_path / "profile-remember")
            ctx = pw.chromium.launch_persistent_context(profile, viewport={"width": 1280, "height": 800}, **launch)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                _sign_in_ui(page, origin, email, "correct-horse", remember=True)
                assert _me_status(page) == 200
                stored = _token_storage(page)
                assert stored["local"], f"remembered session token should be in localStorage: {stored}"
            finally:
                ctx.close()

            ctx = pw.chromium.launch_persistent_context(profile, viewport={"width": 1280, "height": 800}, **launch)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(origin + "/", wait_until="networkidle")
                page.wait_for_function(
                    "() => !document.querySelector('[data-testid=auth-card]')",
                    timeout=20000,
                )
                assert _me_status(page) == 200
                # Sign out clears both storages.
                _sign_out_ui(page, origin)
                page.goto(origin + "/login", wait_until="networkidle")
                page.wait_for_selector("[data-testid=auth-card]", timeout=20000)
                stored = _token_storage(page)
                assert not stored["local"] and not stored["session"], stored
            finally:
                ctx.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
