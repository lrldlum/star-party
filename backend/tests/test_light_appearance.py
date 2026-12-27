"""Light / Dark / System appearance override layer stays additive and keeps live canvases dark."""

from __future__ import annotations

from pathlib import Path

from app.webapp import DESKTOP_STYLE, index_html

ROOT = Path(__file__).resolve().parents[2]
CSS = ROOT / "backend" / "app" / "static" / "starboard" / "light_overrides.css"


def test_light_overrides_css_braces_are_balanced() -> None:
    text = CSS.read_text(encoding="utf-8")
    assert text.count("{") == text.count("}")
    assert 'data-theme="light"' in text
    assert "prefers-color-scheme: light" in text
    assert "#FFFFFF" in text
    assert "#C86A12" in text
    assert "#03060a" in text
    assert "html.night" in text
    assert ".sb-party-card" in text
    assert ".sb-concept-chat" in text
    assert '[data-testid="live-stage"]' in text
    assert ".sb-browse-filters select" in text
    assert ".sb-concept.og-live .insp" in text
    assert "#root:has(.sb-browse) .sb-nav" in text
    # The live page chrome must not be forced to the canvas black.
    assert '[data-testid="starboard-live"]' not in text
    assert '[data-testid="live-dashboard"]' not in text


def test_desktop_shell_loads_light_overrides() -> None:
    assert "light_overrides.css" in DESKTOP_STYLE
    html = index_html(desktop=True)
    assert "light_overrides.css" in html
    plain = index_html(desktop=False)
    assert "sp-appearance" in plain or "light_overrides.css" in plain
