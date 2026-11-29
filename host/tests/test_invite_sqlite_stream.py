"""A redeemed guest can stream a FITS. The device token is in sqlite, not only in memory.

Restarting the app (a new process state on the same database) keeps the token working.
Revoking the invite kills it, including after another restart. The test never inserts
a Device row itself.
"""

from __future__ import annotations

import secrets

from fastapi.testclient import TestClient

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform


def _fits() -> bytes:
    lines = (
        "SIMPLE  =                    T",
        "BITPIX  =                    8",
        "NAXIS   =                    0",
        "END",
    )
    raw = "".join(line.ljust(80) for line in lines).encode("ascii")
    return raw + b" " * (2880 - len(raw))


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
    monkeypatch.setenv("STARPARTY_PLATFORM", "fake")
    monkeypatch.setenv("STACK_FAKE_CUPY", "1")
    from app.config import get_settings
    get_settings.cache_clear()
    cfg = default_config()
    cfg["port"] = 32111
    cfg["disk_cap_gb"] = 0
    cfg["min_free_gb"] = 0
    save_config(root / "config.json", cfg)
    secrets_data = load_or_create_secrets(root / "secrets.json")
    state = build_state(
        root=root, config=cfg, secrets_data=secrets_data, port=32111, platform=FakePlatform(), stubs=True,
        data_dir=data,
    )
    from app.engine_routes import router as engine_router
    app = create_app(state, mount_backend=False)
    app.include_router(engine_router)
    client = TestClient(app, base_url="http://127.0.0.1:32111")
    client.host_key = secrets_data["host_key"]
    return client


def _stream(client: TestClient, stack_id: str, device: str, body: bytes) -> None:
    upload_id = secrets.token_hex(16)
    started = client.post(
        f"/api/stacks/{stack_id}/subs/stream",
        json={"upload_id": upload_id, "filename": "light.fits", "size": len(body), "frame_type": "light"},
        headers={"Authorization": f"Bearer {device}"},
    )
    assert started.status_code == 200, started.text
    token = started.json()["token"]
    appended = client.put(
        f"/api/stacks/{stack_id}/subs/stream/{token}",
        content=body,
        headers={"Authorization": f"Bearer {device}", "Upload-Offset": "0"},
    )
    assert appended.status_code == 200, appended.text
    assert appended.json()["offset"] == len(body)


def test_redeemed_token_streams_and_survives_restart(tmp_path, monkeypatch):
    body = _fits()
    client = _client(tmp_path, monkeypatch)
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    party = client.put("/host/api/party", json={"name": "Friday", "target": "M42"})
    assert party.status_code == 200, party.text
    stack_id = party.json()["party"]["stack_id"]
    made = client.post("/host/api/invites", json={"max_uses": 2, "label": "Sam"})
    assert made.status_code == 201, made.text
    invite_id = made.json()["id"]
    redeemed = client.post(
        "/host/api/public/redeem",
        json={"token": made.json()["token"], "device_name": "Sam's laptop"},
    )
    assert redeemed.status_code == 200, redeemed.text
    device = redeemed.json()["token"]

    _stream(client, stack_id, device, body)

    restarted = _client(tmp_path, monkeypatch)
    assert restarted.post("/host/api/session", json={"key": restarted.host_key}).status_code == 200
    listed = restarted.get("/host/api/invites")
    assert listed.status_code == 200
    assert listed.json()["invites"][0]["id"] == invite_id
    _stream(restarted, stack_id, device, body)

    revoked = restarted.delete(
        f"/host/api/invites/{invite_id}",
        headers={"Authorization": f"Bearer {restarted.host_key}"},
    )
    assert revoked.status_code == 200, revoked.text

    after = _client(tmp_path, monkeypatch)
    dead = after.post(
        f"/api/stacks/{stack_id}/subs/stream",
        json={"upload_id": secrets.token_hex(16), "filename": "light.fits", "size": len(body), "frame_type": "light"},
        headers={"Authorization": f"Bearer {device}"},
    )
    assert dead.status_code == 401
