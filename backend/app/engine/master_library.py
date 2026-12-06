"""QA 263bb4b P2-2a: reuse a member's calibration masters from an earlier stack ("Library masters").

On a slow ASIAIR link copying 15 calibration frames takes 20-30 minutes, so the first calibrated stack came 36 minutes
in. When this member already built masters that fit tonight's lights, the new stack is calibrated from its first light:

* dark: same camera, gain, offset, binning, frame size and Bayer pattern; exposure within 0.5 %; sensor temperature
  within 2 C (both temperatures must be known);
* bias: same camera, gain, offset, binning and size (temperature within 2 C when both are known);
* flat: same camera, binning and size, same filter, and taken the same night (within 18 h of the light);
* darkflat (flat darks): matched to the FLATS the way a dark is matched to lights: same camera, gain, offset,
  binning, size and Bayer pattern; exposure within 0.5 % (or 0.5 ms) of the flats'; sensor temperature within 2 C (both
  known), not checked for flats of 1 s or less. The same rule filters flat darks uploaded with a stack (set_calibration).
  ``light`` is then the first flat's frame_meta(), not a light's.

Masters are found only in this member's own folders (calib/<member>/<rig>) of their other stacks. What a master was
built from is recorded in provenance.json beside it (the header of its first raw frame); for stacks built before that
file existed, the first raw frame is read instead.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from astropy.io import fits

KINDS = ("bias", "dark", "flat", "darkflat")
DARKFLAT_NO_TEMP_S = 1.0  # flats this short: flat darks are matched without a temperature check
TEMP_TOL_C = 2.0
EXPTIME_TOL = 0.005
SAME_NIGHT_H = 18.0
MAX_STACKS = 60


def _f(v):
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return None


def _s(v):
    return None if v is None else str(v).strip().upper() or None


def frame_meta(h) -> dict:
    """The cards that decide whether a master fits a light (ASIAIR / ZWO names, with common fallbacks)."""
    g = h.get
    return {
        "camera": _s(g("INSTRUME")),
        "gain": _f(g("GAIN")),
        "offset": _f(g("OFFSET")),
        "xbin": int(_f(g("XBINNING")) or 1),
        "shape": [int(_f(g("NAXIS1")) or 0), int(_f(g("NAXIS2")) or 0)],
        "bayer": _s(g("BAYERPAT")),
        "exptime": _f(g("EXPTIME")) if g("EXPTIME") is not None else _f(g("EXPOSURE")),
        "temp": _f(g("CCD-TEMP")) if g("CCD-TEMP") is not None else _f(g("SET-TEMP")),
        "filter": _s(g("FILTER")),
        "date_obs": str(g("DATE-OBS") or "").strip() or None,
    }


def header_from_text(text: str) -> fits.Header:
    return fits.Header.fromstring(text[: 2880 * 36])


def _when(meta: dict):
    v = meta.get("date_obs")
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def match(kind: str, master: dict, light: dict) -> str | None:
    """None when the master fits the light, else why not."""
    if not light.get("camera") or master.get("camera") != light.get("camera"):
        return "different camera"
    if master.get("xbin") != light.get("xbin"):
        return "different binning"
    if master.get("shape") != light.get("shape"):
        return "different frame size"
    if master.get("bayer") != light.get("bayer"):
        return "different Bayer pattern"
    if kind in ("bias", "dark", "darkflat"):
        if master.get("gain") != light.get("gain"):
            return "different gain"
        if master.get("offset") is not None and light.get("offset") is not None and master["offset"] != light["offset"]:
            return "different offset"
    mt, lt = master.get("temp"), light.get("temp")
    if kind in ("dark", "darkflat"):
        me, le = master.get("exptime"), light.get("exptime")
        floor = 0.01 if kind == "dark" else 0.0005  # flats are often tens of ms (ASIAIR auto flats): 0.5 ms floor
        if not me or not le or abs(me - le) > max(floor, EXPTIME_TOL * le):
            return "different exposure"
        if kind == "darkflat" and le <= DARKFLAT_NO_TEMP_S:
            pass  # QA P3-C: dark current in a flat of <= 1 s is negligible, so the temperature is not checked
        elif mt is None or lt is None:
            return "sensor temperature unknown"
        elif abs(mt - lt) > TEMP_TOL_C:
            return f"sensor {mt:g} C vs {lt:g} C"
    if kind == "bias" and mt is not None and lt is not None and abs(mt - lt) > TEMP_TOL_C:
        return f"sensor {mt:g} C vs {lt:g} C"
    if kind == "flat":
        if master.get("filter") != light.get("filter"):
            return "different filter"
        a, b = _when(master), _when(light)
        if a is None or b is None:
            return "date unknown"
        if abs((a - b).total_seconds()) > SAME_NIGHT_H * 3600:
            return "flats from another night"
    return None


def provenance(folder: Path) -> dict:
    """kind -> {meta, frames} for the masters in one calib/<member>/<rig> folder."""
    out: dict = {}
    p = folder / "provenance.json"
    if p.exists():
        try:
            out = json.loads(p.read_text())
        except ValueError:
            out = {}
    for kind in KINDS:
        if kind in out or not (folder / f"master_{kind}.fits").exists():
            continue
        raw = sorted((folder / "raw" / kind).glob("*.fits")) if (folder / "raw" / kind).exists() else []
        if not raw:
            continue
        try:
            out[kind] = {"meta": frame_meta(fits.getheader(raw[0])), "frames": len(raw)}
        except Exception:
            continue
    return out


def write_provenance(folder: Path, built_from_raw: dict, keep: dict | None = None) -> dict:
    """Record what the masters in ``folder`` were built from: kinds rebuilt from raw frames get the first frame's
    header, kinds kept from a reused master keep their recorded provenance."""
    prov = {k: v for k, v in (keep or {}).items() if k in KINDS}
    for kind, paths in built_from_raw.items():
        if paths:
            try:
                prov[kind] = {"meta": frame_meta(fits.getheader(paths[0])), "frames": len(paths)}
            except Exception:
                pass
    tmp = folder / ".provenance.json.part"
    tmp.write_text(json.dumps(prov))
    tmp.replace(folder / "provenance.json")
    return prov


def find_masters(stacks_root: Path, member_id: str, light: dict, kinds, exclude_stack: str | None = None) -> tuple[dict, dict]:
    """Best matching master per kind from this member's other stacks (newest first).
    Returns (found: kind -> {stack, folder, meta, frames}, why_not: kind -> reason of the newest near miss)."""
    member_id = str(member_id)
    found: dict = {}
    why: dict = {}
    candidates = []
    for d in stacks_root.iterdir() if stacks_root.exists() else []:
        if d.name == exclude_stack or not (d / "calib" / member_id).is_dir():
            continue
        for rig in (d / "calib" / member_id).iterdir():
            if rig.is_dir():
                # master_synth_* is synthetic calibration from the lights. It is not a library master.
                newest = max((p.stat().st_mtime for p in rig.glob("master_*.fits")
                              if not p.name.startswith("master_synth_")), default=0.0)
                if newest:
                    candidates.append((newest, d.name, rig))
    candidates.sort(reverse=True)
    for _, stack, folder in candidates[:MAX_STACKS]:
        prov = provenance(folder)
        for kind in kinds:
            if kind in found or kind not in prov:
                continue
            reason = match(kind, prov[kind].get("meta") or {}, light)
            if reason is None:
                found[kind] = {"stack": stack, "folder": folder, "meta": prov[kind]["meta"],
                               "frames": prov[kind].get("frames")}
            else:
                why.setdefault(kind, reason)
        if all(k in found for k in kinds):
            break
    return found, {k: v for k, v in why.items() if k not in found}


def copy_master(src: Path, dst: Path) -> bool:
    """Copy one master and check it opens (a master being rebuilt in its own stack right now is skipped)."""
    part = dst.with_name(f".{dst.name}.part")
    try:
        shutil.copyfile(src, part)
        fits.getdata(part)
    except Exception:
        part.unlink(missing_ok=True)
        return False
    part.replace(dst)
    return True
