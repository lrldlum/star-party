"""ZWO Seestar S50 / S30 names, cameras, and sealed-instrument optics.

Individual subs are ``Light_*.fit`` under ``MyWorks/<target>_sub``. The device
stack is ``Stacked_*.fit`` (older firmware: ``DSO_Stacked_*.fit``) and is never
a light. Headers usually carry INSTRUME; some files only name the model on
TELESCOP or CREATOR. Focal length and pixel size are filled from the model
when the header left them empty.
"""

from __future__ import annotations

import re
from pathlib import Path

S50 = {
    "model": "Seestar S50",
    "camera": "Seestar S50",
    "telescope": "Seestar S50",
    "aperture_mm": 50.0,
    "focal_mm": 250.0,
    "pixel_um": 2.9,
    "width_px": 1920,
    "height_px": 1080,
    "sensor": "IMX462",
}
S30 = {
    "model": "Seestar S30",
    "camera": "Seestar S30",
    "telescope": "Seestar S30",
    "aperture_mm": 30.0,
    "focal_mm": 150.0,
    "pixel_um": 2.9,
    "width_px": 1920,
    "height_px": 1080,
    "sensor": "IMX662",
}

_MODEL_RE = re.compile(r"seestar[\s_-]*s?(50|30)\b", re.IGNORECASE)
_STACKED_NAME = re.compile(r"^(dso_)?stacked([_ .-]|$)", re.IGNORECASE)
_LIGHT_NAME = re.compile(r"^light([_ .-]|$)", re.IGNORECASE)
_NAME_META = re.compile(
    r"^Light_(?P<object>.+)_(?P<exptime>\d+(?:\.\d+)?)s_(?P<filter>[A-Za-z0-9]+)_(?P<stamp>\d{8}-\d{6})",
    re.IGNORECASE,
)


def model_from_text(*parts: str | None) -> str | None:
    """Canonical ``Seestar S50`` / ``Seestar S30`` when any text names the model."""
    blob = " ".join(str(part) for part in parts if part)
    match = _MODEL_RE.search(blob)
    if not match:
        if re.search(r"\bseestar\b", blob, re.IGNORECASE):
            return "Seestar"
        return None
    return f"Seestar S{match.group(1)}"


def optics_for(model: str | None) -> dict | None:
    key = model_from_text(model)
    if key == "Seestar S50":
        return dict(S50)
    if key == "Seestar S30":
        return dict(S30)
    return None


def is_stacked_name(name: str) -> bool:
    return bool(name) and _STACKED_NAME.match(Path(name).name) is not None


def is_light_name(name: str) -> bool:
    base = Path(name).name
    return bool(base) and _LIGHT_NAME.match(base) is not None and not is_stacked_name(base)


def is_sub_folder(name: str) -> bool:
    return bool(name) and name.lower().endswith("_sub")


def parse_light_name(name: str) -> dict:
    """Target, exposure, filter, and timestamp from a Seestar ``Light_*`` filename."""
    match = _NAME_META.match(Path(name).name)
    if not match:
        return {}
    stamp = match.group("stamp")
    captured = None
    try:
        from datetime import datetime

        captured = datetime.strptime(stamp, "%Y%m%d-%H%M%S").timestamp()
    except ValueError:
        captured = None
    return {
        "object": match.group("object").strip(),
        "exptime": float(match.group("exptime")),
        "filter": match.group("filter"),
        "captured_at": captured,
    }


def camera_from_header(header) -> str | None:
    """Read INSTRUME / CAMERA / TELESCOP / CREATOR and keep a Seestar model name."""
    values = []
    for key in ("INSTRUME", "CAMERA", "TELESCOP", "CREATOR"):
        try:
            raw = header.get(key) if hasattr(header, "get") else header[key]
        except Exception:
            raw = None
        if raw not in (None, ""):
            values.append(str(raw).strip())
    for value in values:
        model = model_from_text(value)
        if model and model != "Seestar":
            return model
    for value in values:
        if value:
            return value
    return None


def fill_header(info, header=None, path: str | Path | None = None):
    """Fill missing Seestar camera / optics on a SubHeader. Existing cards win."""
    model = model_from_text(getattr(info, "instrument", None), getattr(info, "telescope", None))
    if model in (None, "Seestar") and header is not None:
        model = model_from_text(camera_from_header(header), getattr(info, "instrument", None))
    if model in (None, "Seestar") and path is not None:
        model = model_from_text(str(path), Path(path).name)
    optics = optics_for(model)
    if optics is None:
        if model and model != "Seestar" and not getattr(info, "instrument", None):
            info.instrument = model
        return info
    if not info.instrument or model_from_text(info.instrument) in (None, "Seestar"):
        info.instrument = optics["camera"]
    if not info.telescope:
        info.telescope = optics["telescope"]
    if not info.focallen:
        info.focallen = optics["focal_mm"]
    if not info.xpixsz:
        info.xpixsz = optics["pixel_um"]
    if info.focallen and info.xpixsz:
        info.pixscale = 206.265 * float(info.xpixsz) / float(info.focallen)
    if path is not None:
        named = parse_light_name(Path(path).name)
        if named.get("exptime") and not info.exptime:
            info.exptime = float(named["exptime"])
        if named.get("filter") and not info.filter_name:
            info.filter_name = str(named["filter"])
        if named.get("object") and not info.object_name:
            info.object_name = str(named["object"])
    return info
