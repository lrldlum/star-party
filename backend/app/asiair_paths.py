"""ASIAIR storage and folder for each frame type (lights, darks, flats, bias and dark flats).

One setting per account, stored on the user row (users.asiair_paths, JSON). The iPhone app, the web
site and the Windows Host app all read and write it through GET/PUT /api/me/asiair-paths. The host's
own ASIAIR pull (host/asiair/source.py) uses the copy on the host account (host@localhost), which is the
account the Windows Host app signs in with. A slot that is not set keeps the ASIAIR default folders.
"""

from __future__ import annotations

import json
from typing import Callable

SLOTS: tuple[str, ...] = ("light", "dark", "flat", "bias")
SLOT_LABELS = {"light": "Lights", "dark": "Darks", "flat": "Flats", "bias": "Bias & dark flats"}
DRIVES: tuple[str, ...] = ("emmc", "usb", "sd")
DRIVE_LABELS = {"emmc": "Onboard (eMMC)", "usb": "USB drive", "sd": "SD card"}
# What the apps scan when a slot is not set. The ASIAIR keeps calibration beside the lights.
DEFAULT_FOLDERS: dict[str, list[str]] = {
    "light": ["Autorun/Light", "Plan/Light"],
    "dark": ["Autorun/Dark", "Plan/Dark"],
    "flat": ["Autorun/Flat", "Plan/Flat"],
    "bias": ["Autorun/Bias", "Plan/Bias", "Autorun/DarkFlat", "Plan/DarkFlat"],
}
MAX_FOLDER = 200


class PathsError(ValueError):
    pass


def clean_folder(raw: object) -> str:
    """Share-relative folder with "/" separators. "" is the drive root. No "..", no control characters."""
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise PathsError("The folder must be text.")
    if any(ord(ch) < 32 for ch in raw):
        raise PathsError("The folder name has a control character.")
    parts = [p.strip() for p in raw.replace("\\", "/").split("/")]
    parts = [p for p in parts if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise PathsError("The folder can't go above the drive.")
    folder = "/".join(parts)
    if len(folder) > MAX_FOLDER:
        raise PathsError("That folder path is too long.")
    return folder


def clean_slot(raw: object) -> dict | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise PathsError("Each frame type is {drive, folder} or null.")
    drive = str(raw.get("drive") or "").strip().lower()
    if drive == "onboard":
        drive = "emmc"
    if drive not in DRIVES:
        raise PathsError("Choose the onboard eMMC, the USB drive or the SD card.")
    return {"drive": drive, "folder": clean_folder(raw.get("folder"))}


def empty() -> dict:
    return {slot: None for slot in SLOTS}


def normalize(raw: object, base: dict | None = None) -> dict:
    """Validate a full or partial update. Slots not in `raw` keep their `base` value."""
    if not isinstance(raw, dict):
        raise PathsError("Send an object keyed by light, dark, flat and bias.")
    unknown = [k for k in raw if k not in SLOTS]
    if unknown:
        raise PathsError(f"Unknown frame type: {unknown[0]}.")
    out = dict(base or empty())
    for slot in SLOTS:
        if slot in raw:
            out[slot] = clean_slot(raw[slot])
    return out


def loads(text: str | None) -> dict:
    """Stored JSON to the full shape. Anything unreadable is treated as unset, never an error."""
    if not text:
        return empty()
    try:
        data = json.loads(text)
        return normalize(data if isinstance(data, dict) else {}, empty())
    except (ValueError, PathsError):
        out = empty()
        try:
            data = json.loads(text)
        except ValueError:
            return out
        for slot in SLOTS:
            try:
                out[slot] = clean_slot(data.get(slot)) if isinstance(data, dict) else None
            except PathsError:
                out[slot] = None
        return out


def dumps(paths: dict) -> str | None:
    full = normalize(paths, empty())
    return None if all(v is None for v in full.values()) else json.dumps(full, sort_keys=True)


def view(paths: dict) -> dict:
    return {
        "paths": normalize(paths, empty()),
        "defaults": DEFAULT_FOLDERS,
        "drives": [{"id": d, "label": DRIVE_LABELS[d]} for d in DRIVES],
        "slots": [{"id": s, "label": SLOT_LABELS[s]} for s in SLOTS],
    }


_listeners: dict[str, Callable[[str, dict], None]] = {}


def on_change(fn: Callable[[str, dict], None], key: str = "host") -> None:
    """The host process registers here so a change from any client reaches its ASIAIR pull at once.
    One listener per key: a new host app (tests build several) replaces the old one."""
    _listeners[key] = fn


def notify(email: str, paths: dict) -> None:
    for fn in list(_listeners.values()):
        try:
            fn(email, paths)
        except Exception:
            pass


def paths_for_email(email: str) -> dict:
    """The stored setting for one account (the host uses host@localhost). Unset on any DB error."""
    try:
        from sqlalchemy import select

        from .db import session
        from .models import User

        db = session()
        try:
            user = db.scalar(select(User).where(User.email == email))
            return loads(getattr(user, "asiair_paths", None) if user is not None else None)
        finally:
            db.close()
    except Exception:
        return empty()


def save_for_email(email: str, update: dict) -> dict:
    """Host-page writer (PUT /host/api/asiair/paths). Same row the apps use for that account."""
    from sqlalchemy import select

    from .db import session
    from .models import User

    db = session()
    try:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            raise PathsError("Sign in on the host once first.")
        merged = normalize(update, loads(user.asiair_paths))
        user.asiair_paths = dumps(merged)
        db.commit()
    finally:
        db.close()
    notify(email, merged)
    return merged
