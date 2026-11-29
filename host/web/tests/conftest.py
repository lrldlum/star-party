"""Fixtures for the host page. Servers bind 127.0.0.1 and are closed afterwards."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

from support import load_server  # noqa: E402

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def mock():
    running = load_server().serve()
    try:
        yield running
    finally:
        running.close()


@pytest.fixture(scope="session")
def browser():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright

    playwright = sync_playwright().start()
    try:
        launched = playwright.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
    except Exception as exc:
        playwright.stop()
        pytest.skip(f"Chromium is not available ({type(exc).__name__})")
    try:
        yield launched
    finally:
        launched.close()
        playwright.stop()


class PageEnv:
    def __init__(self, page, mock_server, errors: list[str], leaks: list[str]) -> None:
        self.page = page
        self.mock = mock_server
        self.errors = errors
        self.leaks = leaks

    def assert_quiet(self) -> None:
        if self.errors:
            raise AssertionError("page script error")
        if self.leaks:
            raise AssertionError("the host key leaked into a request or console line")


@pytest.fixture
def env(browser, mock):
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    try:
        context.grant_permissions(
            ["clipboard-read", "clipboard-write"],
            origin=mock.base,
        )
    except Exception:
        pass
    page = context.new_page()
    page.set_default_timeout(15000)
    errors: list[str] = []
    leaks: list[str] = []
    secret = mock.fixture_key

    def note_request(request) -> None:
        url = request.url.split("#", 1)[0]
        if secret and secret in url:
            leaks.append("request")

    def note_console(message) -> None:
        if secret and secret in message.text:
            leaks.append("console")

    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("request", note_request)
    page.on("console", note_console)
    box = PageEnv(page, mock, errors, leaks)
    try:
        yield box
    finally:
        context.close()


@pytest.fixture
def shot_dir(tmp_path: Path) -> Path:
    raw = os.environ.get("HOST_WEB_SCREENSHOT_DIR")
    dest = Path(raw).resolve() if raw else tmp_path / "screenshots"
    if dest == REPO or REPO in dest.parents:
        raise RuntimeError("HOST_WEB_SCREENSHOT_DIR must be outside the repository")
    dest.mkdir(parents=True, exist_ok=True)
    return dest
