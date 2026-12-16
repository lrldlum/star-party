"""Windows live dashboard: three zones, the image stays largest, chat dock and drawer."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright

CSS = Path(__file__).resolve().parents[1] / "app" / "static" / "starboard" / "starboard.css"
ROOM = Path(__file__).resolve().parents[2] / "mobile"
SOURCE = ROOM / "src" / "starboard" / "LiveDashboard.tsx"


def _bundle(tmp_path: Path) -> Path:
    out = tmp_path / "live-room.js"
    subprocess.run(["node", "test/build_live_room.mjs", str(out)], cwd=ROOM, check=True)
    return out


def _page(tmp_path: Path, bundle: Path, fixture: bool) -> Path:
    page = tmp_path / ("dashboard-populated.html" if fixture else "dashboard-empty.html")
    flag = 'window.__STARPARTY_DASH_FIXTURE = "populated";' if fixture else ""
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
window.__STARPARTY_TEST_ROLE = new URLSearchParams(location.search).get("role") || "host";
{flag}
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


def _zone_area(page, testid: str) -> float:
    box = page.locator(f"[data-testid={testid}]").bounding_box()
    assert box and box["width"] > 20 and box["height"] > 20, box
    return box["width"] * box["height"]


def _painted(page) -> dict:
    page.wait_for_function(
        "() => { const node = document.querySelector('[data-testid=live-image]'); return node && node.naturalWidth > 0; }"
    )
    return page.locator("[data-testid=live-image]").evaluate(
        """node => {
          const box = node.getBoundingClientRect();
          const scale = Math.min(box.width / node.naturalWidth, box.height / node.naturalHeight);
          return {width: node.naturalWidth * scale, height: node.naturalHeight * scale, boxWidth: box.width, boxHeight: box.height};
        }"""
    )


def test_the_dashboard_source_does_not_embed_the_concept_art():
    text = SOURCE.read_text(encoding="utf-8")
    for sample in ("Pinwheel", "Maya", "DeepSkyCam", "21.4 hr", "286.6"):
        assert sample not in text


def test_dashboard_zones_keep_the_image_largest_and_chat_follows_the_width(tmp_path):
    bundle = _bundle(tmp_path)
    html = _page(tmp_path, bundle, fixture=True)
    empty = _page(tmp_path, bundle, fixture=False)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        host = browser.new_page(viewport={"width": 1024, "height": 768})
        host.goto(html.as_uri() + "?role=host")
        host.wait_for_selector("[data-testid=dash-zone-image]")
        host.locator("[data-testid=dash-target]").filter(has_text="NGC 2244").wait_for()
        host.wait_for_selector("[data-testid=live-image]")
        assert host.locator("[data-testid=dash-zone-filters]").count() == 1
        assert host.locator("[data-testid=dash-zone-rigs]").count() == 1
        assert "NGC 2244" in (host.locator("[data-testid=dash-target]").inner_text())
        assert host.locator("[data-testid=status-imaging]").count() >= 1
        assert "Imaging" in host.locator("[data-testid=status-imaging]").first.inner_text()
        image = _zone_area(host, "dash-zone-image")
        assert image > _zone_area(host, "dash-zone-filters")
        assert image > _zone_area(host, "dash-zone-rigs")
        fit = host.locator("[data-testid=live-image]").evaluate("node => getComputedStyle(node).objectFit")
        assert fit == "contain"
        painted = _painted(host)
        assert painted["width"] >= 640 and painted["height"] >= 420, painted
        picture = host.locator("[data-testid=live-image]").bounding_box()
        assert picture and picture["y"] + picture["height"] <= 768, picture
        shell = host.locator("[data-testid=desktop-shell]")
        reached = host.evaluate(
            """() => {
              const shell = document.querySelector('[data-testid=desktop-shell]');
              const filters = document.querySelector('[data-testid=dash-zone-filters]');
              const rigs = document.querySelector('[data-testid=dash-zone-rigs]');
              const card = document.querySelector('[data-testid=desktop-card]');
              if (!shell || !filters || !rigs) return null;
              const scrollable = shell.scrollHeight > shell.clientHeight + 20;
              const show = (zone) => {
                const top = zone.getBoundingClientRect().top - shell.getBoundingClientRect().top + shell.scrollTop;
                shell.scrollTop = top;
                const box = zone.getBoundingClientRect();
                const frame = shell.getBoundingClientRect();
                return box.top >= frame.top - 2 && box.top < frame.bottom - 8;
              };
              const filtersSeen = show(filters);
              const rigsSeen = show(rigs);
              shell.scrollTop = 0;
              return {scrollable, filtersSeen, rigsSeen, scrollHeight: shell.scrollHeight, clientHeight: shell.clientHeight, cardClips: card ? getComputedStyle(card).overflowY : ""};
            }"""
        )
        assert reached["scrollable"], reached
        assert reached["filtersSeen"] and reached["rigsSeen"], reached
        for label in ("Dashboard", "Frames", "Timeline", "Global", "Personal", "Coverage", "Raw", "Processed", "Chat", "More"):
            control = host.locator("button, summary").filter(has_text=label).first
            box = control.bounding_box()
            assert box and box["height"] >= 24 and box["width"] >= 24, (label, box)
            assert 0 <= box["y"] and box["y"] + box["height"] <= 768, (label, box)
            assert control.inner_text().strip() == label
        host.locator("[data-testid=live-chat-toggle]").click()
        host.wait_for_selector("[data-testid=dash-chat-drawer]")
        assert host.locator("[data-testid=live-dashboard]").get_attribute("data-chat") == "drawer"
        assert host.locator("[data-testid=live-pause]").count() == 0 or host.locator("[data-testid=live-more]").count() == 1
        host.locator("[data-testid=live-more]").click()
        assert host.locator("[data-testid=live-pause]").count() == 1
        host.close()

        wide = browser.new_page(viewport={"width": 1920, "height": 1080})
        wide.goto(html.as_uri() + "?role=host")
        wide.locator("[data-testid=dash-zone-rigs]").get_by_text("North pier").wait_for()
        wide_image = _zone_area(wide, "dash-zone-image")
        assert wide_image > _zone_area(wide, "dash-zone-filters")
        assert wide_image > _zone_area(wide, "dash-zone-rigs")
        assert wide.locator("[data-testid=live-dashboard]").get_attribute("data-layout") == "columns"
        wide.locator("[data-testid=live-chat-toggle]").click()
        wide.wait_for_selector("[data-testid=live-chat]")
        assert wide.locator("[data-testid=live-dashboard]").get_attribute("data-chat") == "dock"
        chat = wide.locator("[data-testid=live-chat]").bounding_box()
        assert chat and 280 <= chat["width"] <= 340
        wide.close()

        guest = browser.new_page(viewport={"width": 1024, "height": 768})
        guest.goto(html.as_uri() + "?role=guest")
        guest.wait_for_selector("[data-testid=live-dashboard]")
        guest.locator("[data-testid=live-more]").click()
        assert guest.locator("[data-testid=live-pause]").count() == 0
        assert guest.locator("[data-testid=live-invite]").count() == 0
        assert guest.locator("[data-testid=live-status]").count() == 0
        guest.close()

        blank = browser.new_page(viewport={"width": 1280, "height": 800})
        blank.goto(empty.as_uri() + "?role=host")
        blank.wait_for_selector("[data-testid=dash-zone-rigs]")
        assert "Waiting for the first sub." in blank.locator("[data-testid=dash-zone-rigs]").inner_text()
        assert "No filter totals yet." in blank.locator("[data-testid=dash-zone-filters]").inner_text()
        blank.close()
        browser.close()
