"""Frames tab geometry in the shipped stylesheet. Checks boxes, not how the picture looks."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

CSS = Path(__file__).resolve().parents[1] / "app" / "static" / "starboard" / "starboard.css"

PAGE = """<!doctype html>
<html><head>
<meta charset="utf-8">
<link rel="stylesheet" href="{css}">
<style>
  html, body, #root {{ margin: 0; height: 100%; background: #080f1c; }}
  #root {{ display: flex; min-height: 0; }}
  .stack-standin {{ width: 100%; height: 100%; background: #102033; }}
</style>
</head><body>
<div id="root">
<nav class="sb-nav" aria-label="Star Party"><div class="sb-brand"><strong>Star Party</strong></div>
<a aria-current="page"><span>Star Parties</span></a></nav>
<main class="sb-page sb-live sb-frames-fill" data-testid="live-layout-frames-fill-window" data-frames-mode="{mode}">
  <header class="sb-live-head"><div><h1>Orion <span class="sb-live-pill">Live</span></h1><p>Waiting for the first preview</p></div>
  <div class="sb-live-actions"><span class="sb-chip">online</span><button class="sb-button" type="button">Pause preview</button><button class="sb-button sb-primary" type="button">Invite</button><a class="sb-button">Add subs</a><button class="sb-button" type="button">Status</button><button class="sb-button" type="button">Frame list</button><button class="sb-button" type="button">Chat</button></div></header>
  <div class="sb-live-tabs" role="tablist">
    <button class="sb-button" type="button" data-testid="live-tab-dashboard">Dashboard</button>
    <button class="sb-button" type="button" aria-selected="true" data-testid="live-tab-frames">Frames</button>
    <button class="sb-button" type="button" data-testid="live-tab-timeline">Timeline</button>
  </div>
  <div class="sb-live-tools" data-testid="live-tools">
    <button class="sb-button" type="button" aria-pressed="true">Global</button>
    <button class="sb-button" type="button" aria-pressed="true">Personal</button>
    <button class="sb-button" type="button">Coverage</button>
    <button class="sb-button" type="button" aria-pressed="true">Raw</button>
    <button class="sb-button" type="button">Processed</button>
    <button class="sb-button" type="button">Show everyone's frames</button>
    <select aria-label="Rig"><option>Rig</option></select>
    <select aria-label="Filter"><option>Filter</option></select>
    <select aria-label="Channel"><option>Channel</option></select>
  </div>
  <div class="sb-cal-bar" data-testid="starboard-saved-picks">
    <strong data-testid="live-cal-t1">Your rig</strong>
    <span data-testid="saved-pick-badges">Darks · Bias</span>
    <span class="sb-warn-chip" data-testid="coordinates-missing-warning">No coordinates - not checked against the target</span>
  </div>
  <div class="sb-live-layout {layout}">
    <section class="sb-frames-main">
      <div class="sb-live-stage sb-frames-picture" data-testid="live-stage"><div class="sb-live-transform"><img data-testid="live-image" alt="" src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='2400' height='3600'%3E%3Crect width='100%25' height='100%25' fill='%23102033'/%3E%3C/svg%3E" /></div></div>
      {bottom}
    </section>
    {side}
  </div>
</main>
</div></body></html>
"""

CHAT = """<aside class="sb-live-chat" data-testid="live-chat"><h2>Chat</h2>
<ul><li>First note</li><li>Second note</li><li>Third note</li><li>Fourth note</li></ul>
<form><label for="sb-chat">Message</label><input id="sb-chat"><button class="sb-button sb-primary" id="send" type="submit">Send</button></form></aside>"""


def _html(mode: str) -> str:
    bottom = CHAT if mode == "bottom" else ""
    side = CHAT if mode == "side" else ""
    layout = "sb-frames-side" if mode == "side" else "sb-frames-stack"
    return PAGE.format(css=CSS.as_uri(), mode=mode, layout=layout, bottom=bottom, side=side)


def _box(page, selector: str) -> dict:
    box = page.locator(selector).bounding_box()
    assert box is not None, selector
    return box


@pytest.fixture
def browser():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as pw:
        launched = pw.chromium.launch(headless=True)
        try:
            yield launched
        finally:
            launched.close()


def _open(browser, tmp_path: Path, width: int, height: int, mode: str):
    path = tmp_path / f"frames-{width}.html"
    path.write_text(_html(mode), encoding="utf-8")
    page = browser.new_page(viewport={"width": width, "height": height})
    page.goto(path.as_uri())
    return page


@pytest.mark.parametrize("height", [768, 700])
def test_full_frames_page_keeps_send_inside_1024(browser, tmp_path, height):
    """Toolbar and filter rows are on the page. Send stays inside the viewport without scrolling."""
    page = _open(browser, tmp_path, 1024, height, "bottom")
    try:
        page.evaluate("window.scrollTo(0, 0)")
        send = _box(page, "#send")
        assert send["y"] + send["height"] <= height
        assert send["x"] >= 0 and send["x"] + send["width"] <= 1024
        field = _box(page, "#sb-chat")
        assert field["y"] + field["height"] <= height
        tab = _box(page, "[data-testid=live-tab-timeline]")
        assert tab["y"] + tab["height"] <= _box(page, "[data-testid=live-chat] h2")["y"] + 1
        assert _box(page, "[data-testid=live-tools]")["height"] > 0
        assert page.locator("[aria-label=Filter]").count() == 1
        _assert_badge_sits_above_the_picture(page, 1024, height)
        _assert_image_inside(page, 1024, height)
    finally:
        page.close()


def test_frames_picture_dominates_at_1920(browser, tmp_path):
    page = _open(browser, tmp_path, 1920, 1080, "side")
    try:
        stage = _box(page, "[data-testid=live-stage]")
        send = _box(page, "#send")
        assert stage["width"] >= 1200
        assert stage["width"] * stage["height"] > 1920 * 1080 * 0.45
        assert send["x"] + send["width"] <= 1920
        assert stage["x"] + stage["width"] <= send["x"]
        _assert_badge_sits_above_the_picture(page, 1920, 1080)
        _assert_image_inside(page, 1920, 1080)
    finally:
        page.close()


DIALOG = """<div class="sb-close-layer" data-testid="close-confirm"><div class="sb-close-dialog" role="dialog" aria-labelledby="close-title"><h2 id="close-title">Close this party?</h2><p>It leaves the live list and stops taking joins and subs. Stacks, frames, final images, and member data stay.</p><div class="sb-row"><button class="sb-button" type="button" data-testid="close-cancel">Keep it open</button><button class="sb-button sb-primary" type="button" data-testid="close-confirm-yes">Close party</button></div></div></div>"""


def test_close_confirm_and_closed_state_fit_at_1024(browser, tmp_path):
    """The confirm dialog and the closed line stay inside a 1024x768 Frames window, and Send still does too."""
    page = _open(browser, tmp_path, 1024, 768, "bottom")
    try:
        page.locator(".sb-live-head p").evaluate(
            """node => {
              node.dataset.testid = "party-closed-state";
              node.replaceChildren();
              const label = node.ownerDocument.createElement("span");
              label.className = "sb-closed";
              label.dataset.testid = "party-closed-label";
              label.textContent = "Closed";
              node.append(label, " Ended Dec 14, 2026, 3:30 AM. Stacks and frames are kept. ");
              const button = node.ownerDocument.createElement("button");
              button.className = "sb-button";
              button.type = "button";
              button.dataset.testid = "reopen-party";
              button.textContent = "Reopen party";
              node.append(button);
            }""",
        )
        page.locator(".sb-live-actions").evaluate(
            "(node) => node.insertAdjacentHTML('afterbegin', '<button class=\"sb-button\" type=\"button\" data-testid=\"close-party\">Close party</button>')",
        )
        page.locator("body").evaluate("(body, html) => body.insertAdjacentHTML('beforeend', html)", DIALOG)
        width, height = 1024, 768
        send = _box(page, "#send")
        assert send["y"] + send["height"] <= height
        assert send["x"] + send["width"] <= width
        for selector in (
            "[data-testid=close-party]",
            "[data-testid=close-confirm] .sb-close-dialog",
            "[data-testid=close-cancel]",
            "[data-testid=close-confirm-yes]",
            "[data-testid=party-closed-state]",
            "[data-testid=reopen-party]",
        ):
            box = _box(page, selector)
            assert box["width"] > 0 and box["height"] > 0, selector
            assert box["x"] >= -1 and box["y"] >= -1, selector
            assert box["x"] + box["width"] <= width + 1, selector
            assert box["y"] + box["height"] <= height + 1, selector
    finally:
        page.close()


def _assert_image_inside(page, width: int, height: int) -> None:
    stage = _box(page, "[data-testid=live-stage]")
    image = _box(page, "[data-testid=live-image]")
    assert image["width"] > 8 and image["height"] > 8
    assert image["x"] >= stage["x"] - 1
    assert image["y"] >= stage["y"] - 1
    assert image["x"] + image["width"] <= stage["x"] + stage["width"] + 1
    assert image["y"] + image["height"] <= stage["y"] + stage["height"] + 1
    assert image["x"] >= -1 and image["y"] >= -1
    assert image["x"] + image["width"] <= width + 1
    assert image["y"] + image["height"] <= height + 1


def _assert_badge_sits_above_the_picture(page, width: int, height: int) -> None:
    """The saved-pick bar and the coordinates warning sit above the picture and inside the window."""
    bar = _box(page, "[data-testid=starboard-saved-picks]")
    warn = _box(page, "[data-testid=coordinates-missing-warning]")
    stage = _box(page, "[data-testid=live-stage]")
    assert bar["height"] > 0 and warn["height"] > 0
    assert bar["y"] + bar["height"] <= stage["y"] + 1
    assert warn["y"] + warn["height"] <= stage["y"] + 1
    assert bar["x"] >= 0 and bar["x"] + bar["width"] <= width
    assert warn["x"] >= 0 and warn["x"] + warn["width"] <= width
    assert bar["y"] + bar["height"] <= height
    assert warn["y"] >= bar["y"]


def _shot_dir(tmp_path: Path) -> Path:
    preferred = Path("/opt/cursor/artifacts")
    try:
        preferred.mkdir(parents=True, exist_ok=True)
        probe = preferred / ".write-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return preferred
    except OSError:
        fallback = tmp_path / "shots"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


@pytest.mark.parametrize(
    "width,height,mode",
    [
        (1024, 768, "bottom"),
        (1024, 700, "bottom"),
        (1920, 1080, "side"),
        (1024, 768, "none"),
        (1024, 700, "none"),
        (1920, 1080, "none"),
    ],
)
def test_live_image_stays_inside_the_stage_with_chat_open_or_collapsed(browser, tmp_path, width, height, mode):
    page = _open(browser, tmp_path, width, height, mode)
    try:
        _assert_image_inside(page, width, height)
        _assert_badge_sits_above_the_picture(page, width, height)
        if mode != "none":
            send = _box(page, "#send")
            assert send["y"] + send["height"] <= height
            assert send["x"] >= 0 and send["x"] + send["width"] <= width
    finally:
        page.close()


ROOM = Path(__file__).resolve().parents[2] / "mobile"


def _bundle_live_room(tmp_path: Path) -> Path:
    out = tmp_path / "live-room.js"
    subprocess.run(
        ["node", "test/build_live_room.mjs", str(out)],
        cwd=ROOM,
        check=True,
    )
    return out


def _room_page(tmp_path: Path, bundle: Path) -> Path:
    page = tmp_path / "live-room.html"
    page.write_text(
        f"""<!doctype html>
<html><head>
<meta charset="utf-8">
<meta name="starparty-local-host" content="1">
<link rel="stylesheet" href="{CSS.as_uri()}">
<style>
html, body {{ margin: 0; height: 100%; background: #080f1c; }}
body {{ overflow: hidden; }}
#root {{ display: flex; height: 100%; flex: 1; min-height: 0; }}
</style>
</head><body>
<div id="root"></div>
<script>
window.__STARPARTY_TEST_ROLE = new URLSearchParams(location.search).get("role") || "host";
window.fetch = async (input) => {{
  const url = String(input);
  const small = url.includes("/live/display");
  if (small || url.includes("/views/")) {{
    const canvas = document.createElement("canvas");
    canvas.width = small ? 624 : 1500;
    canvas.height = small ? 417 : 1000;
    const pen = canvas.getContext("2d");
    pen.fillStyle = "#102033";
    pen.fillRect(0, 0, canvas.width, canvas.height);
    pen.strokeStyle = "#21dce8";
    pen.lineWidth = 16;
    pen.strokeRect(12, 12, canvas.width - 24, canvas.height - 24);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
    return new Response(blob, {{ status: 200, headers: {{ "Content-Type": "image/png" }} }});
  }}
  return new Response("{{}}", {{ status: 404, headers: {{ "Content-Type": "application/json" }} }});
}};
</script>
<script src="{bundle.as_uri()}"></script>
</body></html>
""",
        encoding="utf-8",
    )
    return page


def _open_room(browser, html: Path, width: int, height: int, role: str):
    page = browser.new_page(viewport={"width": width, "height": height})
    page.goto(html.as_uri() + f"?role={role}")
    page.wait_for_selector("[data-testid=live-image]", timeout=10000)
    page.locator("[data-testid=live-more]").click()
    page.locator("[data-testid=live-tab-frames]").click()
    page.wait_for_function(
        "() => { const node = document.querySelector('[data-testid=live-image]'); return node && node.naturalWidth > 0; }",
        timeout=10000,
    )
    toggle = page.locator("[data-testid=live-chat-toggle]")
    if toggle.get_attribute("aria-expanded") != "true":
        toggle.click()
    page.wait_for_selector("[data-testid=live-chat]")
    page.wait_for_selector("[data-testid=coordinates-missing-warning]")
    return page


def _overlaps(a: dict, b: dict) -> bool:
    return not (
        a["x"] + a["width"] <= b["x"] + 1
        or b["x"] + b["width"] <= a["x"] + 1
        or a["y"] + a["height"] <= b["y"] + 1
        or b["y"] + b["height"] <= a["y"] + 1
    )


def _painted(page) -> dict:
    return page.locator("[data-testid=live-image]").evaluate(
        """node => {
          const box = node.getBoundingClientRect();
          const css = getComputedStyle(node);
          const scale = Math.min(box.width / node.naturalWidth, box.height / node.naturalHeight);
          return {
            w: node.naturalWidth * scale,
            h: node.naturalHeight * scale,
            fit: css.objectFit,
            naturalW: node.naturalWidth,
            naturalH: node.naturalHeight,
            boxW: box.width,
            boxH: box.height,
            x: box.x,
            y: box.y,
          };
        }"""
    )


def _assert_real_picture(page, width: int, height: int) -> dict:
    stage = _box(page, "[data-testid=live-stage]")
    shown = _painted(page)
    assert shown["fit"] == "contain"
    assert abs(shown["boxW"] - stage["width"]) <= 2
    assert abs(shown["boxH"] - stage["height"]) <= 2
    assert shown["w"] >= width * 0.55, shown
    assert shown["h"] >= height * 0.50, shown
    assert abs((shown["w"] / shown["h"]) - (shown["naturalW"] / shown["naturalH"])) < 0.02
    box = {"x": shown["x"], "y": shown["y"], "width": shown["boxW"], "height": shown["boxH"]}
    if width <= 1100:
        chrome = _box(page, ".sb-live-chrome")
        assert chrome["height"] <= 90
        if page.locator("[data-testid=desktop-sidebar]").count():
            nav = _box(page, "[data-testid=desktop-sidebar]")
            assert nav["width"] <= 64
        else:
            top = _box(page, "[data-testid=desktop-topnav]")
            assert top["height"] <= 112 and top["width"] >= width * 0.7
    chat = _box(page, "[data-testid=live-chat]")
    assert chat["x"] >= box["x"] + box["width"] - 1
    send = _box(page, "[data-testid=live-chat-send]")
    assert send["y"] + send["height"] <= chat["y"] + chat["height"] + 2
    assert send["y"] >= chat["y"] + chat["height"] * 0.5
    chip = page.locator("[data-testid=stack-look-chip]")
    chip_box = _box(page, "[data-testid=stack-look-chip]")
    assert chip_box["x"] + chip_box["width"] <= width
    title = chip.get_attribute("title") or ""
    assert title.startswith("Stretch set by host")
    style = chip.evaluate(
        """node => {
          const css = getComputedStyle(node);
          return { ellipsis: css.textOverflow, wrap: css.whiteSpace, overflow: css.overflow };
        }"""
    )
    assert style["ellipsis"] == "ellipsis" and style["wrap"] == "nowrap" and style["overflow"] in {"hidden", "clip"}
    return box


def _slider_names(page) -> list[dict]:
    return page.locator("[data-testid=stack-look-sliders] label span").evaluate_all(
        """nodes => nodes.map(node => ({
          text: node.textContent,
          clipped: node.scrollWidth > node.clientWidth + 1
        }))"""
    )


def _move_saturation(page) -> None:
    page.locator("[aria-label=Saturation]").evaluate(
        """el => {
          const set = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
          set.call(el, "1.4");
          el.dispatchEvent(new Event("input", { bubbles: true }));
          el.dispatchEvent(new Event("change", { bubbles: true }));
        }"""
    )
    page.wait_for_function(
        "() => document.querySelector('[data-testid=live-image]')?.naturalWidth === 624",
        timeout=8000,
    )


def _after_slider(page, width: int, height: int) -> dict:
    page.locator("[data-testid=stack-look-toggle]").click()
    page.wait_for_selector("[data-testid=stack-look-sliders]")
    _move_saturation(page)
    shown = _assert_real_picture(page, width, height)
    names = _slider_names(page)
    texts = [row["text"] for row in names]
    assert "Stretch strength" in texts
    assert "Colour calibration" in texts
    assert "Noise reduction" in texts
    assert all(not row["clipped"] for row in names), names
    assert not _overlaps(_box(page, "[data-testid=stack-look-sliders]"), shown)
    return shown


def test_the_real_live_room_keeps_the_picture_dominant(browser, tmp_path):
    """The shipped StarboardLive tree, nav included, at 1024x768 and 1280x800."""
    shots = _shot_dir(tmp_path)
    bundle = _bundle_live_room(tmp_path)
    html = _room_page(tmp_path, bundle)
    host = _open_room(browser, html, 1024, 768, "host")
    try:
        collapsed = _assert_real_picture(host, 1024, 768)
        assert host.locator("[data-testid=stack-look-sliders]").count() == 0
        host.screenshot(path=str(shots / "live-host-1024x768-chat-collapsed.png"))
        opened = _after_slider(host, 1024, 768)
        assert abs(opened["width"] - collapsed["width"]) <= 2
        assert abs(opened["height"] - collapsed["height"]) <= 2
        host.screenshot(path=str(shots / "live-host-1024x768-after-slider.png"))
        host.locator("[data-testid=stack-look-close]").click()
        assert host.locator("[data-testid=stack-look-sliders]").count() == 0
        host.locator("[data-testid=stack-look-toggle]").click()
        host.wait_for_selector("[data-testid=stack-look-sliders]")
        host.locator("#sb-chat").focus()
        host.wait_for_selector("[data-testid=stack-look-sliders]", state="detached")
        host.locator("[data-testid=stack-look-toggle]").click()
        host.wait_for_selector("[data-testid=stack-look-sliders]")
        host.locator("[data-testid=live-chat-toggle]").click()
        host.wait_for_selector("[data-testid=stack-look-sliders]", state="detached")
        assert host.locator("[data-testid=live-badge]").count() == 1
        # RC v5 portals the More panel and mounts its actions only while it is open.
        host.locator("[data-testid=live-more]").click()
        host.wait_for_selector("[data-testid=live-pause]")
        assert host.locator("[data-testid=live-pause]").count() == 1
        assert host.locator("[data-testid=live-invite]").count() == 1
        assert host.locator("[data-testid=live-status]").count() == 1
        host.locator("[data-testid=close-party]").click()
        host.locator("[data-testid=close-confirm-yes]").click()
        host.wait_for_selector("[data-testid=live-badge]", state="detached", timeout=2000)
        assert host.locator("[data-testid=close-party]").count() == 0
    finally:
        host.close()
    wide = _open_room(browser, html, 1280, 800, "host")
    try:
        before = _assert_real_picture(wide, 1280, 800)
        after = _after_slider(wide, 1280, 800)
        assert abs(after["width"] - before["width"]) <= 2
        assert abs(after["height"] - before["height"]) <= 2
        wide.screenshot(path=str(shots / "live-host-1280x800-after-slider.png"))
    finally:
        wide.close()
    guest = _open_room(browser, html, 1024, 768, "guest")
    try:
        _assert_real_picture(guest, 1024, 768)
        assert guest.locator("[data-testid=stack-look-toggle]").count() == 0
        assert guest.locator("[data-testid=stack-look-sliders]").count() == 0
        assert guest.locator("[data-testid=live-pause]").count() == 0
        assert guest.locator("[data-testid=live-invite]").count() == 0
        assert guest.locator("[data-testid=live-status]").count() == 0
        guest.screenshot(path=str(shots / "live-participant-1024x768-chip.png"))
    finally:
        guest.close()
