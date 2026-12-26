"""True Red-Light Night Mode stays off by default and exposes a one-tap persisted toggle."""

from __future__ import annotations

from pathlib import Path

from app.dashboard_page import render_view, sample_view
from app.webapp import index_html

ROOT = Path(__file__).resolve().parents[2]


def test_starboard_day_tokens_are_unchanged_when_night_rules_are_scoped() -> None:
    css = (ROOT / "backend" / "app" / "static" / "starboard" / "starboard.css").read_text(encoding="utf-8")
    root = css.split("html.night", 1)[0]
    assert "--sb-bg: #101216;" in root
    assert "--sb-primary: #F2A65E;" in root
    assert "--sb-text: #F5F5F7;" in root
    night = css.split("html.night {", 1)[1].split("}", 1)[0]
    assert "--sb-bg: #100000;" in night
    assert "--sb-primary: #ff0000;" in night
    assert "html.night.canvas-color body { filter: none; }" in css


def test_desktop_boot_keeps_night_preference_key_and_one_tap_toggle() -> None:
    desk = index_html(desktop=True)
    start = desk.find('id="starparty-desktop-night"')
    assert start > 0
    script = desk[start:desk.find("</script>", start)]
    assert 'localStorage.getItem(KEY)==="1"' in script
    assert 'localStorage.setItem(KEY,next?"1":"0")' in script
    assert "night-mode-toggle" in script
    assert "sp-night-canvas" in script
    assert 'class="night"' not in desk.split("<body", 1)[-1][:80]


def test_host_page_has_a_one_tap_red_light_toggle() -> None:
    html = (ROOT / "host" / "web" / "static" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "host" / "web" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert 'id="night-toggle"' in html
    assert 'data-testid="night-mode-toggle"' in html
    assert "toggleNight" in script
    assert 'localStorage.setItem("sp-night"' in script


def test_dashboard_night_vision_can_inspect_canvas_colour() -> None:
    day = render_view(sample_view("host"), kind="windows", red=False)
    night = render_view(sample_view("host"), kind="windows", red=True)
    assert 'data-testid="night-vision"' in day
    assert 'data-testid="canvas-color-toggle"' in night
    assert "body.red.canvas-color{filter:none}" in night
    phone = render_view(sample_view("joiner"), kind="phone", red=True)
    assert 'data-testid="canvas-color-toggle"' in phone
