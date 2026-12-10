"""Downloads of a party stack's masters: every filter master, the RGB and SHO composites and every saved
product (blends, RGB combine, palettes, Auto), as 32-bit float FITS (default, linear, for PixInsight),
16-bit TIFF or a stretched PNG / JPEG preview, one at a time or all in one zip.

Linear masters stay unstretched in FITS and TIFF (TIFF is scaled by one factor so nothing clips; the factor is
in the TIFF description). Products that are display-stretched already (palettes, Auto) are written as they are.
FITS headers carry FILTER, EXPTIME (total), NCOMBINE (sub count), OBJECT / TARGET and PARTY.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import tifffile
from astropy.io import fits
from PIL import Image

from .channels import CHANNELS, COLOR, combine_rgb
from .outputs import load_master_npy, master_npy_readable, to_uint8, to_uint16, write_master_fits
from .stretch import StretchParams, apply_stretch

FORMATS = {
    "fits": ("fits", "application/fits"),
    "tiff": ("tif", "image/tiff"),
    "png": ("png", "image/png"),
    "jpeg": ("jpg", "image/jpeg"),
}
LABELS = {COLOR: "Color (OSC)", "L": "L", "R": "R", "G": "G", "B": "B", "Ha": "Ha", "OIII": "OIII", "SII": "SII"}
COMPOSITES = {"RGB": ("R", "G", "B"), "SHO": ("SII", "Ha", "OIII")}  # planes R, G, B
_PRODUCT = re.compile(r"^(blend-(Ha|OIII|SII)_(R|G|B|L)|combine-(color|rgb)|palette-(HOO|Foraxx|SHO)|auto)$")


class DownloadError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


@dataclass
class Payload:
    data: np.ndarray
    meta: dict | None  # for masters / composites built here
    header: fits.Header | None  # for saved products (their FITS header is kept)
    linear: bool
    label: str  # file-name part: Ha, Color, RGB, SHO, HaRGB, HOO, ...


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9+._-]+", "_", s).strip("_") or "master"


def target_name(s) -> str:
    from collections import Counter

    heads = [(rec.get("header") or {}) for rec in s.m["subs"].values()]
    objects = Counter(h.get("object_name") for h in heads if h.get("object_name"))
    solved = (s.m.get("solve") or {}).get("object")
    return solved or (objects.most_common(1)[0][0] if objects else s.m["name"])


def _product_dir(s, item: str) -> Path:
    kind, _, rest = item.partition("-")
    if kind == "auto":
        return s.root / "outputs" / "auto"
    return s.root / "outputs" / kind / rest


def _product_label(s, item: str) -> str:
    kind, _, rest = item.partition("-")
    if kind == "blend":
        return (s.m.get("blends") or {}).get(rest, {}).get("name", rest).replace(">", "-to-").replace("+", "_")
    if kind == "combine":
        return "Color+RGB" if rest == "color" else "RGB"
    if kind == "palette":
        return rest
    return (s.m.get("auto") or {}).get("recipe", "Auto")


_MEMBER = re.compile(r"^member-([A-Za-z0-9_-]{1,40})-([A-Za-z0-9]{1,12})$")


def night_date(s) -> str:
    dates = sorted(str((r.get("header") or {}).get("date_obs") or "")[:10] for r in s.m["subs"].values()
                   if (r.get("header") or {}).get("date_obs"))
    return dates[0] if dates else str(s.m.get("created_at") or "")[:10] or "undated"


def member_items(s) -> list[dict]:
    """SPEC 3.4 / CDS Q6: one own master per member per filter (from SessionStack.member_masters)."""
    out = []
    for mid, chans in (s.m.get("member_masters") or {}).items():
        mem = s.m["members"].get(mid) or {}
        cal = (s.m["calibration"].get(mid) or {})
        flats = any(v.get("flat") for v in cal.values())
        for ch, info in sorted(chans.items()):
            have = master_npy_readable(s._member_dir(mid, ch) / "master_linear.npy")
            out.append({"id": f"member-{mid}-{ch}", "label": f"{mem.get('name') or mid} {LABELS.get(ch, ch)}",
                        "kind": "member", "member": mid, "member_name": mem.get("name"), "channel": ch,
                        "available": have, "linear": True, "subs": info.get("subs", 0), "calibrated": flats,
                        "excluded": mid in (s.m.get("exclude_members") or []),
                        "bytes": (s._member_dir(mid, ch) / "master_linear.npy").stat().st_size if have else None,
                        "reason": None if have else "Not built yet"})
    return out


def items(s) -> list[dict]:
    """What can be downloaded, in tab order; unavailable composites say why (the UI greys them out)."""
    out = []
    have = {c for c in CHANNELS if s._has_master(c)}
    rows = {r["channel"]: r for r in s.masters()}
    for ch in CHANNELS:
        r = rows.get(ch) or {}
        out.append({"id": ch, "label": LABELS[ch], "kind": "master", "available": ch in have, "linear": True,
                    "subs": r.get("subs", 0), "exposure_s": r.get("exposure_s", 0.0),
                    "reason": None if ch in have else f"No {LABELS[ch]} subs yet"})
    for name, parts in COMPOSITES.items():
        missing = [p for p in parts if p not in have]
        out.append({"id": name, "label": f"{name} composite", "kind": "composite", "available": not missing,
                    "linear": True, "parts": list(parts),
                    "reason": f"Needs {', '.join(missing)} master{'s' if len(missing) > 1 else ''}" if missing else None})
    prods = []
    for key in sorted((s.m.get("blends") or {})):
        prods.append(f"blend-{key}")
    prods += [f"combine-{w}" for w in ("color", "rgb")]
    prods += [f"palette-{n}" for n in ("HOO", "Foraxx", "SHO")]
    prods.append("auto")
    for item in prods:
        if (_product_dir(s, item) / "master.fits").exists():
            out.append({"id": item, "label": _product_label(s, item), "kind": "product", "available": True,
                        "linear": item.startswith(("blend", "combine")), "reason": None})
    return out


def _payload(s, item: str) -> Payload:
    mm = _MEMBER.match(item)
    if mm:
        mid, ch = mm.groups()
        p = s._member_dir(mid, ch) / "master_linear.npy"
        arr = load_master_npy(p, mmap_mode=None)
        if arr is None:
            raise DownloadError("That member has no master for this filter yet", 404)
        meta = dict(s._meta(ch))
        acc = [i for i in s.accepted_ids(ch, include_excluded=True) if s.m["subs"][i]["member"] == mid]
        meta["ncombine"] = len(acc)
        meta["exptime"] = float(sum((s.m["subs"][i]["header"] or {}).get("exptime", 0) for i in acc))
        meta["contributors"] = [c for c in meta.get("contributors") or [] if c.get("member") == mid]
        cal = s.m["calibration"].get(mid) or {}
        kinds = sorted({k for v in cal.values() for k in ("flat", "dark", "bias", "darkflat") if v.get(k)})
        meta["extra"] = {"SP_MEMBR": (s.m["members"].get(mid) or {}).get("name") or mid,
                         "SP_CALIB": ",".join(kinds) or "none"}
        name = (s.m["members"].get(mid) or {}).get("name") or mid
        return Payload(arr, meta, None, True, f"{name} {ch}")
    if item in CHANNELS:
        if not s._has_master(item):
            raise DownloadError(f"No {LABELS[item]} master yet: no subs with that filter", 404)
        return Payload(s.channel_master(item), s._meta(item), None, True, "Color" if item == COLOR else item)
    if item in COMPOSITES:
        parts = COMPOSITES[item]
        missing = [p for p in parts if not s._has_master(p)]
        if missing:
            raise DownloadError(f"{item} composite needs {', '.join(missing)} master{'s' if len(missing) > 1 else ''}; "
                                f"no subs with {' / '.join(missing)} yet", 409)
        data = combine_rgb(*(s.channel_master(p) for p in parts))
        metas = [s._meta(p) for p in parts]
        meta = dict(metas[0])
        meta["filter"] = item
        meta["ncombine"] = sum(m["ncombine"] for m in metas)
        meta["exptime"] = float(sum(m["exptime"] for m in metas))
        meta["contributors"] = []
        planes = ", ".join(f"{'RGB'[i]}={p}" for i, p in enumerate(parts))
        meta["history"] = meta["history"][:-1] + [f"{item} composite: {planes}; backgrounds to 0, scales matched.",
                                                  "Linear data. No stretch applied."]
        return Payload(data, meta, None, True, item)
    if _PRODUCT.match(item):
        path = _product_dir(s, item) / "master.fits"
        if not path.exists():
            raise DownloadError("Not saved yet: make it on the Blend / RGB / Auto tab first", 404)
        with fits.open(path) as hdul:
            data = np.asarray(hdul[0].data, np.float32)
            header = hdul[0].header.copy()
        if data.ndim == 3:
            data = np.moveaxis(data, 0, -1)
        linear = not any("Display-stretched" in str(h) for h in header.get("HISTORY", []))
        return Payload(data, None, header, linear, _product_label(s, item))
    raise DownloadError(f"Unknown master {item!r}", 404)


def _stretch(s, data: np.ndarray, linear: bool) -> np.ndarray:
    if not linear:
        return np.clip(np.nan_to_num(data), 0, 1)
    display, _ = apply_stretch(np.nan_to_num(data), StretchParams.from_dict(s.m["stretch"]))
    return display


def filename(s, label: str, fmt: str) -> str:
    return f"{_safe(target_name(s))}_{_safe(label)}_master.{FORMATS[fmt][0]}"


def render(s, item: str, fmt: str = "fits", party: str | None = None) -> tuple[bytes, str, str]:
    """(bytes, file name, media type) of one download."""
    if fmt not in FORMATS:
        raise DownloadError(f"format must be one of {', '.join(FORMATS)}", 400)
    p = _payload(s, item)
    target = target_name(s)
    party = party or (f"Star Party {s.m['party_id']}" if s.m.get("party_id") is not None else s.m["name"])
    buf = io.BytesIO()
    if fmt == "fits":
        if p.header is not None:
            hdr = p.header
            payload = np.moveaxis(p.data, -1, 0) if p.data.ndim == 3 else p.data
        else:
            tmp = io.BytesIO()
            write_master_fits(tmp, p.data, meta=p.meta, wcs_header=s._mosaic_header())
            tmp.seek(0)
            with fits.open(tmp) as hdul:
                hdr, payload = hdul[0].header.copy(), np.asarray(hdul[0].data, np.float32)
        hdr["TARGET"] = (target.encode("ascii", "ignore").decode()[:68], "target of the party stack")
        hdr["PARTY"] = (party.encode("ascii", "ignore").decode()[:68], "Star Party")
        if s.m.get("party_id") is not None:
            hdr["PARTYID"] = int(s.m["party_id"])
        hdr["LINEAR"] = (bool(p.linear), "True: unstretched linear data")
        fits.PrimaryHDU(np.asarray(payload, np.float32), hdr).writeto(buf)
    elif fmt == "tiff":
        data = np.nan_to_num(np.asarray(p.data, np.float64))
        if p.linear:
            data = np.maximum(data, 0)
            scale = float(data.max()) or 1.0  # one factor, so linear stays linear and nothing clips
            arr = to_uint16(data / scale)
        else:
            scale = 1.0
            arr = to_uint16(data)
        desc = json.dumps({"target": target, "party": party, "label": p.label, "linear": p.linear, "scale": scale,
                           "filter": (p.meta or {}).get("filter") or (p.header or {}).get("FILTER"),
                           "exptime": (p.meta or {}).get("exptime") or (p.header or {}).get("EXPTIME"),
                           "ncombine": (p.meta or {}).get("ncombine") or (p.header or {}).get("NCOMBINE")})
        tifffile.imwrite(buf, arr, photometric="rgb" if arr.ndim == 3 else "minisblack", compression="zlib",
                         description=desc)
    else:
        img = Image.fromarray(to_uint8(_stretch(s, p.data, p.linear)))
        if fmt == "png":
            img.save(buf, "PNG", optimize=True)
        else:
            img.save(buf, "JPEG", quality=92)
    return buf.getvalue(), filename(s, p.label, fmt), FORMATS[fmt][1]


def q6_name(s, it: dict, fmt: str) -> str:
    """CDS Q6: <target>_<date>_group_<filter>.fits and <target>_<date>_<member>_<filter>.fits."""
    base = f"{_safe(target_name(s))}_{night_date(s)}"
    if it["kind"] == "member":
        return f"{base}_{_safe(it['member_name'] or it['member'])}_{_safe(it['channel'])}.{FORMATS[fmt][0]}"
    return f"{base}_group_{_safe(it['id'])}.{FORMATS[fmt][0]}"


def zip_all(s, fmt: str = "fits", party: str | None = None, include: set | None = None,
            members: set | None = None) -> tuple[bytes, str]:
    """Every available master, composite and saved product in one zip, plus a README of what is missing.
    With ``include`` (SPEC 3.4 Download all): "group" = the group channel masters, "members" = each member's own
    master per filter (``members`` narrows to some), named per CDS Q6."""
    if fmt not in FORMATS:
        raise DownloadError(f"format must be one of {', '.join(FORMATS)}", 400)
    if include is not None:
        return _zip_selected(s, fmt, party, include, members)
    buf = io.BytesIO()
    lines = [f"Star Party masters: {s.m['name']} (target {target_name(s)})",
             f"Downloaded {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} as {fmt.upper()}.", ""]
    n = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for it in items(s):
            if not it["available"]:
                lines.append(f"- {it['label']}: not included ({it['reason']})")
                continue
            data, name, _ = render(s, it["id"], fmt, party)
            z.writestr(name, data)
            lines.append(f"+ {name}")
            n += 1
        z.writestr("README.txt", "\n".join(lines) + "\n")
    if n == 0:
        raise DownloadError("No masters yet: nothing to download", 404)
    return buf.getvalue(), f"{_safe(target_name(s))}_masters_{fmt}.zip"


def _zip_selected(s, fmt, party, include, members):
    chosen = []
    if "group" in include:
        chosen += [it for it in items(s) if it["kind"] == "master"]
    if "members" in include:
        chosen += [it for it in member_items(s) if members is None or it["member"] in members]
    buf = io.BytesIO()
    lines = [f"Star Party masters: {s.m['name']} (target {target_name(s)}, {night_date(s)})", ""]
    n = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for it in chosen:
            if not it["available"]:
                continue
            data, _name, _ = render(s, it["id"], fmt, party)
            name = q6_name(s, it, fmt)
            z.writestr(name, data)
            note = "" if it["kind"] != "member" or it.get("calibrated") else " (no flats)"
            lines.append(f"+ {name}{note}")
            n += 1
        z.writestr("README.txt", "\n".join(lines) + "\n")
    if n == 0:
        raise DownloadError("No masters yet: nothing to download", 404)
    return buf.getvalue(), f"{_safe(target_name(s))}_{night_date(s)}_masters_{fmt}.zip"
