"""Which share and folders the host scans, from the per-frame-type setting (app/asiair_paths.py).

A slot that is set scans only its drive + folder. A slot that is not set keeps the ASIAIR defaults on the
active share (Autorun/Light, Plan/Light, Plan, and the calibration folders beside them).
"""

from __future__ import annotations

from host.asiair.import_pick import share_for_drive
from host.asiair.names import CALIBRATION_ROOTS, LIGHT_ROOTS

SLOTS = ("light", "dark", "flat", "bias")
# Setting drive id -> import_pick drive id.
PICK_DRIVE = {"emmc": "onboard", "usb": "usb", "sd": "sd"}


def _clean(paths: dict | None) -> dict:
    out = {slot: None for slot in SLOTS}
    for slot in SLOTS:
        item = (paths or {}).get(slot)
        if isinstance(item, dict) and item.get("drive") in PICK_DRIVE:
            out[slot] = {"drive": item["drive"], "folder": str(item.get("folder") or "").strip("/")}
    return out


def any_set(paths: dict | None) -> bool:
    return any(v is not None for v in _clean(paths).values())


def slot_share(paths: dict | None, slot: str, share_names: list[str]) -> str | None:
    item = _clean(paths)[slot]
    if item is None:
        return None
    return share_for_drive(PICK_DRIVE[item["drive"]], share_names)


def missing_slots(paths: dict | None, share_names: list[str]) -> list[str]:
    """Slots whose chosen drive is not exported right now (USB unplugged): nothing is scanned for them."""
    clean = _clean(paths)
    return [slot for slot in SLOTS if clean[slot] is not None and slot_share(paths, slot, share_names) is None]


def scan_plan(paths: dict | None, share_names: list[str], active_share: str) -> list[tuple[str, str]]:
    """(share, root) pairs to walk, lights first. Defaults stay on the active share."""
    clean = _clean(paths)
    plan: list[tuple[str, str]] = []

    def add(share: str, root: str) -> None:
        if (share, root) not in plan:
            plan.append((share, root))

    if clean["light"] is not None:
        share = slot_share(paths, "light", share_names)
        if share:
            add(share, clean["light"]["folder"])
    else:
        for root in LIGHT_ROOTS:
            add(active_share, root)
    defaults_needed = False
    for slot in ("dark", "flat", "bias"):
        if clean[slot] is None:
            defaults_needed = True
            continue
        share = slot_share(paths, slot, share_names)
        if share:
            add(share, clean[slot]["folder"])
    if defaults_needed:
        for root in CALIBRATION_ROOTS:
            if not root.startswith("Plan/"):
                add(active_share, root)
    return plan


def light_folder(paths: dict | None) -> str | None:
    item = _clean(paths)["light"]
    return None if item is None else item["folder"]
