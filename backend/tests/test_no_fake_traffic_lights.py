"""Production chrome must not draw fake macOS traffic-light window buttons."""

from __future__ import annotations

from pathlib import Path

from app.dashboard_page import render_view, sample_view

ROOT = Path(__file__).resolve().parents[2]
PROD_ROOTS = [
    ROOT / "backend" / "app" / "static" / "host",
    ROOT / "backend" / "app" / "static" / "dashboard",
    ROOT / "backend" / "app" / "static" / "starboard",
    ROOT / "backend" / "app" / "static" / "webapp",
    ROOT / "host" / "web" / "static",
    ROOT / "mobile" / "src",
    ROOT / "mobile" / "app",
]
FORBIDDEN = ("#FF5F57", "#FEBC2E", "#28C840", 'class="dots"', "class='dots'")


def test_production_chrome_has_no_fake_macos_traffic_lights() -> None:
    hits: list[str] = []
    for root in PROD_ROOTS:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if path.suffix.lower() not in {".html", ".css", ".js", ".tsx", ".ts"}:
                continue
            if "_expo" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for token in FORBIDDEN:
                if token in text:
                    hits.append(f"{path.relative_to(ROOT)}:{token}")
    html = render_view(sample_view("host"), kind="windows", red=False)
    for token in FORBIDDEN:
        if token in html:
            hits.append(f"dashboard:{token}")
    assert "window-caption" in html
    assert 'data-win="minimize"' in html
    assert 'data-win="close"' in html
    assert hits == []
