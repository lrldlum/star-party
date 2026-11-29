"""Fixtures for the host page. Servers bind 127.0.0.1 and are closed afterwards."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from host.web.tests.support import load_server  # noqa: E402


@pytest.fixture
def mock():
    running = load_server().serve()
    try:
        yield running
    finally:
        running.close()


def _require_module(name: str):
    if os.environ.get("CI", "").lower() == "true":
        return __import__(name, fromlist=["*"])
    return pytest.importorskip(name)


def _release_playwright_loop() -> None:
    """Drop the loop Playwright's sync dispatcher leaves on this thread.

    The browser fixture is module-scoped so this runs when the web module
    ends, before later tests. A session-scoped browser stayed up through
    backend tests, and asyncio.run() then refused to start.
    """
    import asyncio

    try:
        running = asyncio.events._get_running_loop()
    except Exception:
        running = None
    if running is not None and not running.is_closed():
        try:
            running.stop()
        except Exception:
            pass
        try:
            asyncio.events._set_running_loop(None)
        except Exception:
            pass
    asyncio.set_event_loop(None)


@pytest.fixture(scope="module")
def browser():
    _require_module("playwright.sync_api")
    from playwright.sync_api import sync_playwright

    playwright = sync_playwright().start()
    try:
        launched = playwright.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
    except Exception as exc:
        playwright.stop()
        if os.environ.get("CI", "").lower() == "true":
            pytest.fail(f"Chromium is not available ({type(exc).__name__}: {exc})")
        pytest.skip(f"Chromium is not available ({type(exc).__name__})")
    try:
        yield launched
    finally:
        launched.close()
        playwright.stop()
        _release_playwright_loop()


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
