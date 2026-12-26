"""Host status exposes the hardware readiness probe and GPU fallback alert."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.secrets import load_or_create_secrets
from host.platform.fake import FakePlatform

PORT = 32141
GB = 1024 ** 3


def _client(tmp_path, monkeypatch, hardware):
    monkeypatch.setenv("STARPARTY_HARDWARE_JSON", json.dumps(hardware))
    cfg = default_config()
    cfg["port"] = PORT
    cfg["disk_cap_gb"] = 0
    cfg["min_free_gb"] = 0
    cfg["stack_backend"] = hardware.get("stack_backend_requested") or "auto"
    save_config(tmp_path / "config.json", cfg)
    secrets = load_or_create_secrets(tmp_path / "secrets.json")
    state = build_state(
        root=tmp_path,
        config=cfg,
        secrets_data=secrets,
        port=PORT,
        platform=FakePlatform(),
        stubs=True,
    )
    app = create_app(state, mount_backend=False)
    client = TestClient(app, base_url=f"http://127.0.0.1:{PORT}")
    client.host_key = secrets["host_key"]
    return client


def _auth(client):
    response = client.post("/host/api/session", json={"key": client.host_key})
    assert response.status_code == 200, response.text
    return client


def test_host_readiness_reports_probe_and_tier(tmp_path, monkeypatch):
    hardware = {
        "gpu_model": "RTX 2060",
        "vram_bytes": 6 * GB,
        "ram_bytes": 16 * GB,
        "cpu_cores": 6,
        "free_disk_bytes": 80 * GB,
        "stack_backend_requested": "auto",
        "stack_backend_active": "cuda",
        "gpu_stacking_active": True,
    }
    client = _auth(_client(tmp_path, monkeypatch, hardware))
    body = client.get("/host/api/readiness").json()
    assert body["tier"] == "large"
    assert body["max_party_size"] <= 12
    assert body["hardware"]["gpu_model"] == "RTX 2060"
    assert body["gpu_fallback"]["show"] is False
    status = client.get("/host/api/status").json()
    assert status["readiness"]["tier"] == "large"


def test_host_readiness_reports_apple_silicon_metal(tmp_path, monkeypatch):
    hardware = {
        "gpu_model": "Apple M2 Pro",
        "gpu_kind": "metal",
        "apple_chip": "M2 Pro",
        "apple_family": "M2",
        "apple_variant": "Pro",
        "vram_bytes": 32 * GB,
        "unified_memory_bytes": 32 * GB,
        "ram_bytes": 32 * GB,
        "cpu_cores": 12,
        "free_disk_bytes": 200 * GB,
        "stack_backend_requested": "auto",
        "stack_backend_active": "metal",
        "gpu_stacking_active": True,
    }
    client = _auth(_client(tmp_path, monkeypatch, hardware))
    body = client.get("/host/api/readiness").json()
    assert body["hardware"]["gpu_model"] == "Apple M2 Pro"
    assert body["tier"] == "large"
    assert body["gpu_fallback"]["show"] is False
    status = client.get("/host/api/status").json()
    assert status["readiness"]["hardware"]["apple_chip"] == "M2 Pro"


def test_host_status_warns_when_auto_falls_back_to_cpu(tmp_path, monkeypatch):
    hardware = {
        "gpu_model": "RTX 2060",
        "vram_bytes": 6 * GB,
        "ram_bytes": 16 * GB,
        "cpu_cores": 6,
        "free_disk_bytes": 80 * GB,
        "stack_backend_requested": "auto",
        "stack_backend_active": "cpu",
        "stack_backend_reason": "CuPy not available",
        "gpu_stacking_active": False,
    }
    client = _auth(_client(tmp_path, monkeypatch, hardware))
    body = client.get("/host/api/status").json()
    assert body["readiness"]["gpu_fallback"]["show"] is True
    assert "CPU" in body["readiness"]["gpu_fallback"]["body"]
