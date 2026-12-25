"""Hardware probe classification, GPU fallback warning, and party-size caps."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import party_routes
from app.db import Base
from app.host_hardware import (
    ACCUMULATOR_BYTES,
    FRAME_RGB_BYTES,
    apple_silicon_tier,
    classify_hardware,
    clamp_max_rigs,
    detect_apple_metal_gpu,
    gpu_fallback_alert,
    hardware_party_cap,
    host_readiness,
    parse_apple_chip,
    parse_system_profiler_displays,
)
from app.models import User
from app.party_access import capacity_of
from app.security import user_token

GB = 1024 ** 3


def _hw(**overrides):
    base = {
        "gpu_model": None,
        "vram_bytes": 0,
        "ram_bytes": 4 * GB,
        "cpu_cores": 2,
        "free_disk_bytes": 10 * GB,
        "stack_backend_requested": "auto",
        "stack_backend_active": "cpu",
        "gpu_stacking_active": False,
    }
    base.update(overrides)
    return base


TIER_FIXTURES = {
    "small": _hw(),
    "medium": _hw(
        gpu_model="GTX 1650",
        vram_bytes=4 * GB,
        ram_bytes=8 * GB,
        cpu_cores=4,
        free_disk_bytes=40 * GB,
        stack_backend_active="cuda",
        gpu_stacking_active=True,
    ),
    "large": _hw(
        gpu_model="RTX 2060",
        vram_bytes=6 * GB,
        ram_bytes=16 * GB,
        cpu_cores=6,
        free_disk_bytes=80 * GB,
        stack_backend_active="cuda",
        gpu_stacking_active=True,
    ),
    "mega": _hw(
        gpu_model="RTX 4070",
        vram_bytes=12 * GB,
        ram_bytes=64 * GB,
        cpu_cores=16,
        free_disk_bytes=400 * GB,
        stack_backend_active="cuda",
        gpu_stacking_active=True,
    ),
}


def test_memory_constants_match_26mp_float32_rgb():
    assert FRAME_RGB_BYTES == 6248 * 4176 * 3 * 4
    assert ACCUMULATOR_BYTES == 2 * FRAME_RGB_BYTES
    assert 300_000_000 < FRAME_RGB_BYTES < 330_000_000
    assert 600_000_000 < ACCUMULATOR_BYTES < 650_000_000


@pytest.mark.parametrize("tier", ["small", "medium", "large", "mega"])
def test_classify_hardware_covers_every_tier(tier):
    result = classify_hardware(TIER_FIXTURES[tier])
    assert result["tier"] == tier
    assert result["max_party_size"] >= 1
    if tier == "small":
        assert result["max_party_size"] <= 4
    if tier == "mega":
        assert result["max_party_size"] >= result["tier_cap"] or result["max_party_size"] == 24


def test_cpu_only_medium_hardware_does_not_become_large():
    cpu_box = _hw(
        ram_bytes=32 * GB,
        cpu_cores=12,
        free_disk_bytes=400 * GB,
        stack_backend_active="cpu",
        gpu_stacking_active=False,
    )
    result = classify_hardware(cpu_box)
    assert result["tier"] == "medium"
    assert result["gpu_stacking_active"] is False


def test_gpu_fallback_alert_when_auto_lands_on_cpu():
    alert = gpu_fallback_alert("auto", "cpu", "CuPy not available")
    assert alert["show"] is True
    assert "CPU" in (alert["body"] or "")
    quiet = gpu_fallback_alert("cpu", "cpu", "STACK_BACKEND=cpu")
    assert quiet["show"] is False
    gpu = gpu_fallback_alert("auto", "cuda", "ok")
    assert gpu["show"] is False
    metal = gpu_fallback_alert("auto", "metal", "ok")
    assert metal["show"] is False


def test_host_readiness_uses_override_and_reports_fallback(monkeypatch):
    monkeypatch.setenv(
        "STARPARTY_HARDWARE_JSON",
        json.dumps({
            **TIER_FIXTURES["small"],
            "stack_backend_requested": "auto",
            "stack_backend_active": "cpu",
            "stack_backend_reason": "CuPy not available",
        }),
    )
    ready = host_readiness()
    assert ready["tier"] == "small"
    assert ready["gpu_fallback"]["show"] is True
    assert ready["requirements"]["minimum"]["ram_gb"] == 8
    assert ready["requirements"]["recommended"]["vram_gb"] == 6
    assert ready["hardware"]["cpu_cores"] == 2
    assert "313 MB" in ready["requirements"]["frame_note"]


def test_clamp_and_capacity_follow_hardware_cap(monkeypatch):
    monkeypatch.setenv("STARPARTY_HARDWARE_JSON", json.dumps(TIER_FIXTURES["small"]))
    assert hardware_party_cap() <= 4
    assert clamp_max_rigs(12) == hardware_party_cap()

    class Party:
        max_rigs = 12

    assert capacity_of(Party()) == hardware_party_cap()


@pytest.fixture()
def party_env(monkeypatch, tmp_path):
    monkeypatch.setenv("STARPARTY_HARDWARE_JSON", json.dumps(TIER_FIXTURES["small"]))
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(party_routes, "session", Session)
    db = Session()
    names = ("Justin", "Amy", "Eve", "Sam", "Rio", "Ned")
    users = [User(email=f"{n.lower()}@example.com", password_hash="x", display_name=n) for n in names]
    db.add_all(users)
    db.commit()
    app = FastAPI()
    app.include_router(party_routes.router)
    client = TestClient(app)
    auth = {u.display_name: {"Authorization": f"Bearer {user_token(u.id)}"} for u in users}
    yield client, auth
    db.close()


def test_backend_enforces_hardware_cap_when_members_join(party_env):
    client, auth = party_env
    ready = client.get("/api/host/readiness", headers=auth["Justin"])
    assert ready.status_code == 200
    cap = ready.json()["max_party_size"]
    assert cap <= 4
    made = client.post(
        "/api/parties",
        json={"target": {"name": "M42", "ra": 83.82, "dec": -5.39}, "max_rigs": 12, "name": "Capped"},
        headers=auth["Justin"],
    )
    assert made.status_code == 200, made.text
    party = made.json()
    assert party["max_rigs"] <= cap
    pid = party["id"]
    guests = ["Amy", "Eve", "Sam", "Rio", "Ned"]
    joined = 1  # host
    blocked = None
    for name in guests:
        response = client.post(f"/api/parties/{pid}/join", json={"role": "contributor"}, headers=auth[name])
        if joined >= cap:
            blocked = response
            break
        assert response.status_code == 200, response.text
        joined += 1
    assert blocked is not None
    assert blocked.status_code == 409
    assert "capacity" in blocked.json()["detail"].lower()


def test_readiness_requires_sign_in(party_env):
    client, _auth = party_env
    assert client.get("/api/host/readiness").status_code == 401


PROFILER_M2_PRO = """
Graphics/Displays:

    Apple M2 Pro:

      Chipset Model: Apple M2 Pro
      Type: GPU
      Bus: Built-In
      Total Number of Cores: 19
      Vendor: Apple (0x106b)
      Metal Support: Metal 3
"""

PROFILER_INTEL = """
Graphics/Displays:

    Intel Iris Plus Graphics 645:

      Chipset Model: Intel Iris Plus Graphics 645
      Metal Support: Metal 3
      VRAM (Dynamic, Max): 1536 MB
"""


def test_parse_apple_silicon_chip_variants():
    assert parse_apple_chip("Apple M1") == {"family": "M1", "variant": "Base", "label": "Apple M1"}
    assert parse_apple_chip("Apple M2 Pro")["variant"] == "Pro"
    assert parse_apple_chip("Apple M3 Max")["label"] == "Apple M3 Max"
    assert parse_apple_chip("Apple M4 Ultra")["family"] == "M4"
    assert parse_apple_chip("Intel Core i7") is None


def test_system_profiler_reports_apple_metal_and_intel_metal():
    apple = parse_system_profiler_displays(PROFILER_M2_PRO)
    assert apple["apple_chip"]["label"] == "Apple M2 Pro"
    assert apple["metal_supported"] is True
    intel = parse_system_profiler_displays(PROFILER_INTEL)
    assert intel["chipset"].startswith("Intel")
    assert intel["metal_supported"] is True
    assert intel["vram_bytes"] == 1536 * 1024 ** 2


def _mac_sysctl(brand, mem_gb):
    values = {
        "machdep.cpu.brand_string": brand,
        "hw.model": "Mac15,6",
        "hw.memsize": str(mem_gb * GB),
    }
    return lambda name: values.get(name)


def test_detect_apple_silicon_from_sysctl_profiler_and_mps():
    detected = detect_apple_metal_gpu(
        platform="darwin",
        sysctl=_mac_sysctl("Apple M2 Pro", 32),
        profiler_text=PROFILER_M2_PRO,
        mps_available=True,
        mlx_name=None,
        ram_bytes=32 * GB,
    )
    assert detected is not None
    assert detected["gpu_model"] == "Apple M2 Pro"
    assert detected["gpu_kind"] == "metal"
    assert detected["apple_variant"] == "Pro"
    assert detected["unified_memory_bytes"] == 32 * GB
    assert detected["mps_available"] is True


def test_detect_apple_metal_falls_back_when_no_metal_gpu():
    none = detect_apple_metal_gpu(
        platform="darwin",
        sysctl=_mac_sysctl("Intel Core i7", 16),
        profiler_text="Chipset Model: Display\nMetal Support: Unsupported\n",
        mps_available=False,
        mlx_name=None,
        ram_bytes=16 * GB,
    )
    assert none is None
    linux = detect_apple_metal_gpu(platform="linux", mps_available=False, mlx_name=None)
    assert linux is None


@pytest.mark.parametrize(
    "chip,variant,mem_gb,cores,disk_gb,expected",
    [
        ("M1", "Base", 8, 8, 80, "small"),
        ("M1", "Base", 16, 8, 80, "medium"),
        ("M2", "Pro", 16, 10, 80, "medium"),
        ("M2", "Pro", 32, 12, 120, "large"),
        ("M3", "Max", 64, 14, 200, "mega"),
        ("M4", "Ultra", 128, 24, 400, "mega"),
    ],
)
def test_apple_silicon_tiers_follow_chip_and_unified_memory(chip, variant, mem_gb, cores, disk_gb, expected):
    label = f"Apple {chip}" if variant == "Base" else f"Apple {chip} {variant}"
    hardware = _hw(
        gpu_model=label,
        gpu_kind="metal",
        apple_chip=f"{chip} {variant}" if variant != "Base" else chip,
        apple_family=chip,
        apple_variant=variant,
        vram_bytes=mem_gb * GB,
        unified_memory_bytes=mem_gb * GB,
        ram_bytes=mem_gb * GB,
        cpu_cores=cores,
        free_disk_bytes=disk_gb * GB,
        stack_backend_requested="auto",
        stack_backend_active="metal",
        gpu_stacking_active=True,
    )
    result = classify_hardware(hardware)
    assert result["tier"] == expected
    assert apple_silicon_tier(
        family=chip,
        variant=variant,
        unified_bytes=mem_gb * GB,
        cores=cores,
        disk_gb=disk_gb,
        gpu_active=True,
    ) == expected


def test_apple_silicon_cpu_fallback_does_not_use_metal_tiers():
    hardware = _hw(
        gpu_model="Apple M2 Max",
        gpu_kind="metal",
        apple_chip="M2 Max",
        apple_family="M2",
        apple_variant="Max",
        vram_bytes=64 * GB,
        unified_memory_bytes=64 * GB,
        ram_bytes=64 * GB,
        cpu_cores=12,
        free_disk_bytes=400 * GB,
        stack_backend_requested="auto",
        stack_backend_active="cpu",
        stack_backend_reason="MLX not available",
        gpu_stacking_active=False,
    )
    result = classify_hardware(hardware)
    assert result["tier"] == "medium"
    assert result["gpu_stacking_active"] is False
    alert = gpu_fallback_alert("auto", "cpu", "MLX not available")
    assert alert["show"] is True
    quiet = gpu_fallback_alert("auto", "metal", "ok")
    assert quiet["show"] is False


def test_host_readiness_reports_apple_silicon_metal(monkeypatch):
    monkeypatch.setenv(
        "STARPARTY_HARDWARE_JSON",
        json.dumps({
            "gpu_model": "Apple M1",
            "gpu_kind": "metal",
            "apple_chip": "M1",
            "apple_family": "M1",
            "apple_variant": "Base",
            "vram_bytes": 16 * GB,
            "unified_memory_bytes": 16 * GB,
            "ram_bytes": 16 * GB,
            "cpu_cores": 8,
            "free_disk_bytes": 200 * GB,
            "stack_backend_requested": "auto",
            "stack_backend_active": "metal",
            "gpu_stacking_active": True,
        }),
    )
    ready = host_readiness()
    assert ready["hardware"]["gpu_model"] == "Apple M1"
    assert ready["hardware"]["gpu_kind"] == "metal"
    assert ready["tier"] == "medium"
    assert ready["gpu_fallback"]["show"] is False
    assert ready["meets_recommended"] is True

