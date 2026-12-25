"""Windows 1.0.3.4: goals menu labels stay one line and the 1024 menu does not scroll."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright

CSS = Path(__file__).resolve().parents[1] / "app" / "static" / "starboard" / "starboard.css"
ROOM = Path(__file__).resolve().parents[2] / "mobile"


def _bundle(tmp_path: Path) -> Path:
    out = tmp_path / "live-room.js"
    subprocess.run(["node", "test/build_live_room.mjs", str(out)], cwd=ROOM, check=True)
    return out


def _page(tmp_path: Path, bundle: Path) -> Path:
    page = tmp_path / "dashboard-goals.html"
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


def test_goals_menu_labels_stay_single_line_and_fit_1024(tmp_path):
    bundle = _bundle(tmp_path)
    html = _page(tmp_path, bundle)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1024, "height": 768})
        page.goto(html.as_uri() + "?role=host")
        page.wait_for_selector("[data-testid=live-more]")
        page.locator("[data-testid=live-more]").click()
        page.wait_for_selector("[data-testid=live-more-menu]")
        page.wait_for_selector("[data-testid=filter-goals]")
        report = page.evaluate(
            """() => {
              const menu = document.querySelector('[data-testid=live-more-menu]');
              const labels = [...document.querySelectorAll('[data-testid=filter-goals] .sb-goal-label span, [data-testid=filter-goals] .sb-goal-title')];
              const box = menu.getBoundingClientRect();
              return {
                scrollHeight: menu.scrollHeight,
                clientHeight: menu.clientHeight,
                overflowY: getComputedStyle(menu).overflowY,
                fits: box.top >= 0 && box.bottom <= window.innerHeight + 1 && box.left >= 0 && box.right <= window.innerWidth + 1,
                labels: labels.map((node) => {
                  const style = getComputedStyle(node);
                  return {
                    text: node.textContent.trim(),
                    height: node.getBoundingClientRect().height,
                    lineHeight: parseFloat(style.lineHeight) || parseFloat(style.fontSize),
                    fontSize: parseFloat(style.fontSize),
                    whiteSpace: style.whiteSpace,
                    wrap: node.getClientRects().length > 1 || node.scrollWidth > node.clientWidth + 2,
                  };
                }),
              };
            }"""
        )
        assert report["scrollHeight"] <= report["clientHeight"], report
        assert report["fits"], report
        assert report["labels"], report
        for label in report["labels"]:
            if not label["text"]:
                continue
            assert label["fontSize"] >= 12, label
            assert label["whiteSpace"] == "nowrap", label
            assert label["wrap"] is False, label
            assert label["height"] <= max(label["lineHeight"], label["fontSize"]) + 4, label
        overlaps = page.evaluate(
            """() => {
              const rows = [...document.querySelectorAll('[data-testid=filter-goals] .sb-goal-label')];
              return rows.map((row) => {
                const label = row.querySelector('span');
                const input = row.querySelector('input');
                if (!label || !input) return { missing: true };
                const a = label.getBoundingClientRect();
                const b = input.getBoundingClientRect();
                const overlap = !(a.right <= b.left + 0.5 || b.right <= a.left + 0.5 || a.bottom <= b.top + 0.5 || b.bottom <= a.top + 0.5);
                return { text: label.textContent.trim(), overlap, labelRight: a.right, inputLeft: b.left, minWidth: getComputedStyle(label).minWidth };
              });
            }"""
        )
        assert overlaps, overlaps
        for row in overlaps:
            assert not row.get("missing"), row
            assert row["overlap"] is False, row
            assert row["labelRight"] <= row["inputLeft"] + 0.5, row
        browser.close()


def test_session_stats_labels_and_values_do_not_overlap(tmp_path):
    bundle = _bundle(tmp_path)
    html = _page(tmp_path, bundle)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for width, height in ((1920, 1080), (1024, 768)):
            page = browser.new_page(viewport={"width": width, "height": height})
            page.goto(html.as_uri() + "?role=host")
            page.wait_for_selector("[data-testid=dash-zone-stats]")
            report = page.evaluate(
                """() => {
                  const rows = [...document.querySelectorAll('[data-testid=dash-zone-stats] .sb-concept-stat-row')];
                  return rows.map((row) => {
                    const label = row.querySelector('em');
                    const value = row.querySelector('strong');
                    const a = label.getBoundingClientRect();
                    const b = value.getBoundingClientRect();
                    const overlap = !(a.right <= b.left + 0.5 || b.right <= a.left + 0.5 || a.bottom <= b.top + 0.5 || b.bottom <= a.top + 0.5);
                    return { label: label.textContent.trim(), value: value.textContent.trim(), overlap, labelBox: a, valueBox: b };
                  });
                }"""
            )
            assert len(report) == 5, report
            for row in report:
                assert row["overlap"] is False, (width, height, row)
            page.close()
        browser.close()


def test_join_card_catalog_caption_stays_above_the_title(tmp_path):
    html = tmp_path / "join-card.html"
    html.write_text(
        f"""<!doctype html>
<html><head>
<meta charset="utf-8">
<link rel="stylesheet" href="{CSS.as_uri()}">
<style>
html, body {{ margin: 0; background: #07111b; color: #f2f6fc; }}
.sb-party-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 16px; padding: 16px; }}
</style>
</head><body>
<div class="sb-party-grid">
  <article class="sb-party-card" data-testid="join-card-art">
    <div class="sb-party-card-art">
      <figure class="sb-target-art">
        <img alt="" src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='320' height='160'%3E%3Crect width='320' height='160' fill='%23c45a8a'/%3E%3C/svg%3E">
        <figcaption>Catalog illustration</figcaption>
      </figure>
    </div>
    <div class="sb-party-card-body"><h2>Solo rig night</h2></div>
  </article>
  <article class="sb-party-card" data-testid="join-card-placeholder">
    <div class="sb-party-card-art">
      <figure class="sb-target-art sb-target-placeholder">
        <span>NGC 2244</span>
        <figcaption>No preview photo</figcaption>
      </figure>
    </div>
    <div class="sb-party-card-body"><h2>Rosette east</h2></div>
  </article>
</div>
</body></html>
""",
        encoding="utf-8",
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for width, height in ((1920, 1080), (1024, 768)):
            page = browser.new_page(viewport={"width": width, "height": height})
            page.goto(html.as_uri())
            report = page.evaluate(
                """() => [...document.querySelectorAll('.sb-party-card')].map((card) => {
                  const caption = card.querySelector('figcaption');
                  const title = card.querySelector('h2');
                  const art = card.querySelector('.sb-party-card-art');
                  const cap = caption.getBoundingClientRect();
                  const head = title.getBoundingClientRect();
                  const banner = art.getBoundingClientRect();
                  return {
                    title: title.textContent.trim(),
                    caption: caption.textContent.trim(),
                    fontSize: parseFloat(getComputedStyle(caption).fontSize),
                    captionBottom: cap.bottom,
                    titleTop: head.top,
                    artBottom: banner.bottom,
                    insideArt: cap.bottom <= banner.bottom + 0.5 && cap.top >= banner.top - 0.5,
                    clear: cap.bottom <= head.top + 0.5,
                  };
                })"""
            )
            assert len(report) == 2, report
            for row in report:
                assert row["fontSize"] >= 12, (width, height, row)
                assert row["insideArt"] is True, (width, height, row)
                assert row["clear"] is True, (width, height, row)
                assert row["captionBottom"] <= row["titleTop"] + 0.5, (width, height, row)
            page.close()
        browser.close()
