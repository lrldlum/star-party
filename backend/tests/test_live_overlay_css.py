"""Live FOV/Frames overlay must fill the stack picture, not shrink to the 20px icon size."""

from __future__ import annotations

from pathlib import Path

import pytest

CSS = Path(__file__).resolve().parents[1] / "app" / "static" / "starboard" / "starboard.css"


def test_starboard_css_braces_are_balanced():
    text = CSS.read_text(encoding="utf-8")
    assert text.count("{") == text.count("}")
    assert ".sb-page svg.sb-live-overlay { width: 100%; height: 100%; }" in text


def test_live_overlay_svg_fills_the_stage(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    html = tmp_path / "overlay.html"
    html.write_text(
        f"""<!doctype html>
<html><head>
<meta charset="utf-8">
<link rel="stylesheet" href="{CSS.as_uri()}">
<style>
  html, body, #root {{ margin: 0; height: 100%; }}
  .sb-live-stage {{ width: 640px; height: 360px; }}
</style>
</head><body>
<div id="root">
  <main class="sb-page sb-live">
    <div class="sb-live-stage sb-frames-picture" data-testid="live-stage">
      <div class="sb-live-transform">
        <svg class="sb-live-overlay" data-testid="live-overlay" viewBox="0 0 640 360"></svg>
      </div>
    </div>
    <svg data-testid="icon-svg"></svg>
  </main>
</div>
</body></html>
""",
        encoding="utf-8",
    )
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 800, "height": 600})
            page.goto(html.as_uri())
            overlay = page.locator("[data-testid=live-overlay]").bounding_box()
            icon = page.locator("[data-testid=icon-svg]").bounding_box()
            stage = page.locator("[data-testid=live-stage]").bounding_box()
            assert overlay is not None and stage is not None and icon is not None
            # The stage border is 1px; the overlay fills the picture, not the 20px icon size.
            assert overlay["width"] >= stage["width"] - 4
            assert overlay["height"] >= stage["height"] - 4
            assert overlay["width"] > 100 and overlay["height"] > 100
            assert icon["width"] == pytest.approx(20, abs=1)
            assert icon["height"] == pytest.approx(20, abs=1)
        finally:
            browser.close()
