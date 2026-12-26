"""Settings tab: left-aligned desktop layout, balanced Starboard CSS, and location save."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import party_routes, profile_routes
from app.db import Base
from app.models import User
from app.security import user_token

ROOT = Path(__file__).resolve().parents[2]
CSS = Path(__file__).resolve().parents[1] / "app" / "static" / "starboard" / "starboard.css"
STARBOARD = ROOT / "mobile" / "src" / "StarboardSettings.tsx"
PHONE = ROOT / "mobile" / "src" / "PhoneSettings.tsx"
ROUTE = ROOT / "mobile" / "app" / "settings.tsx"


def test_starboard_css_braces_are_balanced():
    css = CSS.read_text()
    assert css.count("{") == css.count("}")
    assert css.count("{") > 0


def test_settings_css_is_left_aligned_full_width_not_centered_home_column():
    css = CSS.read_text()
    block = css.split(".sb-settings {", 1)[1].split("}", 1)[0]
    assert "margin-inline: auto" not in block
    assert "margin: 0 auto" not in block
    assert "max-width: none" in block
    assert "text-align: left" in block
    assert ".sb-settings-grid" in css
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in css
    # Home still centers its own 1200px measure. Settings must not inherit that column.
    assert ".sb-home > *" in css
    assert "sb-home" not in STARBOARD.read_text()


def test_settings_sources_keep_existing_actions_and_sections():
    starboard = STARBOARD.read_text()
    phone = PHONE.read_text()
    route = ROUTE.read_text()
    for label in (
        "Account & Profile",
        "Observing Location",
        "Host & Connection / Rig Settings",
        "Display Preferences",
        "Session & Sign Out",
        "About & Legal",
        "Advanced",
        "Host dashboard",
        "Tonight",
        "Sky",
        "Bortle",
        "Fields",
        "Red night mode",
        "Sign Out",
        "/api/me/location",
    ):
        assert label in starboard, label
    assert 'className="sb-page sb-settings"' in starboard
    assert "PhoneSettings" in route
    assert "StarboardSettings" in route
    assert '=== "desktop"' in route
    assert "settings-save-location" in phone
    assert "parseCoord" in phone
    assert 'href="/fields"' not in phone
    assert "/settings" in (ROOT / "mobile" / "src" / "PhoneTabBar.tsx").read_text()
    assert ".sb-page .sb-settings-alert" in CSS.read_text()


@pytest.fixture()
def api(monkeypatch):
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(profile_routes, "session", Session)
    monkeypatch.setattr(party_routes, "session", Session)
    db = Session()
    user = User(email="observer@example.com", password_hash="x", display_name="Observer", share_consent=True)
    db.add(user)
    db.commit()
    app = FastAPI()
    app.include_router(profile_routes.router)
    app.include_router(party_routes.router)
    client = TestClient(app)
    client.headers.update({"Authorization": f"Bearer {user_token(user.id)}"})
    yield client
    db.close()


def test_settings_location_save_round_trip(api):
    saved = api.put("/api/me/location", json={"latitude": 12.5, "longitude": -45.25})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["latitude"] == 12.5
    assert body["longitude"] == -45.25
    bad = api.put("/api/me/location", json={"latitude": 120, "longitude": 0})
    assert bad.status_code == 422


def _settings_html() -> str:
    return f"""<!doctype html>
<html><head>
<meta charset="utf-8">
<meta name="starparty-desktop" content="desktop">
<link rel="stylesheet" href="{CSS.as_uri()}">
<style>
html, body {{ margin: 0; height: 100%; background: #07111B; }}
#root {{ min-height: 100%; }}
</style>
</head><body>
<div id="root">
  <nav class="sb-nav" data-testid="desktop-sidebar"><div class="sb-brand"><strong>Star Party</strong></div>
    <a href="/settings" aria-current="page"><span>Settings</span></a>
  </nav>
  <main class="sb-page sb-settings" data-testid="starboard-settings">
    <header class="sb-settings-header"><div><h1>Settings</h1><p>Account, observing site, display, and host tools.</p></div></header>
    <div class="sb-settings-grid">
      <section class="sb-settings-card"><h2>Account & Profile</h2><p>Name and email.</p><a class="sb-button" href="/profile">Open Profile</a></section>
      <section class="sb-settings-card"><h2>Observing Location</h2>
        <form class="sb-settings-form"><label>Latitude</label><input value=""><label>Longitude</label><input value="">
        <button class="sb-button sb-primary">Save location</button></form></section>
      <section class="sb-settings-card"><h2>Host & Connection / Rig Settings</h2><a class="sb-button" href="/host/dashboard">Host dashboard</a></section>
      <section class="sb-settings-card"><h2>Stacking & Display Preferences</h2><button class="sb-button">Off</button></section>
      <section class="sb-settings-card"><h2>Observing tools</h2><a class="sb-button" href="/tonight">Tonight</a></section>
      <section class="sb-settings-card"><h2>App & About / Sign Out</h2><button class="sb-button">Sign Out</button></section>
    </div>
    <details class="sb-settings-advanced"><summary>Advanced</summary><p>Diagnostics stay tucked away.</p></details>
  </main>
</div>
</body></html>
"""


@pytest.mark.parametrize("width,height", [(1920, 1080), (1440, 900), (1280, 800), (1024, 768), (393, 852)])
def test_settings_layout_is_left_aligned_and_fits_viewport(tmp_path, width, height):
    playwright = pytest.importorskip("playwright.sync_api")
    page_path = tmp_path / f"settings-{width}.html"
    page_path.write_text(_settings_html(), encoding="utf-8")
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": height})
        page.goto(page_path.as_uri())
        page.wait_for_selector("[data-testid=starboard-settings]")
        report = page.evaluate(
            """() => {
              const settings = document.querySelector('[data-testid=starboard-settings]');
              const header = document.querySelector('.sb-settings-header');
              const grid = document.querySelector('.sb-settings-grid');
              const nav = document.querySelector('.sb-nav');
              const box = settings.getBoundingClientRect();
              const head = header.getBoundingClientRect();
              const navBox = nav.getBoundingClientRect();
              return {
                overflowX: document.documentElement.scrollWidth - window.innerWidth,
                settingsLeft: box.left,
                settingsRight: box.right,
                settingsWidth: box.width,
                headerLeft: head.left,
                navRight: navBox.right,
                navBottom: navBox.bottom,
                columns: getComputedStyle(grid).gridTemplateColumns.split(' ').length,
                textAlign: getComputedStyle(settings).textAlign,
              };
            }"""
        )
        browser.close()
    assert report["overflowX"] <= 1, report
    assert report["textAlign"] == "left"
    if width > 700:
        assert report["settingsLeft"] >= report["navRight"] - 1, report
        assert report["headerLeft"] - report["settingsLeft"] < 48, report
        # Full-width: the settings canvas uses the remaining desktop width, not a centered island.
        assert report["settingsWidth"] >= width - report["navRight"] - 2, report
        assert width - report["settingsRight"] <= 2, report
        if width >= 1024:
            assert report["columns"] == 2, report
    else:
        assert report["settingsLeft"] <= 1, report
        assert report["columns"] == 1, report
        assert report["headerLeft"] < 32, report
