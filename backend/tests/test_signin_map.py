"""Desktop sign-in uses the Maine map backgrounds and leaves the public site alone."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.webapp import DESKTOP_STYLE, index_html

ROOT = Path(__file__).resolve().parents[2]
STARBOARD = ROOT / "backend" / "app" / "static" / "starboard"
CSS = STARBOARD / "signin_map.css"


def test_signin_map_assets_and_css_cover_both_themes() -> None:
    dark = STARBOARD / "signin_bg_dark.jpg"
    light = STARBOARD / "signin_bg_light.jpg"
    assert dark.is_file() and dark.stat().st_size > 50_000
    assert light.is_file() and light.stat().st_size > 50_000
    text = CSS.read_text(encoding="utf-8")
    assert text.count("{") == text.count("}")
    assert "signin_bg_dark.jpg" in text
    assert "signin_bg_light.jpg" in text
    assert "background-size: cover" in text
    assert "background-position: center center" in text
    assert "light-mode" in text
    assert 'data-theme="light"' in text
    assert ".sb-home-login" in text


def test_desktop_shell_loads_the_signin_map_and_the_public_page_does_not() -> None:
    assert "signin_map.css" in DESKTOP_STYLE
    desktop = index_html(desktop=True)
    plain = index_html(desktop=False)
    assert "signin_map.css" in desktop
    assert "signin_map.css" not in plain
    assert "signin_bg_dark.jpg" not in plain


def test_desktop_signin_hides_loopback_server_line() -> None:
    desktop = index_html(desktop=True)
    plain = index_html(desktop=False)
    assert "starparty-hide-loopback-server" in desktop
    assert "127" in desktop and "localhost" in desktop
    assert "starparty-hide-loopback-server" not in plain
    source = (ROOT / "mobile" / "src" / "EpicHomeLogin.tsx").read_text(encoding="utf-8")
    helper = (ROOT / "mobile" / "src" / "loginServer.ts").read_text(encoding="utf-8")
    assert "loginServerHint" in source
    assert "loopbackServer" in helper


def test_static_signin_map_files_are_served() -> None:
    from app.main import app

    client = TestClient(app)
    for name in ("signin_map.css", "signin_bg_dark.jpg", "signin_bg_light.jpg"):
        response = client.get("/static/starboard/" + name)
        assert response.status_code == 200, name
        assert len(response.content) > 100
