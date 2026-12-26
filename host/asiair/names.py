"""ASIAIR folder and file-name rules. Port of the parts of names.ts that 3.9 uses."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

ASIAIR_SHARES = ["EMMC Images", "Udisk Images", "Images", "Samba"]
LIGHT_ROOTS = ["Autorun/Light", "Plan/Light", "Plan"]
# Sibling folders the ASIAIR stores calibration in. Counted, never pulled, unless the header says Light.
CALIBRATION_ROOTS = [
    "Autorun/Dark",
    "Autorun/Darks",
    "Autorun/Flat",
    "Autorun/Flats",
    "Autorun/Bias",
    "Autorun/Biases",
    "Autorun/DarkFlat",
    "Autorun/DarkFlats",
    "Autorun/FlatDark",
    "Autorun/FlatDarks",
    "Autorun/Dark Flats",
    "Autorun/Flat Darks",
    "Plan/Dark",
    "Plan/Darks",
    "Plan/Flat",
    "Plan/Flats",
    "Plan/Bias",
    "Plan/Biases",
    "Plan/DarkFlat",
    "Plan/FlatDark",
]

FITS_EXT = re.compile(r"\.(fit|fits|fts|xisf|tif|tiff)$", re.IGNORECASE)
DARKFLAT_NAME = re.compile(r"^(dark[ _-]?flats?|flat[ _-]?darks?)([_ .-]|$)", re.IGNORECASE)
DARKFLAT_DIR = re.compile(r"^(dark[ _-]?flats?|flat[ _-]?darks?)$", re.IGNORECASE)
SKIP_SEGMENTS = {
    "dark",
    "darks",
    "flat",
    "flats",
    "bias",
    "biases",
    "preview",
    "previews",
    "master",
    "masters",
    "stack",
    "stacked",
    "darkflat",
    "darkflats",
    "flatdark",
    "flatdarks",
    "dark flats",
    "flat darks",
}
SKIP_PREFIX = re.compile(r"^(dark|flat|bias|preview|stacked|stack_|dso_stacked|master|darkflat|flatdark)", re.IGNORECASE)
ASIAIR_SSID = re.compile(r"^ASIAIR[_-]?", re.IGNORECASE)
DERIVED_SEGMENTS = {"preview", "previews", "stack", "stacked", "master", "masters"}
DERIVED_PREFIX = re.compile(r"^(preview|stacked|stack_|dso_stacked|master)", re.IGNORECASE)

_FOLDER_KIND = {
    "dark": "dark",
    "darks": "dark",
    "flat": "flat",
    "flats": "flat",
    "bias": "bias",
    "biases": "bias",
    "darkflat": "darkflat",
    "darkflats": "darkflat",
    "flatdark": "darkflat",
    "flatdarks": "darkflat",
    "dark flats": "darkflat",
    "flat darks": "darkflat",
}


@dataclass(frozen=True)
class NameMeta:
    exptime: float | None = None
    gain: int | None = None
    filter: str | None = None
    ccd_temp: float | None = None
    captured_at: float | None = None
    binning: int | None = None


def is_asiair_ssid(ssid: str | None) -> bool:
    return bool(ssid) and ASIAIR_SSID.match(ssid) is not None


def subnet_hosts(local_ip: str) -> list[str]:
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)\.(\d+)", local_ip or "")
    if not match:
        return []
    base = f"{match.group(1)}.{match.group(2)}.{match.group(3)}."
    own = int(match.group(4))
    return [base + str(i) for i in range(1, 255) if i != own]


def in_hotspot_net(ip: str | None) -> bool:
    parts = (ip or "").split(".")
    if len(parts) != 4:
        return False
    try:
        nums = [int(part) for part in parts]
    except ValueError:
        return False
    return nums[0] == 10 and nums[1] == 0 and nums[2] == 0 and 0 <= nums[3] <= 255


def _parts(path: str) -> list[str]:
    return [part for part in path.split("/") if part]


def is_fits_name(name: str) -> bool:
    return bool(name) and not name.startswith(".") and FITS_EXT.search(name) is not None


def is_derived_product(path: str) -> bool:
    """Section 3.9 step 1: never a frame, header ignored."""
    parts = _parts(path)
    name = parts[-1] if parts else ""
    if not is_fits_name(name):
        return True
    if any(part.lower() in DERIVED_SEGMENTS for part in parts):
        return True
    if DERIVED_PREFIX.match(name):
        return True
    return False


def calibration_kind_of(path: str) -> str | None:
    parts = _parts(path)
    name = parts[-1] if parts else ""
    if not is_fits_name(name):
        return None
    if DARKFLAT_NAME.match(name) or any(DARKFLAT_DIR.match(part) for part in parts[:-1]):
        return "darkflat"
    for kind in ("flat", "dark", "bias"):
        if name.lower().startswith(kind):
            return kind
    for segment in parts[:-1]:
        kind = _FOLDER_KIND.get(segment.lower())
        if kind:
            return kind
    return None


def is_light_path(path: str) -> bool:
    """True for a light sub we should pull when the header does not decide. Paths use '/'."""
    parts = _parts(path)
    name = parts[-1] if parts else ""
    if not is_fits_name(name) or SKIP_PREFIX.match(name):
        return False
    for segment in parts[:-1]:
        if segment.lower() in SKIP_SEGMENTS:
            return False
    return True


def fallback_frame_type(path: str) -> str | None:
    """Folder and name rules. None means 'not a frame', not 'light'."""
    kind = calibration_kind_of(path)
    if kind:
        return kind
    if is_light_path(path):
        return "light"
    return None


def parse_asiair_name(name: str) -> NameMeta:
    exptime = gain = ccd = captured = binning = None
    filt = None
    exp = re.search(r"_(\d+(?:\.\d+)?)(ms|s)_", name)
    if exp:
        exptime = float(exp.group(1)) / (1000 if exp.group(2) == "ms" else 1)
    gain_m = re.search(r"_gain(\d+)", name, re.IGNORECASE)
    if gain_m:
        gain = int(gain_m.group(1))
    bin_m = re.search(r"_Bin(\d)", name, re.IGNORECASE)
    if bin_m:
        binning = int(bin_m.group(1))
    temp = re.search(r"_(-?\d+(?:\.\d+)?)C_", name)
    if temp:
        ccd = float(temp.group(1))
    ts = re.search(r"_(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})", name)
    if ts:
        captured = datetime(
            int(ts.group(1)),
            int(ts.group(2)),
            int(ts.group(3)),
            int(ts.group(4)),
            int(ts.group(5)),
            int(ts.group(6)),
        ).timestamp()
    filt_m = re.search(r"_Bin\d_(?:[^_]+_)?([A-Za-z]{1,6}|Ha|OIII|SII)_gain", name)
    if filt_m and not filt_m.group(1)[:1].isdigit() and not re.search(r"MC$|MM$", filt_m.group(1)):
        filt = filt_m.group(1)
    return NameMeta(exptime=exptime, gain=gain, filter=filt, ccd_temp=ccd, captured_at=captured, binning=binning)


def night_of(epoch_s: float) -> str:
    """Local date of (time - 12 h), so 01:00 counts as the previous evening."""
    moment = datetime.fromtimestamp(epoch_s) - timedelta(hours=12)
    return f"{moment.year:04d}-{moment.month:02d}-{moment.day:02d}"
