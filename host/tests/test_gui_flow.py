"""GUI-2 and GUI-3. A browser guest sees a live party, and a pulled frame is stacked."""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

from fastapi.testclient import TestClient

from host.contracts.types import PulledFrame
from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform

PORT = 32111


def _fits() -> bytes:
    cards = [
        "SIMPLE  =                    T",
        "BITPIX  =                    8",
        "NAXIS   =                    2",
        "NAXIS1  =                    2",
        "NAXIS2  =                    2",
        "END",
    ]
    header = "".join(card.ljust(80) for card in cards).encode("ascii")
    header += b" " * (2880 - len(header))
    data = b"\x10\x20\x30\x40" + b"\x00" * (2880 - 4)
    return header + data


def _client(tmp_path, monkeypatch):
    root = tmp_path / "home"
    data = root / "data"
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOST_MODE", "1")
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-not-the-default")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str((data / "db" / "host.sqlite").resolve()))
    monkeypatch.setenv("DATA_DIR", str(data.resolve()))
    monkeypatch.setenv("STACKS_DIR", str((data / "stacks").resolve()))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("STACK_BACKEND", "cpu")
    monkeypatch.setenv("STACK_FAKE_CUPY", "1")
    monkeypatch.setenv("BACKGROUND_INTEGRATE", "1")
    from app.config import get_settings
    get_settings.cache_clear()
    cfg = default_config()
    cfg["port"] = PORT
    cfg["disk_cap_gb"] = 0
    cfg["min_free_gb"] = 0
    save_config(root / "config.json", cfg)
    secrets = load_or_create_secrets(root / "secrets.json")
    state = build_state(
        root=root, config=cfg, secrets_data=secrets, port=PORT, platform=FakePlatform(), stubs=True,
        data_dir=data,
    )
    from app.engine_routes import router as engine_router
    from app.party_routes import router as party_router
    app = create_app(state, mount_backend=False)
    app.include_router(engine_router)
    app.include_router(party_router)
    client = TestClient(app, base_url=f"http://127.0.0.1:{PORT}")
    client.host_key = secrets["host_key"]
    client.host_state = state
    return client


def _stamp_after_party(path: Path, party: dict) -> None:
    """The puller skips a light that is not after the party start.

    A file written in the same second as ``created_at`` has an mtime that is not
    after the party, so the scan ignores it and an event wait never wakes.
    """
    stamp = float(party["created_at"]) + 2
    os.utime(path, (stamp, stamp))


def _open(client):
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    opened = client.put("/host/api/party", json={"name": "Cherry Springs", "target": "M42"})
    assert opened.status_code == 200, opened.text
    return opened.json()["party"]


def test_browser_guest_sees_a_live_party_not_ended(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    created = client.post("/host/api/invites", json={"label": "Sam", "max_uses": 2})
    assert created.status_code == 201, created.text
    joined = client.post("/join", data={"invite": created.json()["token"]}, follow_redirects=False)
    assert joined.status_code == 302, joined.text
    assert "st_session" in joined.headers.get("set-cookie", "")
    room = client.get(f"/api/parties/{party['id']}")
    assert room.status_code == 200, room.text
    body = room.json()["party"]
    assert body["viewer_signed_in"] is True
    assert body["state"] == "active"
    assert body["status"] == "live"
    page = client.get("/join", params={"invite": created.json()["token"]})
    assert page.status_code == 200
    assert "viewport" in page.text
    assert "Cherry Springs" in page.text
    assert "Join the party" in page.text


def test_connect_wires_pulled_frames_into_the_stack(tmp_path, monkeypatch):
    """GUI-3: Connect installs the in-process sink. A fake ASIAIR folder then stacks."""
    from host.asiair import create_source
    from host.asiair.tests.support import FAST, write_fits

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    folder = tmp_path / "usb" / "Autorun" / "Light" / "M42"
    light = folder / "Light_M42_60.0s_Bin1_gain100_0001.fit"
    write_fits(light, naxis1=16, naxis2=16, pattern=4)
    _stamp_after_party(light, party)
    data = tmp_path / "home" / "data"
    client.host_state.asiair = create_source(
        {**FAST, "folder_fallback": str(tmp_path / "usb"), "manual_only": True},
        FakePlatform(),
        data,
        tmp_path / "home",
    )
    connected = client.post("/host/api/asiair/connect", json={})
    assert connected.status_code == 202, connected.text
    source = client.host_state.asiair
    try:
        assert source.wait_until(lambda snap: snap.frames_pulled >= 1), "the puller did not pull a frame"
        assert client.host_state.frame_sink.wait_until_uploaded(1), "the frame was not registered"
    finally:
        source.stop()
    status = client.get("/host/api/status").json()
    assert status["ingest"]["frames_pulled"] >= 1
    assert status["ingest"]["frames_uploaded"] >= 1
    assert status["stacks"][0]["stack_id"] == party["stack_id"]
    from host.core.ingest import guest_frame_count
    assert status["ingest"]["frames_received_from_guests"] == guest_frame_count()


def test_waiting_frames_are_counted_once_and_stacked_survives(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    from host.core.ingest import HostIngest
    sink = HostIngest(client.host_state)
    client.host_state.frame_sink = sink
    body = _fits()
    path = Path(tmp_path) / "light.fits"
    path.write_bytes(body)
    frame = PulledFrame(
        local_path=path,
        name="light.fits",
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
        frame_type="light",
        remote_key="EMMC/light.fits",
        mtime=0.0,
    )
    sink.accept(frame)
    sink.accept(frame)
    waiting = sink.status()
    assert waiting.queued == 1
    from host.core.ingest import FEED_HOLD_NOTICE
    assert waiting.last_error == FEED_HOLD_NOTICE
    party = _open(client)
    deadline = time.monotonic() + 8
    drained = sink.status()
    while time.monotonic() < deadline and not (drained.queued == 0 and drained.uploaded >= 1):
        time.sleep(0.05)
        drained = sink.status()
    assert drained.queued == 0
    assert drained.uploaded >= 1
    again = client.get("/host/api/status").json()
    assert again["stacks"][0]["subs"] >= 1
    assert again["stacks"][0]["stack_id"] == party["stack_id"]
    fresh = HostIngest(client.host_state)
    client.host_state.frame_sink = fresh
    restarted = client.get("/host/api/status").json()
    assert restarted["stacks"][0]["subs"] >= 1


def test_opening_a_party_drains_held_frames_once(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    from host.core.ingest import HostIngest
    sink = HostIngest(client.host_state)
    client.host_state.frame_sink = sink
    body = _fits()
    path = Path(tmp_path) / "waiting.fits"
    path.write_bytes(body)
    frame = PulledFrame(
        local_path=path,
        name="waiting.fits",
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
        frame_type="light",
        remote_key="EMMC/waiting.fits",
        mtime=0.0,
    )
    sink.accept(frame)
    assert sink.status().queued == 1
    party = _open(client)
    deadline = time.monotonic() + 8
    drained = sink.status()
    while time.monotonic() < deadline and drained.uploaded < 1:
        time.sleep(0.05)
        drained = sink.status()
    assert drained.uploaded == 1
    again = client.put("/host/api/party", json={"name": "Cherry Springs", "target": party["target"]})
    assert again.status_code == 200
    time.sleep(0.3)
    assert sink.status().uploaded == 1


def test_preview_url_returns_a_jpeg(tmp_path, monkeypatch):
    from PIL import Image

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    out = tmp_path / "home" / "data" / "stacks" / party["stack_id"] / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), (180, 40, 40)).save(out / "preview.png")
    status = client.get("/host/api/status").json()
    url = status["stacks"][0]["preview_url"]
    assert "t=" in url
    assert "&t=" not in url.split("?", 1)[-1].replace("t=", "", 1)
    image = client.get(url + "&_=1")
    assert image.status_code == 200, image.text
    assert image.headers["content-type"].startswith("image/jpeg")
    assert image.content[:2] == b"\xff\xd8"


def test_open_party_is_migrated_and_a_guest_does_not_create_another(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from app.db import session
    from app.models import Device, Party, User
    from app.security import hash_token

    client = _client(tmp_path, monkeypatch)
    db = session()
    host = User(email="legacy-host@localhost", password_hash="!", display_name="Host", share_consent=True)
    guest = User(email="guest-legacy@localhost", password_hash="!", display_name="Browser guest", share_consent=True)
    db.add(host)
    db.add(guest)
    db.flush()
    party = Party(
        host_user_id=host.id,
        status="open",
        night_label="Old night",
        vote_closes_at=datetime.now(timezone.utc),
        name="Old night",
    )
    db.add(party)
    db.flush()
    token = "legacy-guest-token"
    db.add(Device(
        user_id=guest.id,
        name="Browser guest",
        token_hash=hash_token(token),
        invite_id="inv_legacy",
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
    ))
    db.commit()
    party_id = party.id
    db.close()
    before = client.get("/api/parties/current", headers={"Authorization": f"Bearer {token}"})
    assert before.status_code == 200, before.text
    assert before.json()["party"] is None
    db = session()
    assert db.get(Party, party_id).status == "open"
    assert db.query(Party).count() == 1
    db.close()
    assert client.host_state.invites.store.migrate_open_parties() == 1
    listed = client.get("/api/parties", params={"status": "open"}).json()["parties"]
    assert [row["id"] for row in listed] == [party_id]
    assert listed[0]["status"] == "live"
    db = session()
    assert db.query(Party).count() == 1
    assert db.get(Party, party_id).host_user_id != guest.id
    db.close()


def test_tunnel_root_is_an_html_page_and_https_cookie_is_secure(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    created = client.post("/host/api/invites", json={"label": "Sam"})
    token = created.json()["token"]
    door = client.get("/", headers={"Cf-Connecting-IP": "8.8.8.8", "Accept": "text/html"})
    assert door.status_code == 200
    assert "text/html" in door.headers["content-type"]
    assert "invite QR" in door.text
    assert "detail" not in door.text
    dead = client.get("/join", params={"invite": "spi_" + "a" * 32})
    assert "Ask the host for a new QR" in dead.text
    assert dead.text.count("Ask the host for a new QR") == 1
    assert "Join the party</button>" not in dead.text
    joined = client.post(
        "/join",
        data={"invite": token},
        headers={"X-Forwarded-Proto": "https"},
        follow_redirects=False,
    )
    assert joined.status_code == 302
    assert "secure" in joined.headers.get("set-cookie", "").lower()
    assert party["id"]


def test_guest_upload_counts_subs_and_frames_received(tmp_path, monkeypatch):
    """GUI-3b: stacks[].subs comes from the manifest, and a guest upload increments the counter."""
    import json
    import secrets

    from host.core.ingest import guest_frame_count

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    before = guest_frame_count()
    created = client.post("/host/api/invites", json={"label": "Sam", "max_uses": 2})
    assert created.status_code == 201, created.text
    token = created.json()["token"]
    guest = TestClient(client.app, base_url="http://127.0.0.1:32111")
    joined = guest.post("/join", data={"invite": token}, follow_redirects=False)
    assert joined.status_code == 302, joined.text
    body = _fits()
    upload_id = secrets.token_hex(16)
    started = guest.post(
        f"/api/stacks/{party['stack_id']}/subs/stream",
        json={"upload_id": upload_id, "filename": "light.fits", "size": len(body), "frame_type": "light"},
    )
    assert started.status_code == 200, started.text
    stream = started.json()["token"]
    appended = guest.put(
        f"/api/stacks/{party['stack_id']}/subs/stream/{stream}",
        content=body,
        headers={"Upload-Offset": "0"},
    )
    assert appended.status_code == 200, appended.text
    done = guest.post(f"/api/stacks/{party['stack_id']}/subs/stream/{stream}/complete")
    assert done.status_code in {200, 202}, done.text
    deadline = __import__("time").time() + 8
    status = {}
    while __import__("time").time() < deadline:
        status = client.get("/host/api/status").json()
        if status["stacks"] and status["stacks"][0]["subs"] >= 1:
            break
        __import__("time").sleep(0.05)
    else:
        raise AssertionError(status)
    assert status["ingest"]["frames_received_from_guests"] == before + 1
    manifest = json.loads(
        (tmp_path / "home" / "data" / "stacks" / party["stack_id"] / "manifest.json").read_text(encoding="utf-8")
    )
    subs = manifest.get("subs") or {}
    rows = subs.values() if isinstance(subs, dict) else subs
    accepted = sum(1 for sub in rows if isinstance(sub, dict) and sub.get("status") == "accepted")
    assert status["stacks"][0]["subs"] == accepted


def test_rotating_forwarded_for_does_not_reset_the_lockout(tmp_path, monkeypatch):
    """NEW-6i: uvicorn must not trust X-Forwarded-For, so rotating it shares one loopback bucket."""
    import socket
    import threading
    import urllib.error
    import urllib.request

    import uvicorn

    monkeypatch.setenv("STARPARTY_PUBLIC_PER_TOKEN", "2")
    client = _client(tmp_path, monkeypatch)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    assert port != 8741
    holder: dict = {}
    real_init = uvicorn.Server.__init__

    def _init(self, config, *args, **kwargs):
        real_init(self, config, *args, **kwargs)
        holder["server"] = self
        holder["proxy_headers"] = config.proxy_headers
        holder["forwarded_allow_ips"] = getattr(config, "forwarded_allow_ips", None)

    monkeypatch.setattr(uvicorn.Server, "__init__", _init)
    from host.core.run import serve

    thread = threading.Thread(target=lambda: serve(client.app, sock), daemon=True)
    thread.start()
    deadline = __import__("time").time() + 5
    while __import__("time").time() < deadline and not getattr(holder.get("server"), "started", False):
        __import__("time").sleep(0.02)
    server = holder["server"]
    assert holder["proxy_headers"] is False
    codes = []
    addresses = ("8.8.8.1", "1.1.1.1", "9.9.9.9", "208.67.222.222")
    try:
        for address in addresses:
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/host/api/health",
                headers={"X-Forwarded-For": address},
            )
            try:
                with urllib.request.urlopen(request, timeout=3) as response:
                    codes.append(response.status)
            except urllib.error.HTTPError as exc:
                codes.append(exc.code)
    finally:
        server.should_exit = True
        thread.join(timeout=3)
    assert codes[:2] == [200, 200], codes
    assert 429 in codes[2:], codes


def test_a_browser_gets_a_night_html_error_and_an_api_client_gets_json(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    page = client.get("/api/nope", headers={"Accept": "text/html"})
    assert page.status_code == 404
    assert "text/html" in page.headers["content-type"]
    assert "sp-night" in page.text
    assert "That page isn" in page.text
    assert "Open the host page" in page.text
    assert "No account needed" not in page.text
    api = client.get("/api/nope", headers={"Accept": "application/json"})
    assert "application/json" in api.headers["content-type"]
    assert api.json()["detail"]
    plain = client.get("/api/nope")
    assert "application/json" in plain.headers["content-type"]


def test_revoke_can_be_undone_and_the_host_says_live(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    created = client.post("/host/api/invites", json={"label": "Sam", "max_uses": 2})
    assert created.status_code == 201, created.text
    invite_id = created.json()["id"]
    gone = client.delete(f"/host/api/invites/{invite_id}")
    assert gone.status_code == 200, gone.text
    listed = client.get("/host/api/invites").json()["invites"]
    assert any(row["id"] == invite_id and row["state"] == "revoked" for row in listed)
    restored = client.post(f"/host/api/invites/{invite_id}/restore", json={})
    assert restored.status_code == 200, restored.text
    again = client.get("/host/api/invites").json()["invites"]
    assert any(row["id"] == invite_id and row["state"] == "active" for row in again)
    status = client.get("/host/api/status").json()
    assert status["party"]["status"] == "open"
    assert party["id"]


def test_undo_keeps_the_guest_signed_in_until_the_window_ends(tmp_path, monkeypatch):
    monkeypatch.setenv("STARPARTY_REVOKE_GRACE_S", "60")
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    created = client.post("/host/api/invites", json={"label": "Sam", "max_uses": 2})
    assert created.status_code == 201, created.text
    token = created.json()["token"]
    invite_id = created.json()["id"]
    guest = TestClient(client.app, base_url="http://127.0.0.1:32111")
    joined = guest.post("/join", data={"invite": token}, follow_redirects=False)
    assert joined.status_code == 302, joined.text
    room = f"/api/parties/{party['id']}"
    assert guest.get(room).json()["party"]["viewer_signed_in"] is True
    assert client.delete(f"/host/api/invites/{invite_id}").status_code == 200
    assert guest.get(room).json()["party"]["viewer_signed_in"] is True
    blocked = client.post("/host/api/public/redeem", json={"token": token, "device_name": "Sam"})
    assert blocked.status_code == 410
    assert client.post(f"/host/api/invites/{invite_id}/restore", json={}).status_code == 200
    assert guest.get(room).json()["party"]["viewer_signed_in"] is True
    assert client.delete(f"/host/api/invites/{invite_id}").status_code == 200
    monkeypatch.setenv("STARPARTY_REVOKE_GRACE_S", "0")
    ended = guest.post(f"/api/stacks/{party['stack_id']}/subs")
    assert ended.status_code == 401
    assert "This invite was turned off" in ended.text
    assert guest.get(room).json()["party"]["viewer_signed_in"] is False


def test_reload_during_undo_keeps_the_guest_on_screen(tmp_path, monkeypatch):
    """A fresh /api/me during the undo window is the same signed-in guest. Writes stay 401."""
    from fastapi import FastAPI

    from app.main import me

    monkeypatch.setenv("STARPARTY_REVOKE_GRACE_S", "60")
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    created = client.post("/host/api/invites", json={"label": "Sam", "max_uses": 2})
    assert created.status_code == 201, created.text
    token = created.json()["token"]
    invite_id = created.json()["id"]
    guest = TestClient(client.app, base_url="http://127.0.0.1:32111")
    joined = guest.post("/join", data={"invite": token}, follow_redirects=False)
    assert joined.status_code == 302, joined.text
    assert client.delete(f"/host/api/invites/{invite_id}").status_code == 200
    probe = FastAPI()
    probe.add_api_route("/api/me", me, methods=["GET"])
    reloaded = TestClient(probe, base_url="http://127.0.0.1:32111")
    reloaded.cookies.set("st_session", guest.cookies.get("st_session"))
    who = reloaded.get("/api/me")
    assert who.status_code == 200, who.text
    assert who.json()["user"]["id"]
    assert "turned off" not in who.text
    room = guest.get(f"/api/parties/{party['id']}")
    assert room.status_code == 200, room.text
    body = room.json()
    assert body["party"]["viewer_signed_in"] is True
    assert isinstance(body["messages"], list)
    blocked = guest.post(f"/api/stacks/{party['stack_id']}/subs")
    assert blocked.status_code == 401
    assert "This invite was turned off" in blocked.text
    monkeypatch.setenv("STARPARTY_REVOKE_GRACE_S", "0")
    ended = reloaded.get("/api/me")
    assert ended.status_code == 401
    assert "This invite was turned off" in ended.text


def test_undo_at_five_seconds_keeps_the_session_and_a_late_restore_does_not(tmp_path, monkeypatch):
    monkeypatch.setenv("STARPARTY_REVOKE_GRACE_S", "60")
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    created = client.post("/host/api/invites", json={"label": "Sam", "max_uses": 3})
    assert created.status_code == 201, created.text
    token = created.json()["token"]
    invite_id = created.json()["id"]
    guest = TestClient(client.app, base_url="http://127.0.0.1:32111")
    joined = guest.post("/join", data={"invite": token}, follow_redirects=False)
    assert joined.status_code == 302, joined.text
    room = f"/api/parties/{party['id']}"
    assert client.delete(f"/host/api/invites/{invite_id}").status_code == 200
    assert client.post(f"/host/api/invites/{invite_id}/restore", json={}).status_code == 200
    assert guest.get(room).json()["party"]["viewer_signed_in"] is True
    assert client.delete(f"/host/api/invites/{invite_id}").status_code == 200
    monkeypatch.setenv("STARPARTY_REVOKE_GRACE_S", "0")
    assert client.post(f"/host/api/invites/{invite_id}/restore", json={}).status_code == 200
    assert guest.get(room).json()["party"]["viewer_signed_in"] is False
    again = client.post("/host/api/public/redeem", json={"token": token, "device_name": "Sam"})
    assert again.status_code == 200, again.text


def _pages(client, headers=None):
    extra = {"Accept": "text/html"}
    if headers:
        extra.update(headers)
    door = client.get("/", headers=extra)
    missing = client.get("/api/nope", headers=extra)
    bad = client.get("/join", params={"invite": "spi_" + "b" * 32}, headers=extra)
    return door, missing, bad


def _no_host_link(*pages):
    for page in pages:
        assert "Open the host page" not in page.text
        assert "Ask the host for a new QR" in page.text


def test_a_lan_guest_does_not_see_the_host_link(tmp_path, monkeypatch):
    """A phone on the LAN connects to the host's own address. The client IP decides, not that Host header."""
    client = _client(tmp_path, monkeypatch)
    _open(client)
    client.host_state.network.set_lan_mode(True)
    guest = TestClient(client.app, base_url="http://192.168.1.50:32111", client=("10.0.0.50", 4000))
    door, missing, bad = _pages(guest)
    _no_host_link(door, missing, bad)
    made = client.post("/host/api/invites", json={"label": "Sam", "max_uses": 1})
    assert made.status_code == 201, made.text
    assert client.delete(f"/host/api/invites/{made.json()['id']}").status_code == 200
    revoked = guest.get("/join", params={"invite": made.json()["token"]}, headers={"Accept": "text/html"})
    _no_host_link(revoked)


def test_loopback_sees_the_host_link(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    _open(client)
    here = TestClient(client.app, base_url="http://guest.example", client=("127.0.0.1", 4000))
    page = here.get("/api/nope", headers={"Accept": "text/html", "Host": "guest.example"})
    assert "Open the host page" in page.text
    mapped = TestClient(client.app, base_url="http://guest.example", client=("::ffff:127.0.0.1", 4000))
    mapped_page = mapped.get("/api/nope", headers={"Accept": "text/html", "Host": "guest.example"})
    assert "Open the host page" in mapped_page.text
    v6 = TestClient(client.app, base_url="http://guest.example", client=("::1", 4000))
    v6_page = v6.get("/api/nope", headers={"Accept": "text/html", "Host": "guest.example"})
    assert "Open the host page" in v6_page.text


def test_the_hosts_own_interface_sees_the_host_link(tmp_path, monkeypatch):
    from host.contracts.platform import LanAddress

    client = _client(tmp_path, monkeypatch)
    _open(client)
    client.host_state.platform.lan_addresses = lambda: [
        LanAddress("192.168.1.50", "fake0", "255.255.255.0", True),
        LanAddress("2001:db8::20", "fake0", "ffff:ffff:ffff:ffff::", False),
    ]
    own = TestClient(client.app, base_url="http://guest.example", client=("192.168.1.50", 5000))
    page = own.get("/api/nope", headers={"Accept": "text/html", "Host": "guest.example"})
    assert "Open the host page" in page.text
    mapped = TestClient(client.app, base_url="http://guest.example", client=("::ffff:192.168.1.50", 5000))
    mapped_page = mapped.get("/api/nope", headers={"Accept": "text/html", "Host": "guest.example"})
    assert "Open the host page" in mapped_page.text
    v6 = TestClient(client.app, base_url="http://guest.example", client=("2001:db8::20", 5000))
    v6_page = v6.get("/api/nope", headers={"Accept": "text/html", "Host": "guest.example"})
    assert "Open the host page" in v6_page.text


def test_the_hosts_own_lan_address_can_use_the_host_api(tmp_path, monkeypatch):
    """The host page and /host/api use one rule: this computer, including its own LAN address.

    A phone on a different address does not get the host API, even with the host key.
    """
    from host.contracts.platform import LanAddress

    client = _client(tmp_path, monkeypatch)
    client.host_state.platform.lan_addresses = lambda: [
        LanAddress("192.168.1.50", "fake0", "255.255.255.0", True),
    ]
    client.host_state.network.set_lan_mode(True, "192.168.1.50")
    own = TestClient(client.app, base_url=f"http://192.168.1.50:{PORT}", client=("192.168.1.50", 5000))
    signed = own.post("/host/api/session", json={"key": client.host_key})
    assert signed.status_code == 200, signed.text
    assert own.get("/host/api/status").status_code == 200
    assert own.get("/host/").status_code == 200
    phone = TestClient(client.app, base_url=f"http://192.168.1.50:{PORT}", client=("10.1.1.8", 4000))
    refused = phone.post("/host/api/session", json={"key": client.host_key})
    assert refused.status_code == 403, refused.text


def test_a_forged_host_header_does_not_show_the_host_link(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    _open(client)
    client.host_state.network.set_lan_mode(True)
    guest = TestClient(client.app, base_url="http://10.0.0.50:32111", client=("10.0.0.50", 4000))
    page = guest.get(
        "/api/nope",
        headers={"Accept": "text/html", "Host": "192.168.1.50:32111"},
    )
    assert "Open the host page" not in page.text
    assert "Ask the host for a new QR code." in page.text
    forwarded = guest.get(
        "/api/nope",
        headers={
            "Accept": "text/html",
            "Host": "192.168.1.50:32111",
            "X-Forwarded-For": "192.168.1.50",
            "Cf-Connecting-IP": "192.168.1.50",
        },
    )
    assert "Open the host page" not in forwarded.text


def test_disconnect_goes_idle_and_connect_pulls_again(tmp_path, monkeypatch):
    from host.asiair import create_source
    from host.asiair.tests.support import FAST, write_fits

    client = _client(tmp_path, monkeypatch)
    party = _open(client)
    folder = tmp_path / "usb" / "Autorun" / "Light" / "M42"
    first = folder / "Light_M42_60.0s_Bin1_gain100_0001.fit"
    write_fits(first, naxis1=16, naxis2=16, pattern=4)
    _stamp_after_party(first, party)
    data = tmp_path / "home" / "data"
    client.host_state.asiair = create_source(
        {**FAST, "folder_fallback": str(tmp_path / "usb"), "manual_only": True},
        FakePlatform(),
        data,
        tmp_path / "home",
    )
    source = client.host_state.asiair
    assert client.post("/host/api/asiair/connect", json={}).status_code == 202
    assert source.wait_until(lambda snap: snap.frames_pulled >= 1 and snap.state == "connected"), "the puller did not connect"
    pulled = source.status().frames_pulled
    stopped = client.post("/host/api/asiair/disconnect", json={})
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["state"] == "idle"
    quiet = client.get("/host/api/status").json()
    assert quiet["asiair"]["state"] == "idle"
    assert quiet["ingest"]["frames_pulled"] == pulled
    second = folder / "Light_M42_60.0s_Bin1_gain100_0002.fit"
    write_fits(second, naxis1=16, naxis2=16, pattern=5)
    _stamp_after_party(second, party)
    assert client.post("/host/api/asiair/connect", json={}).status_code == 202
    assert source.wait_until(lambda snap: snap.frames_pulled >= pulled + 1), "the second connect did not pull"
    source.stop()


def _desktop_token(client) -> str:
    signed = client.post(
        "/api/auth/desktop",
        json={"key": client.host_key},
        headers={"X-StarParty-Desktop": "1"},
    )
    assert signed.status_code == 200, signed.text
    return signed.json()["token"]


def test_redeem_succeeds_after_the_host_database_gains_the_close_column(tmp_path, monkeypatch, caplog):
    """Existing database, migration 005, a host-window party with no target id, then redeem.

    A feed refresh used to leave the in-memory party without a stack id. Joining that
    stack raised TypeError, FastAPI answered 500, and the traceback never reached host.log.
    """
    import logging
    from datetime import timedelta

    from sqlalchemy import text

    import app.db as dbmod
    from app.db import session
    from app.models import Party
    from app.party_logic import auto_end_if_idle, utcnow

    client = _client(tmp_path, monkeypatch)
    with dbmod._engine_obj.begin() as conn:
        conn.execute(text("ALTER TABLE parties DROP COLUMN status_before_close"))
    dbmod.init_db()
    opened = _open(client)
    token = _desktop_token(client)
    now = utcnow()
    db = session()
    row = db.get(Party, opened["id"])
    assert "status_before_close" in row.__table__.columns
    row.target_id = None
    row.created_at = now - timedelta(hours=25)
    db.commit()
    assert row.target_id is None
    assert auto_end_if_idle(db, db.get(Party, opened["id"]), {}, now) is True
    db.close()
    client.host_state.frame_sink.refresh_feed()
    reopened = client.post(
        f"/api/parties/{opened['id']}/reopen",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["status"] == "live"
    assert reopened.json()["target_id"] is None
    created = client.post("/host/api/invites", json={"label": "Sam", "max_uses": 2})
    assert created.status_code == 201, created.text
    # The crash: the host feed knew the party was open but had lost the stack id.
    client.host_state.party["stack_id"] = None
    with caplog.at_level(logging.ERROR, logger="starparty.host"):
        redeemed = client.post(
            "/host/api/public/redeem",
            json={"token": created.json()["token"], "device_name": "Sam"},
        )
    assert redeemed.status_code == 200, redeemed.text
    assert redeemed.json()["user"]["display_name"] == "Sam"
    assert "Traceback" not in caplog.text


def test_a_failed_redeem_writes_a_traceback_to_the_host_log(tmp_path, monkeypatch, caplog):
    import logging

    client = _client(tmp_path, monkeypatch)
    _open(client)
    created = client.post("/host/api/invites", json={"label": "Sam", "max_uses": 2})
    assert created.status_code == 201, created.text

    def explode(*_args, **_kwargs):
        raise RuntimeError("redeem blew up")

    monkeypatch.setattr(client.host_state.invites, "redeem", explode)
    quiet = TestClient(client.app, base_url="http://127.0.0.1:32111", raise_server_exceptions=False)
    with caplog.at_level(logging.ERROR, logger="starparty.host"):
        failed = quiet.post(
            "/host/api/public/redeem",
            json={"token": created.json()["token"], "device_name": "Sam"},
        )
    assert failed.status_code == 500
    assert "redeem blew up" in caplog.text
    assert "Traceback" in caplog.text


def test_closing_a_party_updates_the_host_feed_before_the_next_frame(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    opened = _open(client)
    assert client.get("/host/api/party").json()["party"]["status"] == "open"
    token = _desktop_token(client)
    ended = client.post(
        f"/api/parties/{opened['id']}/end",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert ended.status_code == 200, ended.text
    party = client.get("/host/api/party").json()["party"]
    assert party is None or party.get("status") == "closed"


def test_starting_a_party_from_the_host_window_takes_an_idle_feed(tmp_path, monkeypatch):
    from app.db import session
    from app.models import Party

    client = _client(tmp_path, monkeypatch)
    opened = _open(client)
    db = session()
    row = db.get(Party, opened["id"])
    row.ingest_selected = True
    db.commit()
    db.close()
    token = _desktop_token(client)
    assert client.post(
        f"/api/parties/{opened['id']}/end",
        headers={"Authorization": f"Bearer {token}"},
    ).status_code == 200
    started = client.put("/host/api/party", json={"name": "Next night", "target": "M45"})
    assert started.status_code == 200, started.text
    new_id = started.json()["party"]["id"]
    assert new_id != opened["id"]
    db = session()
    try:
        old = db.get(Party, opened["id"])
        new = db.get(Party, new_id)
        assert old.status == "closed" and old.ingest_selected is False
        assert new.status == "live" and new.target_id is None
        assert new.ingest_selected is True
    finally:
        db.close()


def test_held_frames_name_the_missing_feed(tmp_path, monkeypatch):
    from host.core.ingest import FEED_HOLD_NOTICE
    from app.party_logic import frames_held_notice

    client = _client(tmp_path, monkeypatch)
    body = _fits()
    path = tmp_path / "waiting.fits"
    path.write_bytes(body)
    client.host_state.frame_sink.accept(PulledFrame(
        local_path=path,
        name="waiting.fits",
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
        frame_type="light",
        remote_key="EMMC/waiting.fits",
        mtime=0.0,
    ))
    assert frames_held_notice() == FEED_HOLD_NOTICE


def test_status_reports_when_asiair_pulling_is_off(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    client.host_state.config["asiair"]["enabled"] = False
    body = client.get("/host/api/status").json()
    assert body["asiair"]["pulling_enabled"] is False
