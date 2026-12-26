"""Party-wide calibration: every member's uploaded flats, dark flats, darks and bias, and whether that is enough.

Frames are grouped by camera, gain, offset, exposure and temperature when the headers actually contain them.
Nothing else from the header is kept: no coordinates, no filenames, no LAN addresses.

Sufficiency is per camera that is actually in the party (a member's rig, or a camera named on a frame they uploaded):

* ZWO ASI294MC Pro and ASI294MM Pro need darks. Those sensors have amp glow; a shared master built without
  matching darks leaves that glow in everyone's stack.
* ZWO ASI2600MC Pro does not need darks. Flats plus dark flats, or flats plus bias, are enough.
* Any other camera is treated conservatively: darks are recommended, and a short set is insufficient.

Matching darks are that member's own darks (another member's sensor will not do) with the same camera, gain
and offset, exposure within 0.5 % (or 0.01 s), and sensor temperature within 2 C when the headers give them.
A set under 15 frames is not enough. When the member has lights, the darks have to match those lights.
One member missing them is enough to mark the party insufficient: their frames still go into the shared master.
"""
from __future__ import annotations

from .engine.atomic_io import read_json_retry

import json
import re
from pathlib import Path

MIN_DARKS = 15
TEMP_TOL_C = 2.0
EXPTIME_TOL = 0.005
EXPTIME_FLOOR_S = 0.01
RUIN = "Missing darks from one member can ruin the shared master calibration for everyone."

KINDS = ("flat", "darkflat", "dark", "bias")
KIND_LABEL = {"flat": "Flats", "darkflat": "Dark flats", "dark": "Darks", "bias": "Bias"}
_KIND_ALIASES = {
    "flat": "flat", "flats": "flat",
    "dark": "dark", "darks": "dark",
    "bias": "bias", "biases": "bias",
    "darkflat": "darkflat", "darkflats": "darkflat", "flatdark": "darkflat", "flatdarks": "darkflat",
}
# Canonical names for the cameras whose rule is fixed. Other models keep the text the rig or header used.
_PRETTY = {
    "ASI294MC": "ZWO ASI294MC Pro",
    "ASI294MM": "ZWO ASI294MM Pro",
    "ASI2600MC": "ZWO ASI2600MC Pro",
    "SEESTARS50": "Seestar S50",
    "SEESTARS30": "Seestar S30",
}
_BAD = re.compile(
    r"(?i)(/users/|/home/|[a-z]:\\|\\\\|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|"
    r"172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|latitude|longitude)"
)

_header_cache: dict[tuple, dict] = {}
_party_cache: dict[int, tuple[str, dict]] = {}


def camera_key(model: str | None) -> str:
    """Fold 'ZWO ASI294MC Pro' and 'ASI294MC' onto one key. Empty when the name is blank."""
    if not model:
        return ""
    text = re.sub(r"[^A-Z0-9]", "", str(model).upper())
    if text.startswith("ZWO"):
        text = text[3:]
    if text.endswith("PRO"):
        text = text[:-3]
    return text


def camera_policy(model: str | None) -> dict:
    """Which calibration a camera needs. Unknown models recommend darks (the conservative side)."""
    key = camera_key(model)
    if key in ("ASI294MC", "ASI294MM"):
        return {"needs_darks": True, "level": "required", "reason": "Amp glow: darks are required."}
    if key == "ASI2600MC":
        return {"needs_darks": False, "level": "not_required",
                "reason": "Flats plus dark flats or bias are enough; darks are not required."}
    if key in ("SEESTARS50", "SEESTARS30"):
        return {"needs_darks": True, "level": "recommended",
                "reason": "Seestar lights benefit from matching darks at the same exposure, gain, and temperature."}
    if not key:
        return {"needs_darks": False, "level": "not_required", "reason": ""}
    return {"needs_darks": True, "level": "recommended", "reason": "Unknown camera: darks are recommended."}


def requester_darks_warning(camera: str | None, calibration: dict | None) -> str | None:
    """One line under a join request when that person's camera needs darks and they have uploaded none."""
    policy = camera_policy(camera)
    if not camera or not policy["needs_darks"]:
        return None
    if calibration and calibration.get("darks"):
        return None
    if policy["level"] == "required":
        lead = "Needs darks (amp glow) and has none."
    else:
        lead = "Darks recommended for this camera, and has none."
    return f"{lead} {RUIN}"


def public_text(value, limit: int = 80) -> str | None:
    """A label safe to put in the party payload. Paths, LAN addresses and coordinates are dropped."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or _BAD.search(text):
        return None
    return text[:limit]


def public_name(value) -> str:
    return public_text(value) or "A member"


def _num(value):
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return number


def _json_num(value):
    number = _num(value)
    if number is None:
        return None
    if abs(number - round(number)) < 1e-6:
        return int(round(number))
    return round(number, 4)


def _fmt(value) -> str:
    number = _json_num(value)
    return "" if number is None else str(number)


def settings_match(a: dict, b: dict) -> bool:
    """Same camera, gain and offset; exposure and temperature within tolerance when the headers give them.

    A value missing on both sides matches (the header did not carry it). A value present on only one side
    does not, except offset: some capture apps omit OFFSET, and a missing offset does not reject a match.
    """
    if camera_key(a.get("camera")) != camera_key(b.get("camera")):
        return False
    if not _both_or_neither(a.get("gain"), b.get("gain"), abs_tol=1e-6):
        return False
    if not _offset_match(a.get("offset"), b.get("offset")):
        return False
    if not _exposure_match(a.get("exposure_s"), b.get("exposure_s")):
        return False
    if not _temp_match(a.get("temperature_c"), b.get("temperature_c")):
        return False
    return True


def _both_or_neither(a, b, abs_tol: float) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(float(a) - float(b)) <= abs_tol


def _offset_match(a, b) -> bool:
    if a is None or b is None:
        return True
    return abs(float(a) - float(b)) <= 1e-6


def _exposure_match(a, b) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    left, right = float(a), float(b)
    return abs(left - right) <= max(EXPTIME_FLOOR_S, EXPTIME_TOL * max(abs(left), abs(right)))


def _temp_match(a, b) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(float(a) - float(b)) <= TEMP_TOL_C


def _cluster(rows: list[dict]) -> list[list[dict]]:
    groups: list[list[dict]] = []
    for row in rows:
        for group in groups:
            if settings_match(row, group[0]):
                group.append(row)
                break
        else:
            groups.append([row])
    return groups


def _display_camera(names: list[str]) -> str:
    key = camera_key(names[0]) if names else ""
    if key in _PRETTY:
        return _PRETTY[key]
    cleaned = [public_text(name) for name in names]
    cleaned = [name for name in cleaned if name]
    if not cleaned:
        return "Unknown camera"
    cleaned.sort(key=lambda name: (-len(name), name))
    return cleaned[0]


def _who(member: dict, camera: str) -> str:
    rig = public_text(member.get("rig"))
    name = public_name(member.get("display_name"))
    whose = f"{name}'s {rig}" if rig else f"{name}'s rig"
    return f"{whose} ({camera})"


def _gap(member: dict, camera: str, have: int, rep: dict) -> dict:
    bits = []
    if rep.get("gain") is not None:
        bits.append(f"gain {_fmt(rep['gain'])}")
    if rep.get("offset") is not None:
        bits.append(f"offset {_fmt(rep['offset'])}")
    if rep.get("exposure_s") is not None:
        bits.append(f"{_fmt(rep['exposure_s'])} s")
    if rep.get("temperature_c") is not None:
        bits.append(f"{_fmt(rep['temperature_c'])} °C")
    where = f" at {', '.join(bits)}" if bits else ""
    detail = f"{_who(member, camera)} has {have} matching darks (need {MIN_DARKS}){where}."
    return {
        "member_id": member["id"],
        "display_name": public_name(member.get("display_name")),
        "rig": public_text(member.get("rig")),
        "camera": camera,
        "have": have,
        "need": MIN_DARKS,
        "gain": _json_num(rep.get("gain")),
        "offset": _json_num(rep.get("offset")),
        "exposure_s": _json_num(rep.get("exposure_s")),
        "temperature_c": _json_num(rep.get("temperature_c")),
        "detail": detail,
    }


def _member_gaps(member: dict, camera: str, darks: list[dict], lights: list[dict]) -> list[dict]:
    key = camera_key(camera)
    mine = [row for row in darks if row.get("member_id") == member["id"] and camera_key(row.get("camera")) == key]
    mine_lights = [row for row in lights
                   if row.get("member_id") == member["id"] and camera_key(row.get("camera") or camera) == key]
    if mine_lights:
        gaps = []
        for group in _cluster(mine_lights):
            rep = group[0]
            have = sum(1 for row in mine if settings_match(row, rep))
            if have < MIN_DARKS:
                gaps.append(_gap(member, camera, have, rep))
        return gaps
    if not mine:
        return [_gap(member, camera, 0, {"camera": camera})]
    best = max(_cluster(mine), key=len)
    if len(best) >= MIN_DARKS:
        return []
    return [_gap(member, camera, len(best), best[0])]


def _kind_rows(frames: list[dict], key: str) -> dict[str, list[dict]]:
    out = {kind: [] for kind in KINDS}
    for row in frames:
        if camera_key(row.get("camera")) != key:
            continue
        kind = row.get("kind")
        if kind in out:
            out[kind].append(row)
    return out


def _groups(kind: str, rows: list[dict], names: dict[int, str]) -> list[dict]:
    grouped = []
    for cluster in _cluster(rows):
        rep = cluster[0]
        counts: dict[int, int] = {}
        for row in cluster:
            counts[row["member_id"]] = counts.get(row["member_id"], 0) + 1
        members = [{"id": mid, "display_name": names.get(mid) or "A member", "count": count}
                   for mid, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]
        grouped.append({
            "kind": kind,
            "camera": _display_camera([rep.get("camera") or ""]),
            "gain": _json_num(rep.get("gain")),
            "offset": _json_num(rep.get("offset")),
            "exposure_s": _json_num(rep.get("exposure_s")),
            "temperature_c": _json_num(rep.get("temperature_c")),
            "count": len(cluster),
            "members": members,
        })
    grouped.sort(key=lambda item: (-item["count"], KINDS.index(item["kind"])))
    return grouped


def _marks(counts: dict[str, int], needs_darks: bool, darks_ok: bool) -> list[dict]:
    """Check or cross per kind. A camera that does not need darks still needs flats, and either dark flats or bias."""
    has = {kind: counts.get(kind, 0) > 0 for kind in KINDS}
    spec = (
        ("flat", has["flat"], True),
        ("darkflat", has["darkflat"], (not needs_darks) and not has["bias"]),
        ("dark", darks_ok if needs_darks else has["dark"], needs_darks),
        ("bias", has["bias"], (not needs_darks) and not has["darkflat"]),
    )
    return [{"kind": kind, "label": KIND_LABEL[kind], "mark": "check" if ok else "cross",
             "count": counts.get(kind, 0), "required": required}
            for kind, ok, required in spec]


def assess(members: list[dict], frames: list[dict], lights: list[dict] | None = None) -> dict:
    """The party calibration payload. ``members`` carry id, display_name, camera, rig. Frames and lights
    carry member_id, camera, and (when known) gain, offset, exposure_s, temperature_c. Frames also carry kind."""
    lights = lights or []
    names = {int(member["id"]): public_name(member.get("display_name")) for member in members}
    by_key: dict[str, dict] = {}

    def bucket(model: str | None) -> dict | None:
        key = camera_key(model)
        if not key:
            return None
        found = by_key.get(key)
        if found is None:
            found = by_key[key] = {"key": key, "names": [], "members": []}
        if model:
            found["names"].append(str(model))
        return found

    for member in members:
        found = bucket(member.get("camera"))
        if found is not None and member not in found["members"]:
            found["members"].append(member)
    for row in frames:
        bucket(row.get("camera"))
    for row in lights:
        bucket(row.get("camera"))

    cameras = []
    for found in by_key.values():
        camera = _display_camera(found["names"])
        policy = camera_policy(camera)
        present = list(found["members"])
        # A frame can name a camera the rig list does not (the rig was never saved). The member who uploaded
        # it still has to be checked, under that camera.
        seen = {member["id"] for member in present}
        for row in list(frames) + list(lights):
            if camera_key(row.get("camera")) != found["key"] or row.get("member_id") in seen:
                continue
            owner = next((member for member in members if member["id"] == row.get("member_id")), None)
            if owner is None:
                continue
            present.append({**owner, "camera": camera})
            seen.add(owner["id"])
        rows = _kind_rows(frames, found["key"])
        counts = {kind: len(rows[kind]) for kind in KINDS}
        gaps: list[dict] = []
        if policy["needs_darks"]:
            for member in present:
                gaps.extend(_member_gaps({**member, "camera": camera}, camera, rows["dark"], lights))
        darks_ok = not gaps
        groups = []
        for kind in KINDS:
            groups.extend(_groups(kind, rows[kind], names))
        cameras.append({
            "camera": camera,
            "needs_darks": policy["needs_darks"],
            "darks": policy["level"],
            "reason": policy["reason"],
            "status": "insufficient" if gaps else "sufficient",
            "kinds": _marks(counts, policy["needs_darks"], darks_ok),
            "groups": groups,
            "gaps": gaps,
        })
    cameras.sort(key=lambda item: item["camera"])
    details = [gap["detail"] for camera in cameras for gap in camera["gaps"]]
    insufficient = any(camera["status"] == "insufficient" for camera in cameras)
    warning = (" ".join(details) + " " + RUIN) if details else None
    return {
        "insufficient": insufficient,
        "minimum_darks": MIN_DARKS,
        "temperature_tolerance_c": TEMP_TOL_C,
        "exposure_tolerance": EXPTIME_TOL,
        "warning": warning,
        "cameras": cameras,
    }


def _header_meta(path: Path) -> dict:
    """Gain, offset, exposure, temperature and camera from one FITS header. Coordinates are not read."""
    try:
        stat = path.stat()
    except OSError:
        return {}
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    cached = _header_cache.get(key)
    if cached is not None:
        return cached
    meta: dict = {}
    try:
        from astropy.io import fits

        header = fits.getheader(path, 0, memmap=False)
    except Exception:
        header = None
    if header is not None:
        meta = {
            "camera": public_text(_seestar_or_camera(header)),
            "gain": _num(_card(header, "GAIN")),
            "offset": _num(_card(header, "OFFSET", "BLKLEVEL")),
            "exposure_s": _num(_card(header, "EXPTIME", "EXPOSURE")),
            "temperature_c": _num(_card(header, "CCD-TEMP", "CCD_TEMP")),
        }
        if meta["temperature_c"] is None:
            meta["temperature_c"] = _num(_card(header, "SET-TEMP", "SET_TEMP"))
    if len(_header_cache) > 4000:
        _header_cache.clear()
    _header_cache[key] = meta
    return meta


def _seestar_or_camera(header):
    named = _card(header, "INSTRUME", "CAMERA")
    if named:
        return named
    from .engine.seestar import model_from_text

    for key in ("TELESCOP", "CREATOR"):
        model = model_from_text(_card(header, key))
        if model and model != "Seestar":
            return model
    return None


def _card(header, *keys):
    for key in keys:
        if key in header and header[key] not in (None, ""):
            return header[key]
    return None


def _safe_frame(raw: Path, rel) -> Path | None:
    if not isinstance(rel, str) or not rel or rel.startswith(("/", "\\")) or ".." in Path(rel).parts:
        return None
    try:
        path = (raw / rel).resolve()
        root = raw.resolve()
    except OSError:
        return None
    if path != root and root not in path.parents:
        return None
    return path


def _fingerprint(party_id: int, members: list[dict]) -> str:
    bits = [f"{member['id']}:{camera_key(member.get('camera'))}:{member.get('rig') or ''}" for member in members]
    try:
        from .engine_routes import _ID, stacks_root

        root = stacks_root()
        if root.exists():
            for stack in sorted(root.iterdir()):
                manifest = stack / "manifest.json"
                if not _ID.match(stack.name) or not manifest.is_file():
                    continue
                try:
                    party = read_json_retry(manifest).get("party_id")
                except (OSError, ValueError):
                    continue
                try:
                    if int(party) != int(party_id):
                        continue
                except (TypeError, ValueError):
                    continue
                bits.append(f"{stack.name}:{manifest.stat().st_mtime_ns}")
                for index in sorted((stack / "calib").glob("*/*/raw/frames.json")) if (stack / "calib").is_dir() else []:
                    bits.append(f"{index}:{index.stat().st_mtime_ns}")
    except Exception:
        bits.append("unreadable")
    return "|".join(bits)


def read_party_frames(party_id: int, members: list[dict]) -> tuple[list[dict], list[dict]]:
    """Calibration frames and lights for this party. The dicts have no paths, filenames or coordinates."""
    by_id = {int(member["id"]): member for member in members}
    frames: list[dict] = []
    lights: list[dict] = []
    try:
        from .engine_routes import _ID, stacks_root

        root = stacks_root()
    except Exception:
        return frames, lights
    if not root.exists():
        return frames, lights
    for stack in root.iterdir():
        manifest_path = stack / "manifest.json"
        if not stack.is_dir() or not _ID.match(stack.name) or not manifest_path.is_file():
            continue
        try:
            manifest = read_json_retry(manifest_path)
        except (OSError, ValueError):
            continue
        try:
            if int(manifest.get("party_id")) != int(party_id):
                continue
        except (TypeError, ValueError):
            continue
        for index in stack.glob("calib/*/*/raw/frames.json"):
            try:
                mid = int(index.parent.parent.parent.name)
            except ValueError:
                continue
            if mid not in by_id:
                continue
            try:
                entries = json.loads(index.read_text())
            except (OSError, ValueError):
                continue
            raw = index.parent
            fallback = by_id[mid].get("camera")
            for entry in entries if isinstance(entries, list) else []:
                if not isinstance(entry, dict):
                    continue
                kind = _KIND_ALIASES.get(str(entry.get("kind") or "").strip().lower())
                if not kind:
                    continue
                meta = {}
                path = _safe_frame(raw, entry.get("file"))
                if path is None or not path.is_file():
                    continue  # quarantined / removed frame: never resurrect it as an "Unknown camera" tile
                meta = _header_meta(path)
                frames.append({
                    "member_id": mid,
                    "kind": kind,
                    "camera": meta.get("camera") or fallback or "Unknown camera",
                    "gain": meta.get("gain"),
                    "offset": meta.get("offset"),
                    "exposure_s": meta.get("exposure_s"),
                    "temperature_c": meta.get("temperature_c"),
                })
        for sub in (manifest.get("subs") or {}).values():
            if not isinstance(sub, dict) or sub.get("status") in ("withdrawn", "failed", "rejected"):
                continue
            try:
                mid = int(sub.get("member"))
            except (TypeError, ValueError):
                continue
            if mid not in by_id:
                continue
            header = sub.get("header") if isinstance(sub.get("header"), dict) else {}
            camera = public_text(header.get("instrument")) or by_id[mid].get("camera")
            if not camera and header.get("gain") is None and header.get("exptime") is None:
                continue
            temp = header.get("ccd_temp")
            if temp is None:
                temp = header.get("set_temp")
            lights.append({
                "member_id": mid,
                "camera": camera or "Unknown camera",
                "gain": _num(header.get("gain")),
                "offset": _num(header.get("offset")),
                "exposure_s": _num(header.get("exptime")),
                "temperature_c": _num(temp),
            })
    return frames, lights


def _load_members(db, party) -> list[dict]:
    from sqlalchemy import select

    from .models import PartyMember, User
    from .party_access import active_filter
    from .rigs_routes import active_rigs

    rows = db.execute(
        select(PartyMember, User)
        .join(User, User.id == PartyMember.user_id)
        .where(PartyMember.party_id == party.id, PartyMember.left_at.is_(None), active_filter())
    ).all()
    ids = [user.id for _member, user in rows]
    if party.host_user_id not in ids:
        host = db.get(User, party.host_user_id)
        if host is not None:
            ids.append(host.id)
            rows = list(rows) + [(None, host)]
    rigs = active_rigs(db, ids)
    members = []
    seen: set[int] = set()
    for _membership, user in rows:
        if user.id in seen:
            continue
        seen.add(user.id)
        camera, rig = _rig_labels(rigs.get(user.id))
        members.append({"id": user.id, "display_name": user.display_name, "camera": camera, "rig": rig})
    return members


def _rig_labels(rig) -> tuple[str | None, str | None]:
    if rig is None:
        return None, None
    try:
        spec = json.loads(rig.spec)
    except (TypeError, ValueError):
        return None, None
    camera = public_text((spec.get("camera") or {}).get("model"))
    name = public_text(spec.get("name"))
    return camera, name


def _stack_calibration_errors(party_id: int) -> list[dict]:
    """Recorded master-build failures for this party's stacks (member, rig, message). No paths."""
    out: list[dict] = []
    try:
        from .engine_routes import _ID, stacks_root

        root = stacks_root()
    except Exception:
        return out
    if not root.exists():
        return out
    for stack in root.iterdir():
        manifest_path = stack / "manifest.json"
        if not stack.is_dir() or not _ID.match(stack.name) or not manifest_path.is_file():
            continue
        try:
            manifest = read_json_retry(manifest_path)
            if int(manifest.get("party_id")) != int(party_id):
                continue
        except (OSError, ValueError, TypeError):
            continue
        for member, rigs in (manifest.get("calibration_errors") or {}).items():
            for rig, info in (rigs or {}).items():
                out.append({"member": str(member), "rig": str(rig),
                            "message": public_text((info or {}).get("message"), 300) or "Calibration failed"})
        for sid, sub in (manifest.get("subs") or {}).items():
            if isinstance(sub, dict) and sub.get("recalibrate_error") and sub.get("status") == "accepted":
                out.append({"member": str(sub.get("member")), "rig": str(sub.get("rig") or "default"), "sub": str(sid),
                            "message": public_text(f"Recalibration failed: {sub['recalibrate_error']}", 300)
                            or "Recalibration failed"})
    return out


def apply_build_errors(summary: dict, errors: list[dict], members: list[dict] | None = None) -> dict:
    """A failed master build must not leave green check marks, but only on the failing member's camera."""
    if not errors:
        return {**summary, "build_failed": False, "build_errors": []}
    member_camera: dict[str, str] = {}
    for member in members or []:
        member_camera[str(member.get("id"))] = camera_key(member.get("camera"))
    failed_keys: set[str] = set()
    unscoped = False
    for err in errors:
        key = member_camera.get(str(err.get("member")), "")
        if key:
            failed_keys.add(key)
        else:
            unscoped = True
    cameras = []
    hit_any = False
    for camera in summary.get("cameras") or []:
        key = camera_key(camera.get("camera"))
        failed = key in failed_keys or (unscoped and not failed_keys and len(summary.get("cameras") or []) == 1)
        if not failed:
            cameras.append(camera)
            continue
        hit_any = True
        kinds = [{**kind, "mark": "cross"} if kind.get("mark") == "check" else dict(kind)
                 for kind in camera.get("kinds") or []]
        cameras.append({**camera, "kinds": kinds, "status": "insufficient"})
    note = "Calibration master build failed, so these frames are not applied yet: " + "; ".join(
        sorted({str(e.get("message") or "Calibration failed") for e in errors}))
    if not note.rstrip().endswith((".", "!", "?")):
        note = note.rstrip() + "."
    warning = note + (" " + summary["warning"] if summary.get("warning") else "")
    insufficient = bool(summary.get("insufficient")) or any(c.get("status") == "insufficient" for c in cameras)
    return {**summary, "cameras": cameras, "insufficient": insufficient, "warning": warning if hit_any or unscoped else summary.get("warning"),
            "build_failed": True, "build_errors": errors}


def party_calibration(db, party) -> dict:
    """Summary for the party payload. Cached until the member rigs or the uploaded frames change."""
    members = _load_members(db, party)
    token = _fingerprint(party.id, members)
    cached = _party_cache.get(party.id)
    if cached and cached[0] == token:
        return cached[1]
    frames, lights = read_party_frames(party.id, members)
    summary = apply_build_errors(assess(members, frames, lights), _stack_calibration_errors(party.id), members)
    if len(_party_cache) > 200:
        _party_cache.clear()
    _party_cache[party.id] = (token, summary)
    return summary
