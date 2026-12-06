"""Browser tests for the host page against the mock API."""

from __future__ import annotations

import re
import time
from pathlib import Path

SHOTS = (
    ("searching", "Searching", False),
    ("connected", "EMMC Images", True),
    ("frames_ticking", "EMMC Images", True),
    ("reconnecting", "Next try in", False),
    ("error", "Cannot see an ASIAIR", False),
    ("disk_full", "disk is full", True),
    ("invite_revoked", "revoked", True),
    ("cpu_fallback", "stacking is using the CPU", True),
    ("metal", "Apple M1", True),
)


def _clean(url: str, secret: str) -> None:
    bare = url.split("#", 1)[0]
    if "key=" in bare or (secret and secret in bare):
        raise AssertionError("page URL still carries the host key")


def _login(env) -> None:
    # A hash-only change does not reload the document. Leave the page first.
    env.page.goto("about:blank")
    env.page.goto(f"{env.mock.base}/host/#key={env.mock.fixture_key}")
    env.page.wait_for_selector("#app-view:not([hidden])")
    _clean(env.page.url, env.mock.fixture_key)
    stored = env.page.evaluate("() => window.localStorage.length")
    if stored != 0:
        raise AssertionError("the page wrote localStorage")
    env.assert_quiet()


def _text(page, needle: str) -> None:
    page.wait_for_function(
        "(needle) => document.body.innerText.includes(needle)",
        arg=needle,
    )


def _last(env, method: str, path: str) -> dict:
    matches = [
        item
        for item in env.mock.requests()
        if item["method"] == method and item["path"] == path
    ]
    if not matches:
        raise AssertionError(f"missing {method} {path}")
    return matches[-1]["body"]


def _no_xscroll(page) -> None:
    widths = page.evaluate(
        "() => ({s: document.documentElement.scrollWidth, c: document.documentElement.clientWidth})"
    )
    if widths["s"] > widths["c"] + 1:
        raise AssertionError("page scrolls sideways")


def _shot(page, dest: Path) -> None:
    page.screenshot(path=str(dest), full_page=True)
    if dest.stat().st_size < 5000 or dest.read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError("screenshot was empty")


def _wait_images(page) -> None:
    page.wait_for_function(
        """() => {
          const preview = document.querySelector('.preview');
          const qr = document.querySelector('#lan-qr');
          return preview && preview.naturalWidth > 0 && qr && qr.naturalWidth > 0;
        }"""
    )


def test_fragment_login_clears_the_key_and_a_bad_key_stays_off_the_url(env) -> None:
    page = env.page
    page.goto(f"{env.mock.base}/host/#key=not-the-fixture")
    page.wait_for_selector("#login-error")
    if "recognized" not in page.locator("#login-error").inner_text():
        raise AssertionError("bad key did not show the plain error")
    _clean(page.url, "not-the-fixture")
    if page.locator("#app-view").get_attribute("hidden") is None:
        raise AssertionError("bad key opened the host page")
    _login(env)
    if "#" in page.url or "key=" in page.url:
        raise AssertionError("fragment was not cleared")
    env.assert_quiet()


def test_paste_login_and_logout(env) -> None:
    page = env.page
    page.goto(f"{env.mock.base}/host/")
    page.wait_for_selector("#login-lead")
    lead = page.locator("#login-lead").inner_text()
    if lead != "Open this page with the link the Star Party Host console printed":
        raise AssertionError("login instructions changed")
    page.fill("#host-key", env.mock.fixture_key)
    page.click("#login-submit")
    page.wait_for_selector("#app-view:not([hidden])")
    if page.locator("#host-key").input_value() != "":
        raise AssertionError("host key stayed in the field")
    page.click("#logout")
    page.wait_for_selector("#login-view:not([hidden])")
    page.goto(f"{env.mock.base}/host/")
    page.wait_for_selector("#login-lead")
    if page.locator("#app-view").get_attribute("hidden") is None:
        raise AssertionError("logout did not end the session")
    env.assert_quiet()


def test_login_screen_does_not_keep_polling(env) -> None:
    env.page.goto(f"{env.mock.base}/host/")
    env.page.wait_for_selector("#login-lead")
    time.sleep(2.6)
    statuses = [
        item for item in env.mock.requests() if item["path"] == "/host/api/status"
    ]
    if len(statuses) != 1 or statuses[0]["status"] != 401:
        raise AssertionError("the login screen kept polling")


def test_connect_disconnect_and_advanced_address(env) -> None:
    _login(env)
    page = env.page
    page.click("#connect")
    _text(page, "Searching")
    if _last(env, "POST", "/host/api/asiair/connect") != {"manual_host": None}:
        raise AssertionError("connect did not send a null address")
    page.locator("#asiair-advanced summary").click()
    if "folder_fallback" not in page.locator("#folder-note").inner_text():
        raise AssertionError("folder fallback note missing")
    if page.locator("input[name='share']").count() != 0:
        raise AssertionError("the page asks for a share path")
    page.fill("#manual-host", "10.0.0.1")
    page.click("#connect")
    page.wait_for_function(
        "() => document.querySelector('#asiair-address').innerText === '10.0.0.1'"
    )
    if _last(env, "POST", "/host/api/asiair/connect") != {"manual_host": "10.0.0.1"}:
        raise AssertionError("manual address was not posted")
    before = len(
        [item for item in env.mock.requests() if item["path"] == "/host/api/asiair/connect"]
    )
    page.fill("#manual-host", "10.0.0.1/EMMC")
    page.click("#connect")
    if "share path" not in page.locator("#asiair-form-error").inner_text().lower():
        raise AssertionError("share path was not rejected in plain words")
    after = len(
        [item for item in env.mock.requests() if item["path"] == "/host/api/asiair/connect"]
    )
    if after != before:
        raise AssertionError("share path was sent to the server")
    env.mock.set_scenario("connected")
    page.reload()
    _text(page, "Connected")
    page.click("#disconnect")
    page.wait_for_function("() => document.querySelector('#asiair-badge').innerText === 'Idle'")
    if not page.locator("#connect").is_visible():
        raise AssertionError("Connect stays hidden after Disconnect")
    if _last(env, "POST", "/host/api/asiair/disconnect") != {}:
        raise AssertionError("disconnect body was not empty")
    env.assert_quiet()


def test_lan_and_tunnel_toggles_post_the_contract_bodies(env) -> None:
    _login(env)
    page = env.page
    page.wait_for_selector("#lan-address option[value='10.0.0.5']", state="attached")
    page.select_option("#lan-address", "10.0.0.5")
    page.check("#lan-toggle")
    page.wait_for_function(
        "() => document.querySelector('#lan-url').innerText.includes('10.0.0.5')"
    )
    if _last(env, "POST", "/host/api/network/lan") != {"enabled": True, "address": "10.0.0.5"}:
        raise AssertionError("LAN toggle body was wrong")
    page.wait_for_function(
        "() => document.querySelector('#lan-qr').hidden === true"
    )
    page.uncheck("#lan-toggle")
    _text(page, "LAN sharing is off.")
    if _last(env, "POST", "/host/api/network/lan") != {"enabled": False, "address": None}:
        raise AssertionError("LAN off body was wrong")
    page.check("#tunnel-toggle")
    page.wait_for_function("() => document.querySelector('#tunnel-state').innerText === 'Starting'")
    if _last(env, "POST", "/host/api/network/tunnel") != {"enabled": True}:
        raise AssertionError("tunnel on body was wrong")
    page.uncheck("#tunnel-toggle")
    page.wait_for_function("() => document.querySelector('#tunnel-state').innerText === 'Off'")
    if _last(env, "POST", "/host/api/network/tunnel") != {"enabled": False}:
        raise AssertionError("tunnel off body was wrong")
    env.mock.set_scenario("connected")
    page.reload()
    _text(page, "Up")
    if "Allow access" not in page.locator("#hint-firewall").inner_text():
        raise AssertionError("firewall hint missing")
    page.click("#tunnel-copy")
    page.wait_for_function("() => document.querySelector('#tunnel-copy').innerText === 'Copied'")
    shown = page.locator("#tunnel-url").inner_text().strip()
    if shown != env.mock.app.tunnel_url:
        raise AssertionError("tunnel URL was not shown")
    env.assert_quiet()


def test_invite_token_is_shown_once_and_revoke_deletes_it(env, shot_dir: Path) -> None:
    env.mock.set_scenario("connected")
    _login(env)
    page = env.page
    page.fill("#invite-label", "Sam")
    page.fill("#invite-ttl", "240")
    page.fill("#invite-uses", "10")
    page.click("#invite-create")
    page.wait_for_selector("#reveal-token-value")
    token = page.locator("#reveal-token-value").inner_text().strip()
    if not re.fullmatch(r"spi_[A-Za-z0-9_-]{32}", token):
        raise AssertionError("invite token format")
    if "only time" not in page.locator("#invite-reveal").inner_text().lower():
        raise AssertionError("missing one-time note")
    page.wait_for_function(
        """() => {
          const img = document.querySelector('#reveal-links img');
          return img && img.complete && img.naturalWidth > 0;
        }"""
    )
    if token in page.locator("#invite-list").inner_text():
        raise AssertionError("invite list showed the token")
    if token in page.url:
        raise AssertionError("invite token was put in the page URL")
    page.locator("#reveal-links button").first.click()
    page.wait_for_timeout(300)
    copied = page.evaluate("() => navigator.clipboard.readText()")
    link = page.locator("#reveal-links .link-text").first.inner_text().strip()
    if copied != link:
        raise AssertionError("clipboard did not receive the invite link")
    if not any("invite=" in text for text in env.mock.qr_texts()):
        raise AssertionError("invite QR was not requested")
    for width in (1280, 360):
        page.set_viewport_size({"width": width, "height": 900})
        _shot(page, shot_dir / f"invite-created-{width}.png")
        _no_xscroll(page)
    page.reload()
    page.wait_for_selector("#invite-list")
    _text(page, "Sam")
    if token in page.locator("body").inner_text():
        raise AssertionError("token survived a reload")
    page.locator("button[aria-label='Revoke invite Sam']").click()
    page.locator("button[aria-label='Click again to revoke invite Sam']").wait_for()
    page.locator("button[aria-label='Cancel revoke invite Sam']").wait_for()
    page.locator("button[aria-label='Click again to revoke invite Sam']").click()
    _text(page, "revoked")
    deletes = [item for item in env.mock.requests() if item["method"] == "DELETE"]
    if not deletes or "/host/api/invites/" not in deletes[-1]["path"]:
        raise AssertionError("revoke did not call DELETE")
    env.assert_quiet()


def test_party_save_and_stack_viewer(env) -> None:
    env.mock.set_scenario("no_party")
    _login(env)
    page = env.page
    _text(page, "No party yet")
    page.fill("#party-name", "Saturday party")
    page.fill("#party-target", "NGC 224")
    page.click("#party-save")
    _text(page, "Saturday party")
    body = _last(env, "PUT", "/host/api/party")
    if body != {"name": "Saturday party", "target": "NGC 224"}:
        raise AssertionError("party save body was wrong")
    page.wait_for_selector("a.viewer")
    if page.locator("a.viewer").get_attribute("href") != "/party/1":
        raise AssertionError("full viewer link is wrong")
    page.wait_for_function(
        "() => { const img = document.querySelector('.preview'); return img && img.naturalWidth > 0; }"
    )
    env.assert_quiet()


def test_frames_tick_and_reconnecting_countdown(env) -> None:
    env.mock.set_scenario("frames_ticking")
    _login(env)
    page = env.page
    _text(page, "EMMC Images")
    first = page.locator("#frames-pulled").inner_text()
    page.wait_for_function(
        "(previous) => document.querySelector('#frames-pulled').innerText !== previous && previous !== '—'",
        arg=first,
        timeout=8000,
    )
    stacked_first = page.locator("#frames-stacked").inner_text()
    page.wait_for_function(
        "(previous) => document.querySelector('#frames-stacked').innerText !== previous",
        arg=stacked_first,
        timeout=8000,
    )
    env.mock.set_scenario("reconnecting")
    page.reload()
    _text(page, "Next try in")
    if "Reconnecting" not in page.locator("#asiair-badge").inner_text():
        raise AssertionError("reconnecting badge missing")
    env.mock.set_scenario("error")
    page.reload()
    _text(page, "Cannot see an ASIAIR")
    page.locator("#discovery summary").click()
    if "Not found" not in page.locator("#discovery-steps").inner_text():
        raise AssertionError("discovery steps were not shown")
    env.mock.set_scenario("disk_full")
    page.reload()
    _text(page, "Nothing was deleted")
    if page.locator("#storage-meter").get_attribute("aria-valuenow") != "100":
        raise AssertionError("disk full did not fill the storage bar")
    env.mock.set_scenario("cpu_fallback")
    page.reload()
    _text(page, "cpu")
    _text(page, "stacking is using the CPU")
    env.mock.set_scenario("metal")
    page.reload()
    _text(page, "metal")
    _text(page, "Apple M1")
    if "Local Network" not in page.locator("#hint-local-network").inner_text():
        raise AssertionError("local network hint missing")
    page.locator("#dimmer").evaluate(
        "(el) => { el.value = '40'; el.dispatchEvent(new Event('input', { bubbles: true })); }"
    )
    if "dim-40" not in page.evaluate("() => document.documentElement.className"):
        raise AssertionError("brightness control did not dim the page")
    env.assert_quiet()


def test_polling_backs_off_to_ten_seconds(env) -> None:
    _login(env)
    page = env.page

    def statuses() -> list[dict]:
        return [
            item
            for item in env.mock.requests()
            if item["method"] == "GET" and item["path"] == "/host/api/status"
        ]

    deadline = time.time() + 8
    while time.time() < deadline and len(statuses()) < 2:
        time.sleep(0.05)
    found = statuses()
    if len(found) < 2:
        raise AssertionError("status did not poll twice")
    gap = found[1]["at"] - found[0]["at"]
    if not 1.4 <= gap <= 4.0:
        raise AssertionError("steady poll was not about 2s")
    mark = time.time()
    env.mock.set_scenario("status_error", keep=True)

    def failed() -> list[dict]:
        return [item for item in statuses() if item["at"] >= mark and item["status"] == 500]

    deadline = time.time() + 8
    while time.time() < deadline and not failed():
        time.sleep(0.05)
    if not failed():
        raise AssertionError("status did not fail")
    t_err = failed()[0]["at"]
    page.wait_for_selector("#reconnect:not([hidden])")
    if "Reconnecting" not in page.locator("#reconnect").inner_text():
        raise AssertionError("reconnecting banner missing")
    if "Friday party" not in page.locator("#party-line").inner_text():
        raise AssertionError("the page went blank during the error")

    def later() -> list[dict]:
        return [item for item in statuses() if item["at"] > t_err + 0.5]

    deadline = time.time() + 16
    while time.time() < deadline and not later():
        time.sleep(0.05)
    if not later():
        raise AssertionError("no poll after the error")
    delta = later()[0]["at"] - t_err
    if delta < 8 or delta > 14:
        raise AssertionError("backoff was not about 10s")
    env.assert_quiet()


def test_phone_status_bar_is_one_row(env) -> None:
    _login(env)
    page = env.page
    page.set_viewport_size({"width": 390, "height": 844})
    bar = page.locator("#statusbar")
    bar.wait_for()
    box = bar.bounding_box()
    if box is None or box["height"] > 80:
        raise AssertionError(f"status bar is {None if box is None else box['height']} px")
    env.assert_quiet()


def test_screenshots_for_each_scenario(env, shot_dir: Path) -> None:
    page = env.page
    for width in (1280, 360):
        page.set_viewport_size({"width": width, "height": 900})
        page.goto(f"{env.mock.base}/host/")
        page.wait_for_selector("#login-lead")
        _shot(page, shot_dir / f"login-{width}.png")
        _no_xscroll(page)
    _login(env)
    for name, needle, images in SHOTS:
        env.mock.set_scenario(name)
        page.reload()
        page.wait_for_selector("#app-view:not([hidden])")
        _text(page, needle)
        if name == "error":
            page.locator("#discovery summary").click()
        if images:
            _wait_images(page)
        for width in (1280, 360):
            page.set_viewport_size({"width": width, "height": 900})
            _shot(page, shot_dir / f"{name}-{width}.png")
            _no_xscroll(page)
    env.assert_quiet()
