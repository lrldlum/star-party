"""Host-mounted backend exposes the host-only final reprocess job."""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS
from fastapi.testclient import TestClient

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform

PORT = 32141
STACK_ID = "abc123def456"


def _app(tmp_path, monkeypatch):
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
    monkeypatch.setenv("REFRESH_LIVE_LOOKS", "0")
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
    return create_app(state, mount_backend=True), data


def _light(session, sid, name, scale, member, *, bayer=False):
    grid = WCS(naxis=2)
    grid.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    grid.wcs.crval = [23, 45]
    grid.wcs.crpix = [8.5, 8.5]
    grid.wcs.cdelt = [-scale / 3600, scale / 3600]
    header = grid.to_header()
    header["FILTER"] = name
    header["EXPTIME"] = 30
    if bayer:
        header["BAYERPAT"] = "RGGB"
    fits.writeto(session._raw_path(sid), np.full((16, 16), 80, dtype=np.float32), header)
    session.m["subs"][sid] = {"id": sid, "status": "accepted", "member": member, "rig": "default"}


def test_host_final_reprocess_is_host_only_and_lists_masters(tmp_path, monkeypatch):
    app, data = _app(tmp_path, monkeypatch)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        from app.db import session as db_session
        from app.engine.session import StackSession
        from app.models import User
        from app.security import hash_password, user_token

        db = db_session()
        try:
            host = User(email="host@example.com", password_hash=hash_password("long-enough"),
                        display_name="Host", share_consent=True)
            guest = User(email="guest@example.com", password_hash=hash_password("long-enough"),
                         display_name="Guest", share_consent=True)
            db.add_all([host, guest])
            db.commit()
            host_id, guest_id = host.id, guest.id
        finally:
            db.close()
        host_auth = {"Authorization": f"Bearer {user_token(host_id)}"}
        guest_auth = {"Authorization": f"Bearer {user_token(guest_id)}"}
        party = client.post("/api/parties", json={"target": {"name": "M42"}}, headers=host_auth)
        assert party.status_code == 200, party.text
        party_id = party.json()["id"]
        assert client.post(f"/api/parties/{party_id}/join", headers=guest_auth).status_code == 200
        stacks = Path(data) / "stacks"
        root = stacks / STACK_ID
        session = StackSession.create(root, live={"cosmetic": False}, session_id=STACK_ID)
        session.join(str(host_id))
        (root / "raw").mkdir(exist_ok=True)
        _light(session, "mono", "Ha", 1, str(host_id))
        _light(session, "color", "Clear", 2, str(host_id), bayer=True)
        session.m["party_id"] = party_id
        session.m["reference"] = {"sub": "mono"}
        session._save()
        assert client.post(f"/api/parties/{party_id}/end", headers=host_auth).status_code == 200
        denied = client.post(f"/api/parties/{party_id}/final-reprocess", headers=guest_auth)
        assert denied.status_code == 403
        started = client.post(f"/api/parties/{party_id}/final-reprocess", headers=host_auth)
        assert started.status_code == 202, started.text
        deadline = time.time() + 40
        status = {}
        while time.time() < deadline:
            status = client.get(f"/api/parties/{party_id}/final-reprocess", headers=host_auth).json()
            if status.get("state") in {"completed", "failed"}:
                break
            time.sleep(0.05)
        assert status.get("state") == "completed", status
        lib = client.get("/api/library", headers=host_auth).json()
        kinds = {row["kind"] for row in lib["masters"]}
        assert "wide" in kinds and "detail" in kinds
