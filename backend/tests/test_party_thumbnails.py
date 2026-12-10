import io
import time
from types import SimpleNamespace

import numpy as np
from PIL import Image, PngImagePlugin

from app import party_thumbnails
from app.engine.session import StackSession
from app.models import Party, PartyMember
from test_live_party_accumulator import record_sub
from test_party_multi import env  # noqa: F401


def wait_for_thumbnail(path, version):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        header, _ = party_thumbnails.cached(path)
        if header.get("version") == version:
            return
        time.sleep(0.025)
    raise AssertionError(f"thumbnail version {version} did not publish")


def test_thumbnail_after_real_preview_throttled_and_membership_checked(env, tmp_path, monkeypatch):
    client, party_id, auth, Session, root = env
    monkeypatch.setattr(party_thumbnails, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setenv("LIVE_THUMBNAIL_INTERVAL_SECONDS", "1")
    stack = StackSession.create(root / "000000000001", session_id="000000000001", party_id=party_id, live={"write_outputs": False})
    stack.join("a")
    url = f"/api/parties/{party_id}/thumbnail.webp"

    # An unstacked first-look image still uses the catalog placeholder.
    frame = np.random.default_rng(14).random((56, 64, 3), dtype=np.float32)
    stack.write_preview(frame)
    assert client.get(url).status_code == 404
    assert client.get("/api/parties?status=open").json()["parties"][0]["thumbnail_url"] is None

    record_sub(stack, "one", "a", frame, 1)
    version = stack.live_preview()["version"]
    wait_for_thumbnail(party_thumbnails.cache_path(party_id), version)
    assert client.get("/api/parties?status=open").json()["parties"][0]["thumbnail_url"].startswith(url)
    assert client.get("/api/parties/discover").json()["parties"][0]["thumbnail_url"].startswith(url)
    first = client.get(url)
    assert first.status_code == 200
    assert first.headers["content-type"] == "image/webp"
    assert Image.open(io.BytesIO(first.content)).format == "WEBP"
    condition = {"If-None-Match": first.headers["etag"]}
    assert client.get(url, headers=condition).status_code == 304

    record_sub(stack, "two", "a", frame[::-1].copy(), 1)
    version = stack.live_preview()["version"]
    assert client.get(url, headers=condition).status_code == 304
    wait_for_thumbnail(party_thumbnails.cache_path(party_id), version)
    assert client.get(url, headers=condition).status_code == 200

    with Session.begin() as db:
        party = db.get(Party, party_id)
        party.visibility = "invite"
    assert client.get(url, headers=condition).status_code == 404
    assert client.get(url, headers=auth["Amy"]).status_code == 404
    assert client.get(url, headers=auth["Justin"]).status_code == 200
    with Session.begin() as db:
        party = db.get(Party, party_id)
        party.visibility = "unlisted"
        member = db.query(PartyMember).filter_by(party_id=party_id, user_id=2).one_or_none()
        if member is None:
            db.add(PartyMember(party_id=party_id, user_id=2, role="spectator", join_status="active"))
    assert client.get(url, headers=auth["Amy"]).status_code == 200


def test_encode_resizes_and_strips_image_metadata():
    text = PngImagePlugin.PngInfo()
    text.add_text("Site", "Synthetic Observatory")
    exif = Image.Exif()
    exif[270] = "Synthetic Observatory"
    exif[34853] = {1: "N", 2: (0.0, 0.0, 0.0), 3: "E", 4: (0.0, 0.0, 0.0)}
    raw = io.BytesIO()
    Image.new("RGB", (960, 480), "#366294").save(raw, "PNG", pnginfo=text, exif=exif)
    raw.seek(0)
    with Image.open(raw) as image:
        assert image.getexif().get_ifd(34853)
        webp = party_thumbnails.encode(image)
    with Image.open(io.BytesIO(webp)) as image:
        assert image.size == (480, 240)
        assert not image.getexif()
        assert not {"exif", "xmp", "icc_profile", "Site"} & image.info.keys()
    assert b"Synthetic Observatory" not in webp


def test_cards_in_browser(env, tmp_path, monkeypatch):
    """Exercise the shipped web bundle and optionally capture PR evidence."""
    import os
    from pathlib import Path
    import socket
    import threading

    import pytest
    import uvicorn
    from fastapi.staticfiles import StaticFiles
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app import party_routes
    from app.webapp import WEBAPP_DIR, register_spa

    playwright = pytest.importorskip("playwright.sync_api")
    client, party_id, auth, Session, root = env
    monkeypatch.setattr(party_thumbnails, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    # The browser fetches the active and public lists concurrently.
    engine = create_engine(f"sqlite:///{tmp_path / 'browser.sqlite'}")
    source = Session.kw["bind"].raw_connection()
    destination = engine.raw_connection()
    try:
        source.driver_connection.backup(destination.driver_connection)
    finally:
        source.close()
        destination.close()
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(party_routes, "session", Session)
    app = client.app
    app.mount("/static", StaticFiles(directory=WEBAPP_DIR.parent), name="static")
    app.add_api_route("/api/me", lambda: {"user": {"display_name": "Demo Observer"}})
    assert register_spa(app)
    stack_id = "000000000001"
    stack = StackSession.create(root / stack_id, session_id=stack_id, party_id=party_id, live={"write_outputs": False})
    stack.join("fixture")
    with Session.begin() as db:
        db.get(Party, party_id).name = "Pleiades Preview"
    client.post("/api/parties", json={"name": "Whirlpool Session", "target": {"name": "M51"}}, headers=auth["Justin"]).raise_for_status()

    with socket.socket() as listener, playwright.sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists() and not os.getenv("SP_THUMBNAIL_BROWSER"):
            pytest.skip("Chromium is not installed")
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{listener.getsockname()[1]}"
        try:
            browser = pw.chromium.launch(executable_path=os.getenv("SP_THUMBNAIL_BROWSER"), args=["--no-sandbox"])
            desktop = browser.new_context(viewport={"width": 1440, "height": 900},
                                          extra_http_headers={"X-StarParty-Desktop": "1"})
            desktop.add_cookies([{"name": "st_session", "value": auth["Justin"]["Authorization"].split()[1], "url": base}])
            page = desktop.new_page()
            page.goto(base)
            card = page.locator(".sb-live-card").filter(has_text="Pleiades Preview")
            card.get_by_text("Target illustration").wait_for()

            # A synthetic star field with blue reflection nebulosity, processed through Live View.
            rng = np.random.default_rng(31)
            y, x = np.mgrid[-1:1:420j, -1.5:1.5:720j]
            clouds = np.exp(-2 * (x**2 + y**2)) * (0.25 + 0.15 * np.sin(12*x + 4*y) ** 2)
            frame = rng.normal(0.15, 0.005, (*x.shape, 3)).astype(np.float32)
            frame += clouds[..., None] * np.array([0.14, 0.42, 0.85], dtype=np.float32)
            for sx, sy, brightness in rng.uniform([-1.5, -1, 0.01], [1.5, 1, 1], (160, 3)):
                width = 0.004 + brightness * 0.004
                frame += (brightness**3 * np.exp(-((x - sx)**2 + (y - sy)**2) / (2 * width**2)))[..., None]
            record_sub(stack, "first", "fixture", frame, 1)
            wait_for_thumbnail(party_thumbnails.cache_path(party_id), stack.live_preview()["version"])

            page.reload()
            photo = card.locator('[data-testid="live-stack-thumbnail"]')
            photo.wait_for()
            page.wait_for_function("document.querySelector('[data-testid=live-stack-thumbnail]').naturalWidth > 0")
            assert page.locator(".sb-live-card").get_by_text("Target illustration", exact=True).count() == 1
            output = os.getenv("SP_THUMBNAIL_SCREENSHOTS")
            if output:
                page.screenshot(path=f"{output}/desktop-1440.png")

            mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            mobile.goto(base + "/party")
            mobile.get_by_test_id("live-stack-thumbnail").wait_for()
            mobile.wait_for_function("document.querySelector('[data-testid=live-stack-thumbnail] img')?.naturalWidth > 0")
            if output:
                mobile.screenshot(path=f"{output}/mobile-390.png")

            page.goto(base + "/settings")
            page.get_by_role("button", name="Red night mode").click()
            page.goto(base)
            photo.wait_for()
            with Image.open(io.BytesIO(photo.screenshot())) as image:
                red, green, blue = image.convert("RGB").split()
                assert red.getextrema()[1] > 0
                assert green.getextrema() == blue.getextrema() == (0, 0)
            if output:
                page.screenshot(path=f"{output}/night-1440.png")
            browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            engine.dispose()
