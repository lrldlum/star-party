"""A redeemed guest can stream a FITS. The device token is in sqlite, not only in memory.

Restarting the app (a new process state on the same database) keeps the token working.
Revoking the invite kills it, including after another restart. The test never inserts
a Device row itself.
"""

from __future__ import annotations

import json
import secrets

import pytest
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


def _stream(client: TestClient, stack_id: str, device: str, body: bytes) -> str:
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
    return token


def _assert_frame_in_party_stack(stack_id: str, party_id: int, token: str, body: bytes, guest_name: str) -> None:
    """The party stack_id is an engine session, and the streamed bytes are in it."""
    from app.engine_routes import stacks_root

    root = stacks_root() / stack_id
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    assert manifest.get("id") == stack_id
    assert manifest.get("party_id") == party_id
    assert any(member.get("name") == guest_name for member in manifest.get("members", {}).values())
    landed = root / "incoming" / f"stream-{token}.stream"
    assert landed.is_file()
    assert landed.read_bytes() == body


def test_redeemed_token_streams_and_survives_restart(tmp_path, monkeypatch):
    body = _fits()
    client = _client(tmp_path, monkeypatch)
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    party = client.put("/host/api/party", json={"name": "Friday", "target": "M42"})
    assert party.status_code == 200, party.text
    stack_id = party.json()["party"]["stack_id"]
    party_id = party.json()["party"]["id"]
    from app.engine_routes import stacks_root
    created = stacks_root() / stack_id / "manifest.json"
    assert created.is_file(), "PUT /host/api/party did not create the engine stack"
    assert json.loads(created.read_text(encoding="utf-8")).get("party_id") == party_id
    made = client.post("/host/api/invites", json={"max_uses": 2, "label": "Sam"})
    assert made.status_code == 201, made.text
    invite_id = made.json()["id"]
    redeemed = client.post(
        "/host/api/public/redeem",
        json={"token": made.json()["token"], "device_name": "Sam's laptop"},
    )
    assert redeemed.status_code == 200, redeemed.text
    device = redeemed.json()["token"]

    token = _stream(client, stack_id, device, body)
    _assert_frame_in_party_stack(stack_id, party_id, token, body, "Sam's laptop")

    restarted = _client(tmp_path, monkeypatch)
    assert restarted.post("/host/api/session", json={"key": restarted.host_key}).status_code == 200
    listed = restarted.get("/host/api/invites")
    assert listed.status_code == 200
    assert listed.json()["invites"][0]["id"] == invite_id
    again = _stream(restarted, stack_id, device, body)
    _assert_frame_in_party_stack(stack_id, party_id, again, body, "Sam's laptop")

    revoked = restarted.delete(
        f"/host/api/invites/{invite_id}",
        headers={"Authorization": f"Bearer {restarted.host_key}"},
    )
    assert revoked.status_code == 200, revoked.text

    after = _client(tmp_path, monkeypatch)
    # A device token cannot upload the moment the invite is revoked. A restart
    # does not open that upload again. The party page still has the undo window.
    held = after.post(
        f"/api/stacks/{stack_id}/subs/stream",
        json={"upload_id": secrets.token_hex(16), "filename": "light.fits", "size": len(body), "frame_type": "light"},
        headers={"Authorization": f"Bearer {device}"},
    )
    assert held.status_code == 401, held.text
    assert "This invite was turned off" in held.text
    monkeypatch.setenv("STARPARTY_REVOKE_GRACE_S", "0")
    dead = after.post(
        f"/api/stacks/{stack_id}/subs/stream",
        json={"upload_id": secrets.token_hex(16), "filename": "light.fits", "size": len(body), "frame_type": "light"},
        headers={"Authorization": f"Bearer {device}"},
    )
    assert dead.status_code == 401
    assert "This invite was turned off" in dead.text


def test_revoke_grace_follows_the_test_clock_not_the_wall_clock(tmp_path, monkeypatch):
    """A revoked device token cannot upload, on this process or the next one."""
    monkeypatch.setenv("STARPARTY_TEST_MODE", "1")
    monkeypatch.setenv("STARPARTY_TEST_NOW", "2020-06-01T00:00:00Z")
    monkeypatch.setenv("STARPARTY_REVOKE_GRACE_S", "10")
    client = _client(tmp_path, monkeypatch)
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    party = client.put("/host/api/party", json={"name": "Friday", "target": "M42"})
    assert party.status_code == 200, party.text
    stack_id = party.json()["party"]["stack_id"]
    made = client.post("/host/api/invites", json={"max_uses": 2, "label": "Sam"})
    assert made.status_code == 201, made.text
    redeemed = client.post(
        "/host/api/public/redeem",
        json={"token": made.json()["token"], "device_name": "Sam"},
    )
    assert redeemed.status_code == 200, redeemed.text
    device = redeemed.json()["token"]
    assert client.delete(f"/host/api/invites/{made.json()['id']}").status_code == 200
    body = _fits()
    held = client.post(
        f"/api/stacks/{stack_id}/subs/stream",
        json={"upload_id": secrets.token_hex(16), "filename": "light.fits", "size": len(body), "frame_type": "light"},
        headers={"Authorization": f"Bearer {device}"},
    )
    assert held.status_code == 401, held.text
    restarted = _client(tmp_path, monkeypatch)
    assert restarted.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    again = restarted.post(
        f"/api/stacks/{stack_id}/subs/stream",
        json={"upload_id": secrets.token_hex(16), "filename": "light.fits", "size": len(body), "frame_type": "light"},
        headers={"Authorization": f"Bearer {device}"},
    )
    assert again.status_code == 401, again.text
    monkeypatch.setenv("STARPARTY_TEST_NOW", "2020-06-01T00:00:11Z")
    dead = client.post(
        f"/api/stacks/{stack_id}/subs/stream",
        json={"upload_id": secrets.token_hex(16), "filename": "light.fits", "size": len(body), "frame_type": "light"},
        headers={"Authorization": f"Bearer {device}"},
    )
    assert dead.status_code == 401
    assert "This invite was turned off" in dead.text


def test_undo_clears_the_expiry_stamped_by_a_refused_upload(tmp_path, monkeypatch):
    """A 401 during Undo used to leave expires_at set, so restore still returned 401."""
    from app.main import me

    monkeypatch.setenv("STARPARTY_REVOKE_GRACE_S", "60")
    client = _client(tmp_path, monkeypatch)
    client.app.add_api_route("/api/me", me, methods=["GET"])
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    party = client.put("/host/api/party", json={"name": "Friday", "target": "M42"})
    assert party.status_code == 200, party.text
    stack_id = party.json()["party"]["stack_id"]
    made = client.post("/host/api/invites", json={"max_uses": 2, "label": "Sam"})
    assert made.status_code == 201, made.text
    invite_id = made.json()["id"]
    redeemed = client.post(
        "/host/api/public/redeem",
        json={"token": made.json()["token"], "device_name": "Sam"},
    )
    assert redeemed.status_code == 200, redeemed.text
    device = redeemed.json()["token"]
    headers = {"Authorization": f"Bearer {device}"}
    body = _fits()
    assert client.delete(f"/host/api/invites/{invite_id}").status_code == 200
    refused = client.post(
        f"/api/stacks/{stack_id}/subs/stream",
        json={"upload_id": secrets.token_hex(16), "filename": "light.fits", "size": len(body), "frame_type": "light"},
        headers=headers,
    )
    assert refused.status_code == 401, refused.text
    assert "This invite was turned off" in refused.text
    still = client.get("/api/me", headers=headers)
    assert still.status_code == 200, still.text
    assert client.post(f"/host/api/invites/{invite_id}/restore", json={}).status_code == 200
    assert client.get("/api/me", headers=headers).status_code == 200
    _stream(client, stack_id, device, body)

    restarted = _client(tmp_path, monkeypatch)
    restarted.app.add_api_route("/api/me", me, methods=["GET"])
    assert restarted.post("/host/api/session", json={"key": restarted.host_key}).status_code == 200
    assert restarted.get("/api/me", headers=headers).status_code == 200
    _stream(restarted, stack_id, device, body)


def _device_expiry(token: str):
    from sqlalchemy import select

    from app.db import session
    from app.models import Device
    from app.security import hash_token

    db = session()
    try:
        row = db.scalar(select(Device).where(Device.token_hash == hash_token(token)))
        assert row is not None
        value = row.expires_at
        if value is not None and value.tzinfo is None:
            from datetime import timezone
            value = value.replace(tzinfo=timezone.utc)
        return value
    finally:
        db.close()


def test_undo_keeps_the_original_device_expiry(tmp_path, monkeypatch):
    """Revoke must not replace the guest's expiry, and Undo must put that same value back."""
    monkeypatch.setenv("STARPARTY_REVOKE_GRACE_S", "60")
    client = _client(tmp_path, monkeypatch)
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    party = client.put("/host/api/party", json={"name": "Friday", "target": "M42"})
    assert party.status_code == 200, party.text
    stack_id = party.json()["party"]["stack_id"]
    made = client.post("/host/api/invites", json={"max_uses": 2, "label": "Sam"})
    assert made.status_code == 201, made.text
    redeemed = client.post(
        "/host/api/public/redeem",
        json={"token": made.json()["token"], "device_name": "Sam"},
    )
    assert redeemed.status_code == 200, redeemed.text
    device = redeemed.json()["token"]
    original = _device_expiry(device)
    assert original is not None
    assert client.delete(f"/host/api/invites/{made.json()['id']}").status_code == 200
    refused = client.post(
        f"/api/stacks/{stack_id}/subs/stream",
        json={"upload_id": secrets.token_hex(16), "filename": "light.fits", "size": 10, "frame_type": "light"},
        headers={"Authorization": f"Bearer {device}"},
    )
    assert refused.status_code == 401
    assert _device_expiry(device) == original
    assert client.post(f"/host/api/invites/{made.json()['id']}/restore", json={}).status_code == 200
    assert _device_expiry(device) == original
    restarted = _client(tmp_path, monkeypatch)
    assert restarted.post("/host/api/session", json={"key": restarted.host_key}).status_code == 200
    assert _device_expiry(device) == original


def test_a_passed_expiry_stays_refused_during_undo(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from app.main import me

    monkeypatch.setenv("STARPARTY_REVOKE_GRACE_S", "60")
    client = _client(tmp_path, monkeypatch)
    client.app.add_api_route("/api/me", me, methods=["GET"])
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    party = client.put("/host/api/party", json={"name": "Friday", "target": "M42"})
    assert party.status_code == 200, party.text
    made = client.post("/host/api/invites", json={"max_uses": 2, "label": "Sam"})
    assert made.status_code == 201, made.text
    redeemed = client.post(
        "/host/api/public/redeem",
        json={"token": made.json()["token"], "device_name": "Sam"},
    )
    assert redeemed.status_code == 200, redeemed.text
    device = redeemed.json()["token"]
    from app.db import session
    from app.models import Device
    from app.security import hash_token
    from sqlalchemy import select
    db = session()
    try:
        live = db.scalar(select(Device).where(Device.token_hash == hash_token(device)))
        live.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
        db.commit()
    finally:
        db.close()
    assert client.delete(f"/host/api/invites/{made.json()['id']}").status_code == 200
    me_resp = client.get("/api/me", headers={"Authorization": f"Bearer {device}"})
    assert me_resp.status_code == 401, me_resp.text


def test_a_guest_with_no_expiry_does_not_resolve(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from app.db import session
    from app.models import Device, User
    from app.security import hash_token, resolve_user
    from starlette.requests import Request

    monkeypatch.setenv("HOST_MODE", "1")
    client = _client(tmp_path, monkeypatch)
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    client.put("/host/api/party", json={"name": "Friday", "target": "M42"})
    db = session()
    try:
        user = User(email="guest@example.com", password_hash="!", display_name="Guest", share_consent=True)
        db.add(user)
        db.flush()
        db.add(Device(
            user_id=user.id, name="phone", token_hash=hash_token("bare-token"),
            invite_id="inv_legacy", expires_at=None,
        ))
        db.commit()
    finally:
        db.close()
    scope = {
        "type": "http", "http_version": "1.1", "method": "GET", "scheme": "http",
        "path": "/api/me", "raw_path": b"/api/me", "query_string": b"",
        "headers": [(b"authorization", b"Bearer bare-token")],
        "client": ("127.0.0.1", 1), "server": ("test", 80),
    }
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as denied:
        db = session()
        try:
            resolve_user(db, Request(scope))
        finally:
            db.close()
    assert denied.value.status_code == 401
    from host.core.invite_store import SqliteInviteStore
    assert SqliteInviteStore().migrate_null_guest_expiry(7) == 1
    row = session()
    try:
        from sqlalchemy import select
        device = row.scalar(select(Device).where(Device.token_hash == hash_token("bare-token")))
        assert device.expires_at is not None
        expiry = device.expires_at
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        assert expiry > datetime.now(timezone.utc)
        assert expiry < datetime.now(timezone.utc) + timedelta(days=8)
    finally:
        row.close()


def test_equipment_binds_a_unified_live_party_to_the_local_stack(tmp_path, monkeypatch):
    from sqlalchemy import select

    from app.db import session
    from app.engine_routes import stacks_root
    from app.models import User
    from app.party_logic import create_party

    client = _client(tmp_path, monkeypatch)
    assert client.post("/host/api/session", json={"key": client.host_key}).status_code == 200
    with session() as db:
        host = db.scalar(select(User).where(User.email == "host@localhost"))
        if host is None:
            host = User(email="host@localhost", password_hash="!", display_name="Host")
            db.add(host)
            db.flush()
        party = create_party(db, host, target={"name": "M42", "ra": 83.82, "dec": -5.39})
        party_id = party.id

    for _ in range(2):
        response = client.put("/host/api/asiair", json={"party_id": party_id, "drive": "onboard", "folder": "M42"})
        assert response.status_code == 200
    status = client.get("/host/api/asiair/equipment").json()
    assert (status["party_id"], status["drive"], status["folder_override"]) == (party_id, "onboard", "M42")
    manifests = list(stacks_root().glob("*/manifest.json"))
    assert len(manifests) == 1
    assert json.loads(manifests[0].read_text())["party_id"] == party_id
