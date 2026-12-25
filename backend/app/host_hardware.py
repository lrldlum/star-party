"""Host hardware probe, GPU-fallback warning, and hardware-tiered party size caps.

A 26 MP ASI2600MC frame is about 313 MB as float32 RGB. The live accumulator keeps
sums and weights, so each ``(member, filter)`` costs about 626 MB of RAM. Tiers
use that budget together with VRAM or Apple unified memory, CPU cores, and free disk.
NVIDIA CUDA and Apple Silicon Metal (MPS) GPUs are both first-class host accelerators.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from typing import Any, Callable

# ASI2600MC: 6248 x 4176, float32 RGB.
FRAME_WIDTH = 6248
FRAME_HEIGHT = 4176
FRAME_RGB_BYTES = FRAME_WIDTH * FRAME_HEIGHT * 3 * 4  # 313_165_824 ≈ 313 MB
ACCUMULATOR_BYTES = 2 * FRAME_RGB_BYTES  # sums + weights ≈ 626 MB per (member, filter)

# Leave room for the OS, the live stack working copies, and the desktop.
RAM_RESERVE_BYTES = 4 * 1024 ** 3
DISK_BYTES_PER_MEMBER = 5 * 1024 ** 3

TIERS = ("small", "medium", "large", "mega")
TIER_CAPS = {"small": 4, "medium": 8, "large": 12, "mega": 24}

MINIMUM_REQUIREMENTS = {
    "ram_gb": 8,
    "cpu_cores": 4,
    "free_disk_gb": 20,
    "vram_gb": 0,
    "gpu": "Optional. CPU stacking works, but live updates are slower.",
    "notes": "A CUDA GPU or Apple Silicon Metal GPU is recommended so STACK_BACKEND=auto can stack on the GPU.",
}

RECOMMENDED_REQUIREMENTS = {
    "ram_gb": 16,
    "cpu_cores": 6,
    "free_disk_gb": 80,
    "vram_gb": 6,
    "gpu": (
        "NVIDIA GPU with 6 GB VRAM or more (RTX 2060 class) and CUDA/CuPy, "
        "or Apple Silicon with Metal and 16 GB unified memory."
    ),
    "notes": "16 GB RAM, 6 CPU cores, and 80 GB free disk keep a Large party comfortable.",
}

APPLE_CHIP_RE = re.compile(
    r"(?:Apple\s+)?(M[1-4])(?:\s+(Pro|Max|Ultra))?",
    re.IGNORECASE,
)

FALLBACK_TITLE = "GPU stacking is not active"
FALLBACK_BODY = (
    "STACK_BACKEND=auto fell back to the CPU. This host is not using the GPU, "
    "so live stacking will be slower than a CUDA or Metal machine."
)


def _gb(nbytes: int | float | None) -> float:
    if not nbytes:
        return 0.0
    return float(nbytes) / float(1024 ** 3)


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def requirements() -> dict[str, Any]:
    return {
        "minimum": dict(MINIMUM_REQUIREMENTS),
        "recommended": dict(RECOMMENDED_REQUIREMENTS),
        "frame_rgb_bytes": FRAME_RGB_BYTES,
        "accumulator_bytes": ACCUMULATOR_BYTES,
        "frame_note": (
            "Each 26 MP frame is about 313 MB as float32 RGB. "
            "Each (member, filter) accumulator is about 626 MB of RAM."
        ),
    }


def _override_hardware() -> dict[str, Any] | None:
    raw = (os.environ.get("STARPARTY_HARDWARE_JSON") or "").strip()
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _linux_ram_bytes() -> int | None:
    try:
        for line in open("/proc/meminfo", encoding="utf-8"):
            if line.startswith("MemTotal:"):
                parts = line.split()
                return int(parts[1]) * 1024
    except (OSError, IndexError, ValueError):
        return None
    return None


def _windows_ram_bytes() -> int | None:
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.ullTotalPhys)
    except Exception:
        return None
    return None


def _mac_ram_bytes() -> int | None:
    try:
        out = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True, timeout=2)
        return int(out.strip())
    except Exception:
        return None


def system_ram_bytes() -> int:
    if sys.platform.startswith("linux"):
        value = _linux_ram_bytes()
    elif sys.platform == "win32":
        value = _windows_ram_bytes()
    elif sys.platform == "darwin":
        value = _mac_ram_bytes()
    else:
        value = None
    if value:
        return value
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page = os.sysconf("SC_PAGE_SIZE")
        if pages > 0 and page > 0:
            return int(pages) * int(page)
    except (AttributeError, OSError, ValueError):
        pass
    return 0


def cpu_cores() -> int:
    return max(1, int(os.cpu_count() or 1))


def free_disk_bytes(path: str | None = None) -> int:
    target = path or os.environ.get("DATA_DIR") or os.getcwd()
    try:
        return int(shutil.disk_usage(target).free)
    except OSError:
        try:
            return int(shutil.disk_usage(os.getcwd()).free)
        except OSError:
            return 0


def _nvidia_smi() -> tuple[str | None, int | None]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None, None
    try:
        out = subprocess.check_output(
            [exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            text=True,
            timeout=2,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        return None, None
    line = (out or "").strip().splitlines()
    if not line:
        return None, None
    name, _, mem = line[0].partition(",")
    model = name.strip() or None
    try:
        # nvidia-smi reports MiB when nounits is set.
        vram = int(float(mem.strip()) * 1024 * 1024)
    except (TypeError, ValueError):
        vram = None
    return model, vram


def _cupy_gpu() -> tuple[str | None, int | None]:
    try:
        from .engine import gpu as gpu_mod
    except Exception:
        return None, None
    try:
        mods = gpu_mod.get_cupy()
    except Exception:
        mods = None
    if not mods:
        return None, None
    cp = mods[0]
    name = None
    vram = None
    try:
        name = gpu_mod.device_name(cp)
    except Exception:
        name = None
    try:
        props = cp.cuda.runtime.getDeviceProperties(cp.cuda.Device().id)
        raw = props.get("totalGlobalMem")
        if raw:
            vram = int(raw)
    except Exception:
        vram = None
    if vram is None:
        try:
            info = cp.cuda.runtime.memGetInfo()
            vram = int(info[1])
        except Exception:
            vram = None
    return name, vram


def parse_apple_chip(text: str | None) -> dict[str, str] | None:
    """Return ``{family, variant, label}`` for Apple M1/M2/M3/M4 Base/Pro/Max/Ultra."""
    if not text:
        return None
    match = APPLE_CHIP_RE.search(str(text))
    if not match:
        return None
    family = match.group(1).upper()
    variant = (match.group(2) or "Base").capitalize()
    if variant == "Base":
        label = f"Apple {family}"
    else:
        label = f"Apple {family} {variant}"
    return {"family": family, "variant": variant, "label": label}


def parse_system_profiler_displays(text: str | None) -> dict[str, Any]:
    """Read chipset, Metal support, and VRAM from ``system_profiler SPDisplaysDataType``."""
    blob = text or ""
    chipset = None
    metal = None
    vram_bytes = None
    for raw in blob.splitlines():
        line = raw.strip()
        lower = line.lower()
        if lower.startswith("chipset model:"):
            chipset = line.split(":", 1)[1].strip() or chipset
        elif lower.startswith("metal support:") or lower.startswith("metal:"):
            metal = line.split(":", 1)[1].strip() or metal
        elif "vram" in lower and ":" in line:
            value = line.split(":", 1)[1].strip()
            parsed = _parse_size_bytes(value)
            if parsed:
                vram_bytes = parsed
    chip = parse_apple_chip(chipset or blob)
    metal_ok = bool(metal) and "unsupported" not in metal.lower() and "not supported" not in metal.lower()
    if metal is None and chip:
        metal_ok = True
    return {
        "chipset": chipset,
        "metal_support": metal,
        "metal_supported": metal_ok,
        "vram_bytes": vram_bytes,
        "apple_chip": chip,
    }


def _parse_size_bytes(text: str) -> int | None:
    match = re.search(r"([0-9]*\.?[0-9]+)\s*(TB|GB|MB|KB)", text or "", re.IGNORECASE)
    if not match:
        return None
    value = float(match.group(1))
    unit = match.group(2).upper()
    scale = {"KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3, "TB": 1024 ** 4}[unit]
    return int(value * scale)


def _sysctl_text(name: str) -> str | None:
    try:
        out = subprocess.check_output(["sysctl", "-n", name], text=True, timeout=2, stderr=subprocess.DEVNULL)
    except Exception:
        return None
    value = (out or "").strip()
    return value or None


def _system_profiler_displays() -> str | None:
    exe = shutil.which("system_profiler")
    if not exe:
        return None
    try:
        return subprocess.check_output(
            [exe, "SPDisplaysDataType"],
            text=True,
            timeout=4,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        return None


def _pytorch_mps_available() -> bool:
    try:
        import torch  # noqa: WPS433 (optional Apple GPU probe)
    except Exception:
        return False
    try:
        backends = getattr(torch, "backends", None)
        mps = getattr(backends, "mps", None) if backends is not None else None
        if mps is None:
            return False
        return bool(mps.is_available())
    except Exception:
        return False


def _mlx_metal_name() -> str | None:
    try:
        from .engine import gpu as gpu_mod
        from .engine import gpu_metal
    except Exception:
        return None
    try:
        mods = gpu_mod.get_metal()
    except Exception:
        mods = None
    if mods:
        try:
            return gpu_metal.device_name(mods[0])
        except Exception:
            return "Apple GPU"
    try:
        mx, why = gpu_metal.probe()
    except Exception:
        return None
    if mx is None:
        return None
    try:
        return gpu_metal.device_name(mx)
    except Exception:
        return "Apple GPU"


def detect_apple_metal_gpu(
    *,
    platform: str | None = None,
    sysctl: Callable[[str], str | None] | None = None,
    profiler_text: str | None = None,
    mps_available: bool | None = None,
    mlx_name: str | None = None,
    ram_bytes: int | None = None,
) -> dict[str, Any] | None:
    """Detect an Apple Silicon / macOS Metal GPU without requiring MLX stacking.

    Looks at the chip brand, ``system_profiler SPDisplaysDataType``, unified memory,
    PyTorch MPS, and the existing MLX Metal probe. Returns None when no Metal GPU
    is present so the caller can fall back to CPU classification.
    """
    plat = platform if platform is not None else sys.platform
    read_sysctl = sysctl or _sysctl_text
    brand = None
    hw_model = None
    memsize = ram_bytes
    displays = profiler_text
    if plat == "darwin" or sysctl is not None or profiler_text is not None:
        brand = read_sysctl("machdep.cpu.brand_string") if sysctl or plat == "darwin" else None
        hw_model = read_sysctl("hw.model") if sysctl or plat == "darwin" else None
        if memsize is None and (sysctl or plat == "darwin"):
            raw_mem = read_sysctl("hw.memsize")
            try:
                memsize = int(raw_mem) if raw_mem else None
            except (TypeError, ValueError):
                memsize = None
        if displays is None and plat == "darwin":
            displays = _system_profiler_displays()
    parsed = parse_system_profiler_displays(displays)
    chip = parse_apple_chip(brand) or parsed.get("apple_chip") or parse_apple_chip(hw_model)
    mps = _pytorch_mps_available() if mps_available is None else bool(mps_available)
    mlx = mlx_name if mlx_name is not None else (_mlx_metal_name() if plat == "darwin" else None)
    metal_supported = bool(parsed.get("metal_supported")) or mps or bool(mlx) or bool(chip)
    if not metal_supported:
        return None
    if plat != "darwin" and sysctl is None and profiler_text is None and mps_available is None and mlx_name is None:
        return None
    unified = memsize or ram_bytes or system_ram_bytes() or None
    vram = parsed.get("vram_bytes") or unified
    model = None
    if chip:
        model = chip["label"]
    elif mlx and "FakeMetal" not in str(mlx):
        model = str(mlx)
    elif parsed.get("chipset"):
        model = str(parsed["chipset"])
    elif mps or mlx:
        model = "Apple Metal GPU"
    if not model:
        return None
    return {
        "gpu_model": model,
        "gpu_kind": "metal",
        "apple_chip": None if chip is None else chip["label"].replace("Apple ", ""),
        "apple_family": None if chip is None else chip["family"],
        "apple_variant": None if chip is None else chip["variant"],
        "vram_bytes": vram,
        "unified_memory_bytes": unified,
        "metal_supported": True,
        "mps_available": mps,
        "mlx_available": bool(mlx),
    }


def _metal_gpu() -> tuple[str | None, int | None]:
    detected = detect_apple_metal_gpu()
    if not detected:
        return None, None
    return detected.get("gpu_model"), detected.get("vram_bytes")


def stack_backends() -> tuple[str, str, str | None]:
    """Return (requested, active, reason). Never raises."""
    requested = (os.environ.get("STACK_BACKEND") or "cpu").strip().lower() or "cpu"
    try:
        from .engine import gpu as gpu_mod

        requested = gpu_mod.requested_mode()
        active = gpu_mod.backend_name()
        reason = gpu_mod.reason()
        return requested, active, reason
    except Exception as exc:
        return requested, "cpu", f"GPU detection failed ({exc.__class__.__name__})."


def gpu_fallback_alert(requested: str | None, active: str | None, reason: str | None = None) -> dict[str, Any]:
    """Warn when auto/cuda/metal silently runs on the CPU."""
    req = (requested or "cpu").strip().lower()
    act = (active or "cpu").strip().lower()
    silent = req in {"auto", "cuda", "metal"} and act == "cpu"
    body = FALLBACK_BODY
    if silent and reason:
        body = f"{FALLBACK_BODY} {reason}"
    return {
        "show": silent,
        "requested": req,
        "active": act,
        "title": FALLBACK_TITLE if silent else None,
        "body": body if silent else None,
        "reason": reason,
    }


def probe_hardware(*, disk_path: str | None = None) -> dict[str, Any]:
    """Read GPU model/VRAM, RAM, CPU cores, free disk, and the active stack backend."""
    override = _override_hardware()
    requested, active, reason = stack_backends()
    if override:
        hardware = {
            "gpu_model": override.get("gpu_model"),
            "vram_bytes": _as_int(override.get("vram_bytes"), 0) or None,
            "ram_bytes": _as_int(override.get("ram_bytes"), 0),
            "cpu_cores": max(1, _as_int(override.get("cpu_cores"), 1)),
            "free_disk_bytes": _as_int(override.get("free_disk_bytes"), 0),
            "stack_backend_requested": str(override.get("stack_backend_requested") or requested),
            "stack_backend_active": str(override.get("stack_backend_active") or active),
            "stack_backend_reason": override.get("stack_backend_reason", reason),
        }
        hardware["gpu_stacking_active"] = hardware["stack_backend_active"] in {"cuda", "metal"}
        if override.get("gpu_kind"):
            hardware["gpu_kind"] = override.get("gpu_kind")
        elif hardware["gpu_stacking_active"]:
            hardware["gpu_kind"] = hardware["stack_backend_active"]
        else:
            hardware["gpu_kind"] = override.get("gpu_kind") or ("metal" if override.get("apple_chip") else None)
        for key in ("apple_chip", "apple_family", "apple_variant", "unified_memory_bytes", "metal_supported", "mps_available"):
            if key in override:
                hardware[key] = override.get(key)
        return hardware

    gpu_model, vram = _cupy_gpu()
    gpu_kind = "cuda" if gpu_model else None
    apple = None
    if not gpu_model:
        apple = detect_apple_metal_gpu()
        if apple:
            gpu_model, vram = apple.get("gpu_model"), apple.get("vram_bytes")
            gpu_kind = "metal"
    smi_name, smi_vram = _nvidia_smi()
    if smi_name and not gpu_model:
        gpu_model = smi_name
        gpu_kind = gpu_kind or "cuda"
    if smi_vram and not vram:
        vram = smi_vram

    payload = {
        "gpu_model": gpu_model,
        "gpu_kind": gpu_kind,
        "vram_bytes": vram,
        "ram_bytes": system_ram_bytes(),
        "cpu_cores": cpu_cores(),
        "free_disk_bytes": free_disk_bytes(disk_path),
        "stack_backend_requested": requested,
        "stack_backend_active": active,
        "stack_backend_reason": reason,
        "gpu_stacking_active": active in {"cuda", "metal"},
    }
    if apple:
        payload.update({
            "apple_chip": apple.get("apple_chip"),
            "apple_family": apple.get("apple_family"),
            "apple_variant": apple.get("apple_variant"),
            "unified_memory_bytes": apple.get("unified_memory_bytes"),
            "metal_supported": apple.get("metal_supported"),
            "mps_available": apple.get("mps_available"),
        })
    return payload


def apple_silicon_tier(
    *,
    family: str | None,
    variant: str | None,
    unified_bytes: int | None,
    cores: int,
    disk_gb: float,
    gpu_active: bool,
) -> str:
    """Map an Apple Silicon chip and unified memory onto Small / Medium / Large / Mega."""
    if not gpu_active:
        ram_gb = _gb(unified_bytes)
        return _resource_tier(ram_gb=ram_gb, vram_gb=0, cores=cores, disk_gb=disk_gb, gpu_active=False)
    unified_gb = _gb(unified_bytes)
    kind = (variant or "Base").capitalize()
    if disk_gb < 20 or cores < 4 or unified_gb < 8:
        return "small"
    if kind == "Ultra" or unified_gb >= 64:
        tier = "mega"
    elif kind == "Max" or unified_gb >= 32:
        tier = "large"
    elif kind == "Pro" and unified_gb >= 32:
        tier = "large"
    elif kind == "Pro" and unified_gb >= 16:
        tier = "medium"
    elif unified_gb >= 16:
        # M1/M2/M3/M4 base with 16 GB unified memory: the documented Mac host.
        tier = "medium"
    else:
        tier = "small"
    if tier in {"large", "mega"} and disk_gb < 80:
        tier = "medium"
    if tier == "mega" and (disk_gb < 200 or cores < 8):
        tier = "large"
    return tier


def _resource_tier(*, ram_gb: float, vram_gb: float, cores: int, disk_gb: float, gpu_active: bool) -> str:
    if gpu_active and ram_gb >= 32 and vram_gb >= 8 and cores >= 8 and disk_gb >= 200:
        return "mega"
    if gpu_active and ram_gb >= 16 and vram_gb >= 6 and cores >= 6 and disk_gb >= 80:
        return "large"
    medium_gpu = (gpu_active and vram_gb >= 4) or (not gpu_active)
    if ram_gb >= 8 and cores >= 4 and disk_gb >= 40 and medium_gpu:
        return "medium"
    return "small"


def memory_member_cap(ram_bytes: int, *, filters: int = 1) -> int:
    usable = max(0, int(ram_bytes) - RAM_RESERVE_BYTES)
    per_member = ACCUMULATOR_BYTES * max(1, int(filters))
    return max(1, usable // per_member)


def disk_member_cap(free_disk_bytes: int) -> int:
    return max(1, int(free_disk_bytes) // DISK_BYTES_PER_MEMBER)


def classify_hardware(hardware: dict[str, Any] | None = None) -> dict[str, Any]:
    """Map a probe result onto Small / Medium / Large / Mega and a party-size cap."""
    hw = dict(hardware or probe_hardware())
    ram_bytes = _as_int(hw.get("ram_bytes"), 0)
    vram_bytes = _as_int(hw.get("vram_bytes"), 0)
    cores = max(1, _as_int(hw.get("cpu_cores"), 1))
    disk_bytes = _as_int(hw.get("free_disk_bytes"), 0)
    gpu_active = bool(hw.get("gpu_stacking_active")) or str(hw.get("stack_backend_active") or "") in {"cuda", "metal"}
    ram_gb = _gb(ram_bytes)
    vram_gb = _gb(vram_bytes)
    disk_gb = _gb(disk_bytes)
    apple = parse_apple_chip(str(hw.get("apple_chip") or hw.get("gpu_model") or ""))
    metal_host = str(hw.get("gpu_kind") or "") == "metal" or str(hw.get("stack_backend_active") or "") == "metal" or bool(apple)
    if metal_host and apple:
        unified = _as_int(hw.get("unified_memory_bytes"), 0) or ram_bytes or vram_bytes
        if not vram_bytes:
            vram_bytes = unified
            vram_gb = _gb(vram_bytes)
        tier = apple_silicon_tier(
            family=apple["family"],
            variant=hw.get("apple_variant") or apple["variant"],
            unified_bytes=unified,
            cores=cores,
            disk_gb=disk_gb,
            gpu_active=gpu_active,
        )
    else:
        tier = _resource_tier(ram_gb=ram_gb, vram_gb=vram_gb, cores=cores, disk_gb=disk_gb, gpu_active=gpu_active)
    ram_cap = memory_member_cap(ram_bytes)
    disk_cap = disk_member_cap(disk_bytes)
    tier_cap = TIER_CAPS[tier]
    max_party_size = max(1, min(tier_cap, ram_cap, disk_cap, 500))
    meets_minimum = ram_gb >= MINIMUM_REQUIREMENTS["ram_gb"] and cores >= MINIMUM_REQUIREMENTS["cpu_cores"] and disk_gb >= MINIMUM_REQUIREMENTS["free_disk_gb"]
    meets_recommended = (
        gpu_active
        and ram_gb >= RECOMMENDED_REQUIREMENTS["ram_gb"]
        and cores >= RECOMMENDED_REQUIREMENTS["cpu_cores"]
        and disk_gb >= RECOMMENDED_REQUIREMENTS["free_disk_gb"]
        and (vram_gb >= RECOMMENDED_REQUIREMENTS["vram_gb"] or (metal_host and ram_gb >= 16))
    )
    return {
        "tier": tier,
        "tier_label": tier.capitalize(),
        "max_party_size": max_party_size,
        "tier_cap": tier_cap,
        "ram_cap": ram_cap,
        "disk_cap": disk_cap,
        "meets_minimum": meets_minimum,
        "meets_recommended": meets_recommended,
        "gpu_stacking_active": gpu_active,
        "ram_gb": round(ram_gb, 2),
        "vram_gb": round(vram_gb, 2),
        "free_disk_gb": round(disk_gb, 2),
        "cpu_cores": cores,
    }


def host_readiness(*, disk_path: str | None = None) -> dict[str, Any]:
    hardware = probe_hardware(disk_path=disk_path)
    classified = classify_hardware(hardware)
    fallback = gpu_fallback_alert(
        hardware.get("stack_backend_requested"),
        hardware.get("stack_backend_active"),
        hardware.get("stack_backend_reason"),
    )
    return {
        "requirements": requirements(),
        "hardware": hardware,
        "gpu_fallback": fallback,
        "tier": classified["tier"],
        "tier_label": classified["tier_label"],
        "max_party_size": classified["max_party_size"],
        "meets_minimum": classified["meets_minimum"],
        "meets_recommended": classified["meets_recommended"],
        "classification": classified,
    }


def hardware_party_cap() -> int:
    """Current hardware-tiered max imaging members. Cached per process is unnecessary; the probe is cheap."""
    if (os.environ.get("STARPARTY_ENFORCE_HOST_CAP") or "1").strip() == "0":
        return 500
    try:
        return int(classify_hardware()["max_party_size"])
    except Exception:
        return TIER_CAPS["small"]


def clamp_max_rigs(value: int | None) -> int:
    requested = TIER_CAPS["large"] if value is None else max(1, min(int(value), 500))
    return max(1, min(requested, hardware_party_cap()))
