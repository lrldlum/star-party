"""Which ASIAIR drive and target folder the host pulls, and when a frame was taken.

Share names are what ZWO exports over SMB. Onboard is ``EMMC Images``. A USB
disk is ``Udisk Images`` (the name this host already uses; ZWO calls a USB
stick a U disk). ``USB Images`` is the same choice when a unit exports that
name instead. An SD card is ``SD Images``. ``TF Images`` is the same choice
(TF card is a microSD). ``Images`` and ``Samba`` still identify an ASIAIR, and
they are not a drive the picker offers.
"""

from __future__ import annotations

import re

from host.asiair.names import parse_asiair_name

DRIVES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("onboard", "Onboard", ("EMMC Images",)),
    ("usb", "USB", ("Udisk Images", "USB Images")),
    ("sd", "SD", ("SD Images", "TF Images")),
)

_LIGHT_ROOTS = ("Autorun/Light", "Plan/Light")


def drive_share_names() -> list[str]:
    names: list[str] = []
    for _drive_id, _label, shares in DRIVES:
        names.extend(shares)
    return names


def present_drives(share_names: list[str]) -> list[dict]:
    """Onboard, USB, and SD, only when that share is actually exported."""
    have = set(share_names)
    found: list[dict] = []
    for drive_id, label, shares in DRIVES:
        for share in shares:
            if share in have:
                found.append({"id": drive_id, "label": label, "share": share})
                break
    return found


def share_for_drive(drive_id: str | None, share_names: list[str]) -> str | None:
    if not drive_id:
        return None
    for item in present_drives(share_names):
        if item["id"] == drive_id:
            return str(item["share"])
    return None


def _norm(name: str) -> str:
    return re.sub(r"[\s\-_]+", "", name or "").casefold()


def match_target_folder(folders: list[str], target: str | None) -> str | None:
    """``IC342`` matches ``IC 342``, ``IC-342``, and ``IC_342``. The stored name is returned."""
    want = _norm(target or "")
    if not want:
        return None
    for folder in folders:
        if _norm(folder) == want:
            return folder
    return None


def light_folder_names(share) -> list[str]:
    """Target directories under Autorun/Light and Plan/Light. Missing roots are skipped."""
    found: list[str] = []
    seen: set[str] = set()
    for root in _LIGHT_ROOTS:
        try:
            entries = share.scandir(root)
        except FileNotFoundError:
            continue
        for entry in entries:
            name = str(getattr(entry, "name", "") or "")
            if not name or name.startswith(".") or not getattr(entry, "is_dir", False):
                continue
            if name in seen:
                continue
            seen.add(name)
            found.append(name)
    return found


def in_target_folder(path: str, folder: str) -> bool:
    parts = [part for part in path.split("/") if part]
    if len(parts) < 4 or not folder:
        return False
    return parts[0].lower() in {"autorun", "plan"} and parts[1].lower() == "light" and parts[2] == folder


def capture_epoch(name: str, mtime_ns: int) -> float:
    """Capture time from the ASIAIR filename (the ASIAIR's clock), else the file mtime.

    ``Light_IC 342_..._20261202-022320_....fit`` is 2026-12-02 02:23:20 on that clock.
    The clock matches the computer's zone. Party start is a UTC epoch, so a frame taken
    after the party began is not skipped when the zone is America/New_York (UTC−5).
    """
    captured = parse_asiair_name(name).captured_at
    if captured is not None:
        return float(captured)
    return int(mtime_ns) / 1_000_000_000
