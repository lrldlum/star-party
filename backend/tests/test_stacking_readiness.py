"""Host stacking readiness: GPU ready, CPU-only warning, incapable host."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.stacking_readiness import classify_stacking_readiness, probe_stacking_readiness


def test_classify_gpu_ready_cpu_only_and_incapable():
    gpu = classify_stacking_readiness(capable=True, backend="cuda", gpu_name="Test GPU")
    assert gpu["kind"] == "gpu_ready"
    assert gpu["show_warning"] is False
    assert gpu["blocks_hosting"] is False
    assert gpu["gpu"] is True

    metal = classify_stacking_readiness(capable=True, backend="metal", gpu_name="Apple GPU")
    assert metal["kind"] == "gpu_ready"
    assert metal["show_warning"] is False

    cpu = classify_stacking_readiness(capable=True, backend="cpu", gpu_name=None, reason="STACK_BACKEND=cpu")
    assert cpu["kind"] == "cpu_only"
    assert cpu["show_warning"] is True
    assert cpu["capable"] is True
    assert cpu["blocks_hosting"] is False
    assert "GPU is recommended" in cpu["body"]

    incapable = classify_stacking_readiness(capable=False, backend="cpu", reason="Stacking engine is not available.")
    assert incapable["kind"] == "incapable"
    assert incapable["show_warning"] is True
    assert incapable["capable"] is False
    assert incapable["blocks_hosting"] is False

    disk = classify_stacking_readiness(capable=True, backend="cuda", gpu_name="Test GPU", disk_full=True, disk_reason="disk full")
    assert disk["kind"] == "incapable"
    assert disk["show_warning"] is True


def test_probe_cpu_backend_is_capable_cpu_only(monkeypatch):
    monkeypatch.setenv("STACK_BACKEND", "cpu")
    from app.engine import gpu

    gpu.reset()
    body = probe_stacking_readiness()
    assert body["capable"] is True
    assert body["kind"] == "cpu_only"
    assert body["show_warning"] is True
    gpu.reset()


def test_host_stacking_endpoint_requires_sign_in_and_reports_readiness(tmp_path, monkeypatch):
    monkeypatch.setenv("STACK_BACKEND", "cpu")
    monkeypatch.setenv("HOST_MODE", "1")
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-not-the-default")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str((tmp_path / "ready.sqlite").resolve()))
    monkeypatch.setenv("DATA_DIR", str((tmp_path / "data").resolve()))
    from app.config import get_settings
    get_settings.cache_clear()
    from app.engine import gpu

    gpu.reset()
    from app import db
    db._engine_obj = None
    db.SessionLocal = None
    from app.db import init_db, session
    from app.models import User
    from app.security import hash_password, user_token

    init_db()
    db = session()
    try:
        user = User(
            email="host-ready@example.test",
            password_hash=hash_password("correct horse battery"),
            display_name="Host",
            share_consent=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        token = user_token(user.id)
    finally:
        db.close()
    from app.main import app

    client = TestClient(app)
    assert client.get("/api/host/stacking").status_code == 401
    body = client.get("/api/host/stacking", headers={"Authorization": f"Bearer {token}"}).json()
    assert body["applicable"] is True
    assert body["kind"] in {"gpu_ready", "cpu_only", "incapable"}
    assert body["blocks_hosting"] is False
    if body["kind"] == "cpu_only":
        assert body["show_warning"] is True
    gpu.reset()
