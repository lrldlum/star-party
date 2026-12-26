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


def _stats_stay_inside(page):
    fit = page.evaluate(
        """() => {
          const stats = document.querySelector('[data-testid=dash-zone-stats]');
          const chat = document.querySelector('[data-testid=live-chat]');
          const label = [...stats.querySelectorAll('em')].find((node) => node.textContent.trim() === 'Session Data');
          const header = chat && chat.querySelector('header');
          if (!stats || !label || !chat || !header) return null;
          const data = label.getBoundingClientRect();
          const box = stats.getBoundingClientRect();
          const head = header.getBoundingClientRect();
          return {
            inside: data.top >= box.top - 1 && data.bottom <= box.bottom + 1,
            clear: data.bottom <= head.top + 1,
            scroll: stats.scrollHeight > stats.clientHeight + 2,
            chat: header.innerText.replace(/\\s+/g, ' ').trim(),
          };
        }"""
    )
    assert fit and fit["inside"] and fit["clear"] and not fit["scroll"], fit
    assert fit["chat"].startswith("Chat") and "Live" in fit["chat"] and not fit["chat"].startswith("•")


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
        assert host.get_by_text("Stack weight").count() >= 1
        host.locator('[data-testid="stack-weight-North pier"]').click()
        detail = host.locator('[data-testid="stack-weight-detail-North pier"]').inner_text()
        assert "Noise" in detail and "Sharpness" in detail and "Overlap" in detail
        assert "38.2%" in host.locator('[data-testid="stack-weight-North pier"]').inner_text()
        assert host.locator('[data-testid="stack-weight-sub-n1"]').count() == 1
        assert "NGC 2244" in (host.locator("[data-testid=dash-target]").inner_text())
        assert host.locator("[data-testid=status-imaging]").count() >= 1
        assert "Imaging" in host.locator("[data-testid=status-imaging]").first.inner_text()
        image = _zone_area(host, "dash-zone-image")
        assert image > _zone_area(host, "dash-zone-filters")
        assert image > _zone_area(host, "dash-zone-stats")
        fit = host.locator("[data-testid=live-image]").evaluate("node => getComputedStyle(node).objectFit")
        assert fit == "contain"
        assert host.locator("[data-testid=desktop-topnav]").count() == 1
        assert host.locator("[data-testid=desktop-sidebar]").count() == 0
        assert host.locator("[data-testid=start-imaging]").count() == 1
        assert host.get_by_text("Integration by Filter").count() == 1
        assert host.get_by_text("Session Stats").count() == 1
        _stats_stay_inside(host)
        filters = host.locator("[data-testid=dash-zone-filters]").inner_text()
        assert "1.5 hr / 6.0 hr" in filters and "25%" in filters
        assert "0.3 hr" in filters and "22%" not in filters
        assert "none" == host.locator(".sb-topnav-items a").first.evaluate("node => getComputedStyle(node).textDecorationLine")
        assert host.locator("[data-testid=live-chat] header").inner_text().replace("\n", " ").startswith("Chat")
        reached = host.evaluate(
            """() => {
              const shell = document.querySelector('[data-testid=desktop-shell]');
              const filters = document.querySelector('[data-testid=dash-zone-filters]');
              const rigs = document.querySelector('[data-testid=dash-zone-rigs]');
              const card = document.querySelector('[data-testid=desktop-card]');
              if (!shell || !filters || !rigs) return null;
              const scrollable = shell.scrollHeight > shell.clientHeight + 8;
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
        assert reached["filtersSeen"] and reached["rigsSeen"], reached
        assert host.locator("[data-testid=live-dashboard]").get_attribute("data-layout") == "columns"
        assert host.locator("[data-testid=live-dashboard]").get_attribute("data-chat") == "dock"
        host.locator("[data-testid=live-more]").click()
        assert host.locator("[data-testid=live-pause]").count() == 1
        host.close()

        wide = browser.new_page(viewport={"width": 1920, "height": 1080})
        wide.goto(html.as_uri() + "?role=host")
        wide.locator("[data-testid=dash-zone-rigs]").get_by_text("North pier").wait_for()
        wide_image = _zone_area(wide, "dash-zone-image")
        assert wide_image > _zone_area(wide, "dash-zone-filters")
        assert wide_image > _zone_area(wide, "dash-zone-stats")
        assert wide.locator("[data-testid=live-dashboard]").get_attribute("data-layout") == "columns"
        assert wide.locator("[data-testid=live-chat]").count() == 1
        assert wide.locator("[data-testid=live-dashboard]").get_attribute("data-chat") == "dock"
        chat = wide.locator("[data-testid=live-chat]").bounding_box()
        assert chat and 280 <= chat["width"] <= 340
        _stats_stay_inside(wide)
        wide.close()

        guest = browser.new_page(viewport={"width": 1024, "height": 768})
        guest.goto(html.as_uri() + "?role=guest")
        guest.wait_for_selector("[data-testid=live-dashboard]")
        guest.locator("[data-testid=live-more]").click()
        assert guest.locator("[data-testid=live-pause]").count() == 0
        assert guest.locator("[data-testid=live-invite]").count() == 0
        assert guest.locator("[data-testid=live-status]").count() == 0
        assert guest.locator("[data-testid=start-imaging]").count() == 0
        guest.close()

        blank = browser.new_page(viewport={"width": 1280, "height": 800})
        blank.goto(empty.as_uri() + "?role=host")
        blank.wait_for_selector("[data-testid=dash-zone-rigs]")
        assert "Waiting for the first sub." in blank.locator("[data-testid=dash-zone-rigs]").inner_text()
        assert "No filter totals yet." in blank.locator("[data-testid=dash-zone-filters]").inner_text()
        blank.close()
        browser.close()
