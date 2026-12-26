"""Starboard CSS structure checks (QA F-1: an unclosed @media block hid the #102 catalog grid above 1024 px)."""
import re
from pathlib import Path

import pytest

CSS_PATH = Path(__file__).resolve().parents[1] / "app" / "static" / "starboard" / "starboard.css"


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _blocks(css: str):
    """Yield (selector_or_at_rule, body, ancestors) for every block, tracking nesting."""
    css = _strip_comments(css)
    stack = []
    buf = ""
    out = []
    for ch in css:
        if ch == "{":
            stack.append(buf.strip())
            buf = ""
        elif ch == "}":
            head = stack.pop() if stack else None
            out.append((head, buf, list(stack)))
            buf = ""
        else:
            buf += ch
    return out, len(stack), css


def test_starboard_css_braces_are_balanced():
    css = _strip_comments(CSS_PATH.read_text(encoding="utf-8"))
    assert css.count("{") == css.count("}"), (css.count("{"), css.count("}"))
    _, unclosed, _ = _blocks(CSS_PATH.read_text(encoding="utf-8"))
    assert unclosed == 0


def test_target_catalog_grid_rule_is_not_trapped_in_a_media_query():
    blocks, _, _ = _blocks(CSS_PATH.read_text(encoding="utf-8"))
    grid = [b for b in blocks if b[0] == ".sb-target-grid"]
    assert grid, ".sb-target-grid rule missing"
    head, body, ancestors = grid[0]
    assert "display: grid" in body
    assert not any(a.startswith("@media") for a in ancestors), ancestors


def test_target_catalog_grid_computes_display_grid_at_1920px():
    playwright = pytest.importorskip("playwright.sync_api")
    html = (
        "<!doctype html><html><head><style>"
        + CSS_PATH.read_text(encoding="utf-8")
        + "</style></head><body><div class='sb-target-picker'><div class='sb-target-grid' data-testid='catalog-grid'>"
        + "".join("<button class='sb-target-card'><span class='sb-target-card-body'>M%d</span></button>" % i for i in range(6))
        + "</div></div></body></html>"
    )
    import shutil

    with playwright.sync_playwright() as p:
        exe = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        try:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe else p.chromium.launch()
        except Exception as exc:  # no browser available in this environment
            pytest.skip(f"Chromium unavailable: {exc}")
        try:
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.set_content(html)
            style = page.evaluate(
                "() => { const g = getComputedStyle(document.querySelector('.sb-target-grid'));"
                " return {display: g.display, cols: g.gridTemplateColumns}; }"
            )
            assert style["display"] == "grid", style
            assert len(style["cols"].split()) >= 2, style
            page.set_viewport_size({"width": 1024, "height": 768})
            assert page.evaluate("() => getComputedStyle(document.querySelector('.sb-target-grid')).display") == "grid"
        finally:
            browser.close()
