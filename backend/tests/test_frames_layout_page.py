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
  <div class="sb-live-actions"><button class="sb-button" type="button">Status</button><button class="sb-button" type="button">Frame list</button><button class="sb-button" type="button">Chat</button></div></header>
  <div class="sb-live-tabs" role="tablist">
    <button class="sb-button" type="button" data-testid="live-tab-dashboard">Dashboard</button>
    <button class="sb-button" type="button" aria-selected="true" data-testid="live-tab-frames">Frames</button>
    <button class="sb-button" type="button" data-testid="live-tab-timeline">Timeline</button>
  </div>
  <div class="sb-live-layout {layout}">
    <section class="sb-frames-main">
      <div class="sb-live-stage sb-frames-picture" data-testid="live-stage"><div class="sb-live-transform"><div class="stack-standin"></div></div></div>
      {bottom}
    </section>
    {side}
  </div>
</main>
</div></body></html>
"""

CHAT = """<aside class="sb-live-chat" data-testid="live-chat"><h2>Chat</h2>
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


def test_frames_chat_fits_at_1024_and_the_tabs_stay_above_it(browser, tmp_path):
    page = _open(browser, tmp_path, 1024, 768, "bottom")
    try:
        send = _box(page, "#send")
        assert send["x"] >= 0
        assert send["x"] + send["width"] <= 1024
        field = _box(page, "#sb-chat")
        assert field["x"] + field["width"] <= send["x"]
        tab = _box(page, "[data-testid=live-tab-timeline]")
        chat = _box(page, "[data-testid=live-chat] h2")
        assert tab["y"] + tab["height"] <= chat["y"] + 1
        stage = _box(page, "[data-testid=live-stage]")
        assert stage["width"] >= 700
        assert stage["width"] * stage["height"] > 1024 * 768 * 0.28
        assert stage["x"] + stage["width"] <= 1024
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
    finally:
        page.close()
