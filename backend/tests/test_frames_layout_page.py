"""Frames tab geometry in the shipped stylesheet. Checks boxes, not how the picture looks."""

from __future__ import annotations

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


def _look_block(open_panel: bool, chip: str, sliders: str) -> str:
    toggle = ""
    body = ""
    if open_panel:
        toggle = '<button class="sb-button" type="button" data-testid="stack-look-toggle" aria-expanded="true">Hide look</button>'
        body = f'<div data-testid="stack-look-sliders"><div class="sb-look-grid">{sliders}</div><div class="sb-look-actions"><button class="sb-button" type="button" data-testid="stack-look-reset">Reset</button><span>Preview only. Masters stay as they are.</span></div></div>'
    state = "true" if open_panel else "false"
    return (
        f'<section class="sb-look" data-open="{state}" data-testid="stack-look">'
        f'<div class="sb-look-head">{toggle}'
        f'<span class="sb-chip sb-look-chip" data-testid="stack-look-chip">{chip}</span></div>{body}</section>'
    )


def _slider(label: str, value: str, current: str) -> str:
    return (
        f'<label><span>{label}</span><strong>{value}</strong>'
        f'<input type="range" min="0" max="2" step="0.01" value="{current}" aria-label="{label}"></label>'
    )


def _sliders(saturation: str, sat_value: str) -> str:
    rows = [
        ("Stretch strength", "1.00", "1"),
        ("Black point", "0.00 %", "0"),
        ("Midtones · shadows", "0.50", "0.5"),
        ("Saturation", saturation, sat_value),
        ("Gradient", "1.00", "1"),
        ("Colour calibration", "1.00", "1"),
        ("Deconvolution", "0.60", "0.6"),
        ("Deconv iterations", "6", "6"),
        ("Star reduction", "0.45", "0.45"),
        ("Noise reduction", "0.25", "0.25"),
    ]
    return "".join(_slider(label, shown, current) for label, shown, current in rows)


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


def _open_look(browser, tmp_path: Path, look: str):
    path = tmp_path / "look.html"
    html = _html("bottom").replace('<div class="sb-live-layout', look + '<div class="sb-live-layout', 1)
    path.write_text(html, encoding="utf-8")
    page = browser.new_page(viewport={"width": 1024, "height": 768})
    page.goto(path.as_uri())
    return page


def test_sliders_fit_the_1024_live_view_and_the_picture_stays_whole(browser, tmp_path):
    """Chat stays open. The look panel is open. The picture stays inside the stage, not cropped."""
    shots = Path("/opt/cursor/artifacts")
    shots.mkdir(parents=True, exist_ok=True)
    host = _look_block(True, "Stretch set by host · sat 1.80×", _sliders("1.80×", "1.8"))
    reset = _look_block(
        True,
        "Stretch set by host · sat 1.15× · black 0.00% · mid 0.50 · gradient 1.00 · colour 1.00 · deconv 0.60/6 · stars 0.45 · noise 0.25",
        _sliders("1.15×", "1.15"),
    )
    guest = _look_block(
        False,
        "Stretch set by host · sat 1.15× · black 0.00% · mid 0.50 · gradient 1.00 · colour 1.00 · deconv 0.60/6 · stars 0.45 · noise 0.25",
        "",
    )
    pages = (
        ("live-host-1024x768-chat-sliders.png", host, True),
        ("live-host-1024x768-after-reset.png", reset, True),
        ("live-participant-1024x768-chip.png", guest, False),
    )
    for name, block, editable in pages:
        page = _open_look(browser, tmp_path, block)
        try:
            _assert_image_inside(page, 1024, 768)
            _assert_badge_sits_above_the_picture(page, 1024, 768)
            send = _box(page, "#send")
            assert send["y"] + send["height"] <= 768
            assert send["x"] + send["width"] <= 1024
            chip = _box(page, "[data-testid=stack-look-chip]")
            assert chip["width"] > 40 and chip["height"] > 8
            assert chip["y"] + chip["height"] <= 768
            if editable:
                sliders = _box(page, "[data-testid=stack-look-sliders]")
                reset_btn = _box(page, "[data-testid=stack-look-reset]")
                noise = _box(page, "[aria-label='Noise reduction']")
                assert sliders["height"] > 40
                assert reset_btn["y"] + reset_btn["height"] <= 768
                assert noise["y"] + noise["height"] <= sliders["y"] + sliders["height"] + 1
                assert page.locator("[data-testid=stack-look-sliders] input").count() == 10
            else:
                assert page.locator("[data-testid=stack-look-sliders]").count() == 0
            image = page.locator("[data-testid=live-image]")
            fit = image.evaluate("node => getComputedStyle(node).objectFit")
            assert fit == "contain"
            page.screenshot(path=str(shots / name))
        finally:
            page.close()
