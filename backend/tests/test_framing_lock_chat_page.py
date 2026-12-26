"""Windows Live Chat shows the full framing-lock line, and rejection reasons sit on the dashboard."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright

CSS = Path(__file__).resolve().parents[1] / "app" / "static" / "starboard" / "starboard.css"
ROOM = Path(__file__).resolve().parents[2] / "mobile"
FRAMING = (
    "Framing lock v1 (suggested settings, not a command): NGC 2244 · "
    "RA 97.900° Dec +4.900° · rotation 0.0°. The ASIAIR stays read-only."
)


def _bundle(tmp_path: Path) -> Path:
    out = tmp_path / "live-room.js"
    subprocess.run(["node", "test/build_live_room.mjs", str(out)], cwd=ROOM, check=True)
    return out


def _page(tmp_path: Path, bundle: Path, uncalibrated: bool = False) -> Path:
    page = tmp_path / "ux-live.html"
    uncal = 'window.__STARPARTY_UNCALIBRATED = "1";' if uncalibrated else ""
    page.write_text(
        f"""<!doctype html>
<html><head>
<meta charset="utf-8">
<meta name="starparty-local-host" content="1">
<link rel="stylesheet" href="{CSS.as_uri()}">
<style>
html, body {{ margin: 0; height: 100%; background: #07111b; }}
body {{ overflow: hidden; }}
#root {{ display: flex; height: 100%; flex: 1; min-height: 0; }}
</style>
</head><body>
<div id="root"></div>
<script>
window.__STARPARTY_TEST_ROLE = "host";
window.__STARPARTY_DASH_FIXTURE = "populated";
{uncal}
window.fetch = async () => {{
  const canvas = document.createElement("canvas");
  canvas.width = 1600; canvas.height = 1000;
  const pen = canvas.getContext("2d");
  pen.fillStyle = "#102033"; pen.fillRect(0, 0, 1600, 1000);
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
  return new Response(blob, {{ status: 200, headers: {{ "Content-Type": "image/png" }} }});
}};
</script>
<script src="{bundle.as_uri()}"></script>
</body></html>
""",
        encoding="utf-8",
    )
    return page


def test_dashboard_chat_and_rejected_stat_show_the_full_copy(tmp_path):
    bundle = _bundle(tmp_path)
    html = _page(tmp_path, bundle)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.goto(html.as_uri() + "?role=host")
        page.wait_for_selector("[data-testid=live-chat]")
        chat = page.locator("[data-testid=live-chat]").inner_text()
        assert FRAMING in chat
        assert "Framing lock v1" in chat
        reason = page.locator("[data-testid=last-reject-reason]")
        reason.wait_for()
        assert "different target" in reason.inner_text()
        page.locator("[data-testid=live-more]").click()
        page.locator("[data-testid=live-tab-frames]").click()
        page.wait_for_selector("[data-testid=rejected-frames]")
        frames = page.locator("[data-testid=rejected-frames]").inner_text()
        assert "trailed stars" in frames
        assert "too few stars" in frames
        assert "different target" in frames
        assert "North pier" in frames and "South pier" in frames
        browser.close()


def test_uncalibrated_badge_opens_manual_calibration(tmp_path):
    bundle = _bundle(tmp_path)
    html = _page(tmp_path, bundle, uncalibrated=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.goto(html.as_uri() + "?role=host")
        page.locator("[data-testid=live-more]").click()
        page.locator("[data-testid=live-tab-frames]").click()
        page.wait_for_selector("[data-testid=uncalibrated-badge]")
        page.locator("[data-testid=uncalibrated-badge]").click()
        page.wait_for_selector("[data-testid=uncalibrated-help]")
        assert "Your subs are stacked without flats/darks" in page.locator("[data-testid=uncalibrated-explain]").inner_text()
        assert page.locator("[data-testid=uncalibrated-add-calibration]").inner_text() == "Add calibration frames"
        browser.close()
