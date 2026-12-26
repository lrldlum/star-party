"""Backend behaviour that changes only when HOST_MODE=1."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text


def test_postgres_alter_does_not_parse_on_sqlite(tmp_path):
    import sqlite3
    connection = sqlite3.connect(tmp_path / "old.sqlite")
    connection.execute("CREATE TABLE users (id INTEGER)")
    with pytest.raises(sqlite3.OperationalError):
        connection.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS latitude DOUBLE PRECISION")
    connection.close()


def test_sqlite_init_adds_missing_columns(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'host.sqlite'}")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-0123456789abcdef")
    from app.config import get_settings
    get_settings.cache_clear()
    from app import db
    db._engine_obj = None
    db.SessionLocal = None
    db.init_db()
    with db._engine_obj.connect() as conn:
        devices = {row[1] for row in conn.execute(text("PRAGMA table_info(devices)"))}
        tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
    assert "expires_at" in devices
    assert "invite_id" in devices
    assert "invites" in tables
    seen = []
    real_execute = db._engine_obj.connect
    # A second init still does not send Postgres IF NOT EXISTS text.
    with db._engine_obj.begin() as conn:
        original = conn.execute

        def spy(statement, *args, **kwargs):
            seen.append(str(statement))
            return original(statement, *args, **kwargs)

        conn.execute = spy
        db._patch_schema(conn, "sqlite:///host.sqlite")
    assert seen
    assert not any("IF NOT EXISTS latitude" in sql or "DOUBLE PRECISION" in sql for sql in seen)
    del real_execute


def test_local_storage_refuses_escape(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from app.config import get_settings
    get_settings.cache_clear()
    from app.storage import get_bytes, put_bytes
    put_bytes("rigs/a.jpg", b"photo", "image/jpeg")
    assert get_bytes("rigs/a.jpg") == b"photo"
    with pytest.raises(ValueError):
        put_bytes("../outside.txt", b"no", "text/plain")
    with pytest.raises(ValueError):
        put_bytes("/etc/passwd", b"no", "text/plain")
    outside = tmp_path.parent / "outside.txt"
    assert not outside.exists()
    link = tmp_path / "objects" / "link"
    link.symlink_to(tmp_path.parent)
    with pytest.raises(ValueError):
        put_bytes("link/escaped.txt", b"no", "text/plain")


def test_host_mode_refuses_the_default_jwt_secret(monkeypatch):
    monkeypatch.setenv("HOST_MODE", "1")
    monkeypatch.delenv("JWT_SECRET", raising=False)
    from app.config import get_settings
    get_settings.cache_clear()
    with pytest.raises(RuntimeError) as exc:
        get_settings()
    assert "default JWT secret" in str(exc.value)


def test_signup_is_404_and_cors_is_not_star(tmp_path):
    """Child process: importing app.main starts the hub loop, which must not leak into other tests."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    code = r"""
import os, sys
root = sys.argv[1]
os.environ["HOST_MODE"] = "1"
os.environ["JWT_SECRET"] = "unit-test-secret-0123456789abcdef"
os.environ["DATABASE_URL"] = "sqlite:///" + root + "/h.sqlite"
os.environ["DATA_DIR"] = root
os.environ["STORAGE_BACKEND"] = "local"
os.environ["STACK_BACKEND"] = "cpu"
os.environ["REFRESH_LIVE_LOOKS"] = "0"
os.environ["HOST_CORS_ORIGINS"] = "http://127.0.0.1:32111"
from fastapi.testclient import TestClient
from app.main import app
with TestClient(app) as client:
    signup = client.post("/api/auth/signup", json={
        "email": "guest@example.com",
        "password": "long-enough",
        "display_name": "Guest",
        "share_consent": True,
    })
    assert signup.status_code == 404, signup.status_code
    evil = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert evil.headers.get("access-control-allow-origin") in {None, ""}
    allowed = client.get("/api/health", headers={"Origin": "http://127.0.0.1:32111"})
    assert allowed.headers.get("access-control-allow-origin") == "http://127.0.0.1:32111"
"""
    env = os.environ.copy()
    root = Path(__file__).resolve().parents[2]
    env["PYTHONPATH"] = str(root) + os.pathsep + str(root / "backend")
    completed = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout


def test_expired_device_token_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'h.sqlite'}")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-0123456789abcdef")
    from datetime import datetime, timedelta, timezone
    from app.config import get_settings
    get_settings.cache_clear()
    from app import db
    from app.models import Device, User
    from app.security import hash_token, resolve_user
    db._engine_obj = None
    db.SessionLocal = None
    db.init_db()
    token = "device-token-value"
    with db.session() as session:
        user = User(email="guest@example.com", password_hash="!", display_name="Guest", share_consent=True)
        session.add(user)
        session.flush()
        session.add(Device(
            user_id=user.id,
            name="laptop",
            token_hash=hash_token(token),
            expires_at=datetime.now(timezone.utc) - timedelta(days=1),
        ))
        session.commit()
        request = type("Req", (), {"headers": {"authorization": f"Bearer {token}"}, "cookies": {}})()
        with pytest.raises(HTTPException) as exc:
            resolve_user(session, request)
        assert exc.value.status_code == 401


def test_stream_upload_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("HOST_MODE", "1")
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setenv("STACK_BACKEND", "cpu")
    from app import engine_routes
    from host.core.disk import DiskMonitor, install_monitor
    from host.core.limits import configure_member_rate, reset_limits
    from host.core.stubs import StubAsiairSource
    reset_limits()
    asiair = StubAsiairSource()
    install_monitor(DiskMonitor(
        tmp_path,
        lambda: {"disk_cap_gb": 0, "min_free_gb": 5},
        lambda _path: 0,
        asiair,
    ))
    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = lambda: {"id": "1", "name": "Host"}
    with TestClient(app) as client:
        full = client.post("/api/stacks/abc123abc123/subs/stream", json={
            "upload_id": "a" * 64, "filename": "light.fits", "size": 2880,
        })
        assert full.status_code == 507
        assert asiair._paused == "disk_full"
    install_monitor(None)
    configure_member_rate(1)
    with TestClient(app) as client:
        first = client.post("/api/stacks/abc123abc123/subs/stream", json={
            "upload_id": "b" * 64, "filename": "light.fits", "size": 2880,
        })
        assert first.status_code == 404
        second = client.post("/api/stacks/abc123abc123/subs/stream", json={
            "upload_id": "c" * 64, "filename": "light.fits", "size": 2880,
        })
        assert second.status_code == 429
        assert second.headers.get("retry-after")
        bad = client.post("/api/stacks/abc123abc123/subs/stream", json={
            "upload_id": "d" * 64, "filename": "../escape.fits", "size": 2880,
        })
    # The rate limit may answer 429 before the name check once the member is over the limit.
    # A fresh limiter checks the name.
    reset_limits()
    configure_member_rate(5)
    with TestClient(app) as client:
        bad = client.post("/api/stacks/abc123abc123/subs/stream", json={
            "upload_id": "e" * 64, "filename": "../escape.fits", "size": 2880,
        })
        assert bad.status_code == 415
        huge = client.post("/api/stacks/abc123abc123/subs/stream", json={
            "upload_id": "f" * 64, "filename": "light.fits", "size": 401 * 1024 * 1024,
        })
        assert huge.status_code == 413
    reset_limits()
