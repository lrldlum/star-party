"""GUI-2 and GUI-3. A browser guest sees a live party, and a pulled frame is stacked."""

from __future__ import annotations

import hashlib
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


def test_pulled_frame_is_stacked_in_process(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    party = _open(client)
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
    from host.core.ingest import HostIngest
    sink = HostIngest(client.host_state)
    client.host_state.frame_sink = sink
    sink.accept(frame)
    status = client.get("/host/api/status").json()
    assert status["ingest"]["frames_uploaded"] >= 1
    assert status["ingest"]["last_error"] in {None, ""}
    assert status["stacks"][0]["subs"] >= 1
    assert status["stacks"][0]["stack_id"] == party["stack_id"]
