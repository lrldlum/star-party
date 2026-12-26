"""Host status includes stacking readiness used when creating or starting a Star Party."""

from __future__ import annotations

from fastapi.testclient import TestClient

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform

PORT = 32141


def _client(tmp_path, monkeypatch):
    root = tmp_path / "home"
    data = root / "data"
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOST_MODE", "1")
    monkeypatch.setenv("JWT_SECRET", "unit-test-secret-not-the-default")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str((data / "db" / "host.sqlite").resolve()))
    monkeypatch.setenv("DATA_DIR", str(data.resolve()))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("STACK_BACKEND", "cpu")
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
    app = create_app(state, mount_backend=False)
    client = TestClient(app, base_url=f"http://127.0.0.1:{PORT}")
    client.host_key = secrets["host_key"]
    return client


def _auth(client):
    opened = client.post("/host/api/session", json={"key": client.host_key})
    assert opened.status_code == 200
    return client


def test_host_status_reports_cpu_only_readiness_without_blocking(tmp_path, monkeypatch):
    client = _auth(_client(tmp_path, monkeypatch))
    body = client.get("/host/api/status").json()
    ready = body["readiness"]
    assert ready["kind"] == "cpu_only"
    assert ready["capable"] is True
    assert ready["gpu"] is False
    assert ready["show_warning"] is True
    assert ready["blocks_hosting"] is False
    assert "GPU is recommended" in ready["body"]
    page = client.get("/host/")
    assert page.status_code == 200
    assert "host-readiness-warning" in page.text


def test_classify_gpu_ready_does_not_warn():
    from app.stacking_readiness import classify_stacking_readiness

    ready = classify_stacking_readiness(capable=True, backend="cuda", gpu_name="Test GPU")
    assert ready["kind"] == "gpu_ready"
    assert ready["show_warning"] is False
    cpu = classify_stacking_readiness(capable=True, backend="cpu")
    assert cpu["kind"] == "cpu_only"
    bad = classify_stacking_readiness(capable=False, backend="cpu")
    assert bad["kind"] == "incapable"
