"""Live-session numbers for the host dashboard, read from a stack the engine already wrote.

Sources, and nothing else:
- each sub's accept result (``status``, filled in from the quality assessment and alignment)
- the frame header the engine stored (``EXPTIME``, ``FILTER``, ``OBJECT``)
- upload records still in flight (``incoming/*.json`` sidecars)

Hours are exposure seconds / 3600, rounded to 6 decimals. Accept rate is
accepted / received, rounded to 4 decimals. A rig's status comes from how old
its newest frame or in-flight upload is.
"""

from __future__ import annotations

from .engine.atomic_io import read_json_retry

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from app.reject_reasons import rejection_record

# A short exposure still counts as imaging for two minutes. A long sub stays
# imaging for two exposures plus a little upload slack, so a 300 s frame does
# not flip to "uploading" while the rig is still on cadence. The uploading and
# idle windows keep the same gaps above that limit (8 min, then 20 min).
IMAGING_MAX_AGE_S = 120
UPLOADING_MAX_AGE_S = 10 * 60
IDLE_MAX_AGE_S = 30 * 60
UPLOAD_SLACK_S = 90
# Rolling median HFR uses the newest measured subs for that rig.
HFR_ROLLING_WINDOW = 12
HEALTH_STATES = ("active", "slow", "stale", "idle")

_REJECTED = {"rejected", "failed"}
_QUEUED = {"queued", "pending", "waiting"}
_GB = 1024 ** 3

# Dashboard names. Stacking channels stay in engine.channels; this map is what
# the live array and the filter bars show. Unknown cards land in Other.
_FILTER_KEYS = {
    "l": "L", "lum": "L", "luminance": "L",
    "ha": "Ha", "h alpha": "Ha", "halpha": "Ha",
    "oiii": "OIII", "o3": "OIII", "o iii": "OIII",
    "sii": "SII", "s2": "SII", "s ii": "SII",
    "r": "R", "red": "R",
    "g": "G", "green": "G",
    "b": "B", "blue": "B",
    "uv ir cut": "UV/IR-cut", "uv ir": "UV/IR-cut",
    "l extreme": "L-eXtreme", "lextreme": "L-eXtreme",
    "dual band": "L-eXtreme", "dualband": "L-eXtreme",
    "osc": "OSC",
    "osc / no filter": "OSC / no filter",
    "osc no filter": "OSC / no filter",
}

# A light with a Bayer pattern and no FILTER card. Not the generic "Other" bucket.
OSC_UNTAGGED = "OSC / no filter"
_ROLE_NAMES = {"host", "guest", "member"}


def imaging_limit_s(exposure_s: float | None) -> float:
    """How long after a frame the rig is still imaging. Scales with the exposure."""
    base = float(IMAGING_MAX_AGE_S)
    exposure = _number(exposure_s)
    if exposure is None or exposure <= 0:
        return base
    return max(base, 2.0 * exposure + UPLOAD_SLACK_S)


def health_from_age(age_s: float | None, exposure_s: float | None = None) -> str:
    """Contributor health from how old the last received frame is.

    Active while the rig is still on cadence. Slow after that, until the
    uploading window. Stale until the idle window. Idle when no frame has
    arrived, or the last one is older than the idle window.
    """
    if age_s is None:
        return "idle"
    imaging = imaging_limit_s(exposure_s)
    slow = max(float(UPLOADING_MAX_AGE_S), imaging + (UPLOADING_MAX_AGE_S - IMAGING_MAX_AGE_S))
    idle = max(float(IDLE_MAX_AGE_S), slow + (IDLE_MAX_AGE_S - UPLOADING_MAX_AGE_S))
    if age_s < imaging:
        return "active"
    if age_s < slow:
        return "slow"
    if age_s < idle:
        return "stale"
    return "idle"


def status_from_age(age_s: float | None, exposure_s: float | None = None, *, queue_empty: bool = True) -> str:
    """Imaging while the rig is still on cadence.

    Once the last frame is older than its exposure plus the upload grace, an
    empty queue is idle. Uploading stays only while something is still queued.
    """
    if age_s is None:
        return "offline"
    imaging = imaging_limit_s(exposure_s)
    exposure = _number(exposure_s)
    past_frame = exposure is None or exposure <= 0 or age_s >= exposure + UPLOAD_SLACK_S
    uploading = max(float(UPLOADING_MAX_AGE_S), imaging + (UPLOADING_MAX_AGE_S - IMAGING_MAX_AGE_S))
    idle = max(float(IDLE_MAX_AGE_S), uploading + (IDLE_MAX_AGE_S - UPLOADING_MAX_AGE_S))
    if age_s < imaging:
        return "imaging"
    if age_s >= idle:
        return "offline"
    if queue_empty and past_frame:
        return "idle"
    if age_s < uploading:
        return "uploading"
    return "idle"


def filter_bucket(header: dict | None) -> str:
    """Dashboard name for one frame. Untagged color frames are OSC / no filter."""
    header = header or {}
    raw = _text(header.get("filter_name"))
    if raw:
        return canonical_filter(raw)
    if _text(header.get("bayerpat")):
        return OSC_UNTAGGED
    return "Other"


def canonical_filter(name: str | None) -> str:
    """L/Lum/Luminance, Ha/H-alpha, OIII/O3, SII/S2, R/G/B, UV/IR-cut, L-eXtreme/dual-band."""
    text = _text(name)
    if not text:
        return "Other"
    key = text.lower().replace("_", " ").replace("-", " ").replace("/", " ")
    key = re.sub(r"\s+", " ", key).strip()
    if key in _FILTER_KEYS:
        return _FILTER_KEYS[key]
    compact = key.replace(" ", "")
    if compact in _FILTER_KEYS:
        return _FILTER_KEYS[compact]
    try:
        from app.engine.channels import normalize_filter
        named = normalize_filter(text)
    except Exception:
        named = None
    if named == "color":
        return "OSC"
    if named:
        return named
    return "Other"


def apply_live_flag(payload: dict) -> dict:
    """LIVE is its own field. party.status stays open; the pill is not that string."""
    preview = payload.get("preview") or {}
    totals = payload.get("totals") or {}
    live = bool(preview.get("updated_at")) and int(totals.get("online") or 0) >= 1
    payload["live"] = live
    party = payload.get("party")
    if isinstance(party, dict):
        party["live"] = live
    return payload


def empty_session() -> dict:
    return {
        "preview": {"updated_at": None, "version": 0, "age_s": None, "paused": False},
        "array": [],
        "members": [],
        "rig_health": [],
        "totals": _totals([], []),
        "subs": [],
        "rejections": [],
        "last_rejection": None,
        "latest_accepted": None,
    }


def build_session(manifest: dict, incoming: list[dict], now: datetime, *, target: str | None = None) -> dict:
    """One dashboard payload from a stack manifest and its in-flight upload sidecars."""
    members = manifest.get("members") or {}
    subs = [sub for sub in (manifest.get("subs") or {}).values() if isinstance(sub, dict)]
    uploads = [row for row in incoming if isinstance(row, dict) and _upload_member(row)]
    by_sub: dict[str, list[dict]] = {}
    by_upload: dict[str, list[dict]] = {}
    for sub in subs:
        by_sub.setdefault(str(sub.get("member")), []).append(sub)
    for row in uploads:
        by_upload.setdefault(_upload_member(row), []).append(row)

    ids = set(by_sub) | set(by_upload) | {str(mid) for mid in members}

    sheets = _rig_sheets(list(ids))
    rows = []
    for mid in ids:
        mem = members.get(mid) or {}
        rows.extend(_member_rows(mid, mem, by_sub.get(mid) or [], by_upload.get(mid) or [], now, target, sheets.get(str(mid))))
    rows.sort(key=lambda row: (not row["host"], (row["name"] or "").casefold(), row["member_id"]))
    names = {str(mid): str((members.get(mid) or {}).get("name") or mid) for mid in ids}
    rejections = []
    for sub in sorted(subs, key=lambda row: str(row.get("received_at") or "")):
        record = rejection_record(sub, names.get(str(sub.get("member") or ""), "A member"))
        if record:
            rejections.append(record)
    from .latest_accepted import latest_accepted_from_manifest

    preview = _preview(manifest, now)
    return {
        "preview": preview,
        "array": [_live(row) for row in rows],
        "members": [_stats(row) for row in rows],
        "rig_health": [_health(row) for row in rows],
        "totals": _totals(rows, subs),
        "subs": _stack_weight_subs(subs),
        "rejections": rejections,
        "last_rejection": rejections[-1] if rejections else None,
        "latest_accepted": latest_accepted_from_manifest(manifest, revision=preview.get("version")),
    }


def read_incoming(root: Path) -> list[dict]:
    """Upload sidecars the ingest path writes under ``<stack>/incoming``."""
    folder = root / "incoming"
    if not folder.is_dir():
        return []
    found = []
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            found.append(data)
    return found


def load_party_manifest(party_id: int) -> tuple[Path, dict] | None:
    """The party's engine stack, the same lookup the host uses for an open party."""
    from .engine_routes import stacks_root

    root = stacks_root()
    if not root.is_dir():
        return None
    # Go Live now creates the party's engine stack (#126), so a party can own more than one stack
    # directory (for example an older stack kept beside it). Prefer the one with the most accepted
    # lights, the same choice find_party_stack_id makes, instead of whichever sorts first.
    matches: list[tuple[Path, dict]] = []
    for child in sorted(root.iterdir()):
        manifest_path = child / "manifest.json"
        if not manifest_path.is_file():
            continue
        try:
            data = read_json_retry(manifest_path)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("party_id") == party_id:
            matches.append((child, data))
    if not matches:
        return None
    if len(matches) == 1:
        return matches[0]

    def accepted(data: dict) -> int:
        subs = data.get("subs")
        if not isinstance(subs, dict):
            return 0
        return sum(1 for row in subs.values() if isinstance(row, dict) and row.get("status") == "accepted")

    return max(matches, key=lambda item: accepted(item[1]))


def parse_filter_goals(raw: str | None) -> dict[str, float]:
    """Stored JSON of filter name to planned hours. Empty or junk is no goal."""
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, float] = {}
    for name, hours in data.items():
        try:
            value = float(hours)
        except (TypeError, ValueError):
            continue
        if value > 0:
            out[canonical_filter(str(name))] = value
    return out


def sum_filter_goals(rows: list[dict]) -> dict[str, float]:
    """Party goal per filter: the sum of every rig's goal. Missing goals add nothing."""
    totals: dict[str, float] = {}
    for row in rows:
        for name, hours in (row.get("goals") or {}).items():
            try:
                value = float(hours)
            except (TypeError, ValueError):
                continue
            if value > 0:
                totals[name] = totals.get(name, 0.0) + value
    return totals


def merge_filter_goals(existing: dict[str, float], updates: dict) -> dict[str, float]:
    """Apply one save onto the rig's goals. Absent keys stay. Empty or 0 clears that filter."""
    out = dict(existing)
    for name, hours in updates.items():
        key = canonical_filter(str(name))
        if hours is None or hours == "" or hours == 0:
            out.pop(key, None)
            continue
        try:
            value = float(hours)
        except (TypeError, ValueError):
            raise ValueError("Goal hours must be between 0 and 48.")
        if value < 0 or value > 48:
            raise ValueError("Goal hours must be between 0 and 48.")
        out[key] = round(value, 2)
    return out


def goal_percent(integrated_hours: float, goal_hours: float | None) -> float | None:
    """Integrated hours over the summed goal. None when nobody set a goal."""
    if goal_hours is None or goal_hours <= 0:
        return None
    return float(integrated_hours) / float(goal_hours)


def apply_filter_goals(payload: dict, rows: list[dict]) -> dict:
    """Stamp summed goal hours onto totals.by_filter. Filters with no goal are unchanged."""
    totals = payload.setdefault("totals", {})
    by_filter = totals.setdefault("by_filter", {})
    summed = sum_filter_goals(rows)
    for name, goal in summed.items():
        bucket = by_filter.setdefault(name, {"integration_s": 0.0, "integration_hours": 0.0, "frames_accepted": 0})
        bucket["goal_hours"] = goal
    payload["filter_goals"] = rows
    return payload


def member_payload(party) -> dict:
    """Joiner view: the same session, with a rounded storage line and no byte counts."""
    now = datetime.now(timezone.utc)
    loaded = load_party_manifest(party.id)
    target = getattr(party, "target_label", None)
    root = None
    if loaded is None:
        session = empty_session()
        stack_id = None
        raw_storage = None
    else:
        root, manifest = loaded
        manifest = _refresh_manifest_weights(root, manifest)
        session = build_session(manifest, read_incoming(root), now, target=target)
        stack_id = str(manifest.get("id") or root.name)
        raw_storage = storage_bytes(root)
    session["preview"]["paused"] = _paused(root)
    status = getattr(party, "status", None) or "open"
    if status == "open":
        status = "live"
    return attach_contributor_context(party, apply_live_flag({
        "party": {
            "id": party.id,
            "name": party.name,
            "stack_id": stack_id,
            "target": target,
            "status": status,
            "created_at": _iso_created(getattr(party, "created_at", None)),
        },
        **session,
        "storage": joiner_storage(raw_storage),
    }))


def attach_contributor_context(party, payload: dict) -> dict:
    """Add each contributor's Bortle card and measured sky brightness to the live array."""
    try:
        from .db import session as db_session
        from .party_logic import party_members
        db = db_session()
        try:
            by_id = {str(m["id"]): m for m in party_members(db, party)}
        finally:
            db.close()
    except Exception:
        return payload
    for row in payload.get("array") or []:
        person = by_id.get(str(row.get("member_id")))
        if not person:
            continue
        row["bortle"] = person.get("bortle")
        if person.get("sky") and not row.get("sky"):
            row["sky"] = person.get("sky")
    return payload


def storage_bytes(root: Path) -> dict:
    probe = root if root.exists() else root.parent
    try:
        free = int(shutil.disk_usage(probe).free)
    except OSError:
        free = 0
    try:
        from host.core.disk import dir_size
        used = dir_size(root)
    except Exception:
        used = _walk_size(root)
    if not used:
        used = _walk_size(root)
    return {"used_bytes": int(used), "free_bytes": free}


def joiner_storage(raw: dict | None) -> dict | None:
    """Phone line: free percent and rounded gigabytes. Not the host's byte counts."""
    if not raw:
        return None
    used = int(raw.get("used_bytes") or 0)
    free = int(raw.get("free_bytes") or 0)
    total = used + free
    if total <= 0:
        return {"free_pct": None, "free_gb": None, "total_gb": None}
    return {
        "free_pct": round(100.0 * free / total, 1),
        "free_gb": round(free / _GB, 1),
        "total_gb": round(total / _GB, 1),
    }


def _rig_identity(row: dict) -> str:
    profile = row.get("rig_profile") if isinstance(row.get("rig_profile"), dict) else {}
    if profile.get("rig_id") is not None:
        return f"id:{profile['rig_id']}"
    rig = row.get("rig")
    return f"key:{rig}" if rig else ""


def _member_rows(mid: str, mem: dict, subs: list[dict], uploads: list[dict], now: datetime, party_target: str | None, sheet: dict | None) -> list[dict]:
    """One contributor row per rig when a member is shooting with more than one.

    An upload that does not name a rig stays with that member's only rig, so a
    single-rig row still shows the in-flight percent.
    """
    buckets: dict[str, dict] = {}
    for sub in subs:
        buckets.setdefault(_rig_identity(sub) or "member", {"subs": [], "uploads": []})["subs"].append(sub)
    loose: list[dict] = []
    for row in uploads:
        key = _rig_identity(row)
        if key and key in buckets:
            buckets[key]["uploads"].append(row)
        elif key and len(buckets) != 1:
            buckets.setdefault(key, {"subs": [], "uploads": []})["uploads"].append(row)
        else:
            loose.append(row)
    named = [key for key in buckets if key != "member"]
    if "member" in buckets and len(named) == 1:
        home = named[0]
        buckets[home]["subs"].extend(buckets["member"]["subs"])
        buckets[home]["uploads"].extend(buckets["member"]["uploads"])
        del buckets["member"]
    if len(buckets) <= 1:
        key = next(iter(buckets), "")
        return [_member_row(mid, mem, subs, uploads, now, party_target, sheet, key, split=False)]
    home = _rig_identity(_newest(subs) or {}) or next(iter(buckets))
    buckets.setdefault(home, {"subs": [], "uploads": []})["uploads"].extend(loose)
    return [
        _member_row(mid, mem, bucket["subs"], bucket["uploads"], now, party_target, sheet, key, split=True)
        for key, bucket in buckets.items()
    ]


def _member_row(mid: str, mem: dict, subs: list[dict], uploads: list[dict], now: datetime, party_target: str | None, sheet: dict | None = None, rig_key: str = "", split: bool = False) -> dict:
    latest_sub = _newest(subs)
    latest_upload = _newest(uploads)
    activity = latest_sub
    upload_state = _outcome(latest_sub) if latest_sub else "none"
    if _is_newer(latest_upload, latest_sub):
        activity = latest_upload
        upload_state = _upload_state(latest_upload)
    when = _parse_ts((activity or {}).get("received_at")) if activity else None
    header_sub = latest_sub
    header = (header_sub or {}).get("header") or {}
    filt = filter_bucket(header) if header_sub else None
    rig_id, rig_name = _rig_label(mem, subs, sheet, rig_key)
    exposure = _number(header.get("exptime")) if header_sub else None
    target = _text(header.get("object_name")) or party_target
    received = len(subs)
    accepted = [sub for sub in subs if _outcome(sub) == "accepted"]
    rejected = [sub for sub in subs if _outcome(sub) in _REJECTED]
    uploaded_s = sum(_exptime(sub) for sub in subs)
    accepted_s = sum(_exptime(sub) for sub in accepted)
    camera, scope, photo = _rig_fields(mem, sheet)
    progress, queued = _upload_progress(uploads)
    from .engine.sky_background import contributor_sky
    sky = contributor_sky(accepted)
    received_when = _parse_ts((latest_sub or {}).get("received_at")) if latest_sub else None
    age = _age(when, now)
    hfr = _hfr_stats(subs)
    return {
        "member_id": mid,
        "name": rig_name if split and rig_name else str(mem.get("name") or mid),
        "rig_id": rig_id,
        "rig_name": rig_name,
        "host": bool(mem.get("host")),
        "status": status_from_age(age, exposure, queue_empty=_queue_empty(uploads)),
        "health": health_from_age(age, exposure),
        "target": target,
        "filter": filt,
        "exposure_s": exposure,
        "last_frame_at": _stamp(when),
        "last_frame_received_at": _stamp(received_when),
        "upload_state": upload_state,
        "upload_progress": progress,
        "queued_count": queued,
        "photo_url": photo,
        "camera": camera,
        "scope": scope,
        "frames_received": received,
        "frames_accepted": len(accepted),
        "frames_rejected": len(rejected),
        "accept_rate": _rate(len(accepted), received),
        "hours_uploaded": _hours(uploaded_s),
        "hours_accepted": _hours(accepted_s),
        **_stack_weight_fields(accepted),

        "sky": sky,
        **hfr,
    }


def _live(row: dict) -> dict:
    return {
        "member_id": row["member_id"],
        "name": row["name"],
        "host": row["host"],
        "status": row["status"],
        "target": row["target"],
        "filter": row["filter"],
        "exposure_s": row["exposure_s"],
        "last_frame_at": row["last_frame_at"],
        "upload_state": row["upload_state"],
        "upload_progress": row["upload_progress"],
        "queued_count": row["queued_count"],
        "photo_url": row["photo_url"],
        "camera": row["camera"],
        "scope": row["scope"],
        "rig_id": row.get("rig_id"),
        "rig_name": row.get("rig_name"),
        "hours_accepted": row.get("hours_accepted"),
        "stack_weight": row.get("stack_weight"),
        "stack_weight_pct": row.get("stack_weight_pct"),
        "weight_breakdown": row.get("weight_breakdown"),

        "sky": row.get("sky"),
        "bortle": row.get("bortle"),
        "frames_received": row.get("frames_received"),
        "frames_accepted": row.get("frames_accepted"),
        "frames_rejected": row.get("frames_rejected"),
        "health": row.get("health"),
        "last_frame_received_at": row.get("last_frame_received_at"),
        "hfr_latest_px": row.get("hfr_latest_px"),
        "hfr_latest_as": row.get("hfr_latest_as"),
        "hfr_median_px": row.get("hfr_median_px"),
        "hfr_median_as": row.get("hfr_median_as"),
    }


def _stats(row: dict) -> dict:
    return {
        "member_id": row["member_id"],
        "name": row["name"],
        "host": row["host"],
        "rig_id": row.get("rig_id"),
        "frames_received": row["frames_received"],
        "frames_accepted": row["frames_accepted"],
        "frames_rejected": row["frames_rejected"],
        "accept_rate": row["accept_rate"],
        "hours_uploaded": row["hours_uploaded"],
        "hours_accepted": row["hours_accepted"],
        "health": row.get("health"),
        "last_frame_at": row.get("last_frame_at"),
        "last_frame_received_at": row.get("last_frame_received_at"),
        "hfr_latest_px": row.get("hfr_latest_px"),
        "hfr_latest_as": row.get("hfr_latest_as"),
        "hfr_median_px": row.get("hfr_median_px"),
        "hfr_median_as": row.get("hfr_median_as"),
    }


def _health(row: dict) -> dict:
    return {
        "member_id": row["member_id"],
        "rig_id": row.get("rig_id"),
        "name": row["name"],
        "host": row["host"],
        "health": row.get("health") or "idle",
        "frames_accepted": row["frames_accepted"],
        "frames_received": row["frames_received"],
        "last_frame_at": row.get("last_frame_at"),
        "last_frame_received_at": row.get("last_frame_received_at"),
        "hfr_latest_px": row.get("hfr_latest_px"),
        "hfr_latest_as": row.get("hfr_latest_as"),
        "hfr_median_px": row.get("hfr_median_px"),
        "hfr_median_as": row.get("hfr_median_as"),
        "exposure_s": row.get("exposure_s"),
    }


def rig_health_for_party(party) -> list[dict]:
    """Per-rig health rows from the same stack telemetry the live dashboard reads."""
    payload = member_payload(party)
    rows = payload.get("rig_health")
    return list(rows) if isinstance(rows, list) else []


def _totals(rows: list[dict], subs: list[dict]) -> dict:
    accepted = [sub for sub in subs if _outcome(sub) == "accepted"]
    received = sum(row["frames_received"] for row in rows)
    accepted_n = sum(row["frames_accepted"] for row in rows)
    rejected_n = sum(row["frames_rejected"] for row in rows)
    by_filter: dict[str, dict] = {}
    integration_s = 0.0
    for sub in accepted:
        seconds = _exptime(sub)
        integration_s += seconds
        key = filter_bucket(sub.get("header") or {})
        bucket = by_filter.setdefault(key, {"integration_s": 0.0, "frames_accepted": 0})
        bucket["integration_s"] += seconds
        bucket["frames_accepted"] += 1
    filters = {
        key: {
            "integration_s": float(bucket["integration_s"]),
            "integration_hours": _hours(bucket["integration_s"]),
            "frames_accepted": bucket["frames_accepted"],
        }
        for key, bucket in sorted(by_filter.items())
    }
    online = sum(1 for row in rows if row["status"] != "offline")
    return {
        "integration_s": float(integration_s),
        "integration_hours": _hours(integration_s),
        "by_filter": filters,
        "frames_received": received,
        "frames_accepted": accepted_n,
        "frames_rejected": rejected_n,
        "accept_rate": _rate(accepted_n, received),
        "online": online,
        "array_size": len(rows),
        "online_label": f"{online}/{len(rows)}",
    }


def _preview(manifest: dict, now: datetime) -> dict:
    live = manifest.get("live_preview") or {}
    last = manifest.get("last_render") or {}
    when = _parse_ts(live.get("at") or last.get("at"))
    try:
        version = int(last.get("version") or live.get("version") or 0)
    except (TypeError, ValueError):
        version = 0
    age = _age(when, now)
    return {
        "updated_at": _stamp(when),
        "version": version,
        "age_s": None if age is None else int(age),
    }


def _stack_weight_fields(accepted: list[dict]) -> dict:
    weights = [float(sub["stack_weight"]) for sub in accepted if sub.get("stack_weight") is not None]
    total = sum(weights)
    pcts = [float(sub["stack_weight_pct"]) for sub in accepted if sub.get("stack_weight_pct") is not None]
    breakdowns = [sub.get("weight_breakdown") for sub in accepted if isinstance(sub.get("weight_breakdown"), dict)]
    breakdown = None
    if breakdowns:
        n = len(breakdowns)
        breakdown = {
            key: round(sum(float(row.get(key) or 0.0) for row in breakdowns) / n, 4)
            for key in ("noise", "sharpness", "overlap")
        }
    return {
        "stack_weight": round(total, 6) if weights else None,
        "stack_weight_pct": round(sum(pcts), 2) if pcts else None,
        "weight_breakdown": breakdown,
    }


def _stack_weight_subs(subs: list[dict]) -> list[dict]:
    rows = []
    for sub in subs:
        if sub.get("status") != "accepted" or sub.get("stack_weight") is None:
            continue
        rows.append({
            "id": sub.get("id"),
            "member": sub.get("member"),
            "filename": sub.get("filename"),
            "rig": sub.get("rig"),
            "stack_weight": sub.get("stack_weight"),
            "stack_weight_pct": sub.get("stack_weight_pct"),
            "weight_breakdown": sub.get("weight_breakdown"),
        })
    rows.sort(key=lambda row: (-(row.get("stack_weight") or 0.0), str(row.get("id") or "")))
    return rows


def _refresh_manifest_weights(root: Path, manifest: dict) -> dict:
    """Fill stack weights on a telemetry snapshot, including older manifests."""
    try:
        from .engine.session import StackSession
        session = StackSession(root)
        with session._locked():
            session.refresh_stack_weights()
        return session.m
    except Exception:
        return manifest


def _newest(rows: list[dict]) -> dict | None:
    best = None
    best_at = None
    for row in rows:
        at = _parse_ts(row.get("received_at"))
        if best is None or (at is not None and (best_at is None or at >= best_at)):
            best = row
            best_at = at
    return best


def _is_newer(upload: dict | None, sub: dict | None) -> bool:
    if upload is None:
        return False
    if sub is None:
        return True
    upload_at = _parse_ts(upload.get("received_at"))
    sub_at = _parse_ts(sub.get("received_at"))
    if upload_at is None:
        return False
    if sub_at is None:
        return True
    return upload_at >= sub_at


def _outcome(sub: dict | None) -> str:
    if not sub:
        return "none"
    status = sub.get("status")
    if status:
        return str(status)
    quality = sub.get("quality") or {}
    if isinstance(quality, dict) and quality.get("status"):
        return str(quality["status"])
    return "failed"


def _upload_member(row: dict) -> str:
    who = row.get("who") if isinstance(row.get("who"), dict) else {}
    return str(row.get("member") or who.get("id") or "")


def _exptime(sub: dict) -> float:
    return _number((sub.get("header") or {}).get("exptime")) or 0.0


def _number(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _hours(seconds: float) -> float:
    return round(float(seconds) / 3600.0, 6)


def _rate(accepted: int, received: int) -> float | None:
    if received <= 0:
        return None
    return round(accepted / received, 4)


def _parse_ts(value) -> datetime | None:
    from app.utc_time import parse_utc

    return parse_utc(value)


def _stamp(when: datetime | None) -> str | None:
    if when is None:
        return None
    return when.astimezone(timezone.utc).isoformat(timespec="seconds")


def _upload_state(row: dict) -> str:
    kind = str(row.get("status") or "processing").lower()
    if kind in _QUEUED:
        return "queued"
    if kind in {"failed", "rejected", "accepted"}:
        return kind
    return "processing"


def _queue_empty(uploads: list[dict]) -> bool:
    for row in uploads:
        kind = str(row.get("status") or "").lower()
        if kind in _QUEUED or kind in {"processing", "uploading"}:
            return False
    return True


def _upload_progress(uploads: list[dict]) -> tuple[int | None, int]:
    queued = [row for row in uploads if str(row.get("status") or "").lower() in _QUEUED]
    active = [row for row in uploads if str(row.get("status") or "").lower() in {"processing", "uploading"}]
    newest = _newest(active)
    return (None if newest is None else _percent(newest)), len(queued)


def _percent(row: dict) -> int | None:
    if row.get("progress") is not None:
        value = _number(row.get("progress"))
    elif row.get("bytes_received") is not None and _number(row.get("size")):
        value = 100.0 * (_number(row.get("bytes_received")) or 0.0) / _number(row.get("size"))
    elif row.get("bytes") is not None and _number(row.get("total")):
        value = 100.0 * (_number(row.get("bytes")) or 0.0) / _number(row.get("total"))
    else:
        return None
    if value is None:
        return None
    return int(max(0, min(100, round(value))))


def _iso_created(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    text = str(value).strip()
    return text or None


def _rig_label(mem: dict, subs: list[dict], sheet: dict | None, rig_key: str) -> tuple[str | None, str | None]:
    profile: dict = {}
    for sub in reversed(subs):
        snap = sub.get("rig_profile") if isinstance(sub.get("rig_profile"), dict) else None
        if snap:
            profile = snap
            break
    if not profile and isinstance(mem.get("rig"), dict):
        profile = mem["rig"]
    rig_id = rig_key[3:] if rig_key.startswith("id:") else None
    if rig_id is None and profile.get("rig_id") is not None:
        rig_id = str(profile["rig_id"])
    name = _text(profile.get("name")) or _text((sheet or {}).get("name"))
    member = _text(mem.get("name")) or ""
    if name is None and member.casefold() not in _ROLE_NAMES:
        name = member or None
    return rig_id, name


def _rig_fields(mem: dict, sheet: dict | None) -> tuple[str | None, str | None, str | None]:
    snap = mem.get("rig") if isinstance(mem.get("rig"), dict) else {}
    pub = sheet or {}
    camera = pub.get("camera") or snap.get("camera")
    scope = pub.get("telescope") or snap.get("telescope") or snap.get("scope")
    if isinstance(camera, dict):
        camera = camera.get("model")
    if isinstance(scope, dict):
        scope = scope.get("model")
    photo = _photo_url(pub.get("photo")) or _photo_url(snap.get("photo_url") or snap.get("photo"))
    return _text(camera), _text(scope), photo


def _photo_url(photo) -> str | None:
    if isinstance(photo, str) and photo.strip():
        return photo.strip()
    if isinstance(photo, dict):
        for key in ("192", "96", "512"):
            if photo.get(key):
                return str(photo[key])
    return None


def _rig_sheets(member_ids: list[str]) -> dict[str, dict]:
    """Active rig sheet for each member id that is a user id. Missing tables stay empty."""
    ids = []
    for mid in member_ids:
        try:
            ids.append(int(str(mid)))
        except (TypeError, ValueError):
            continue
    if not ids:
        return {}
    try:
        from app.db import session
        from app.rigs_routes import active_rigs, public_rig
        db = session()
    except Exception:
        return {}
    try:
        found = active_rigs(db, ids)
        out = {}
        for uid, rig in found.items():
            pub = public_rig(rig)
            if pub:
                out[str(uid)] = pub
        return out
    except Exception:
        return {}
    finally:
        db.close()


def _paused(root: Path | None) -> bool:
    if root is None:
        return False
    try:
        from app.preview_control import is_paused
        return is_paused(root)
    except Exception:
        return False


def _walk_size(root: Path) -> int:
    total = 0
    if not root.exists():
        return 0
    for path in root.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        try:
            total += path.stat().st_size
        except OSError:
            continue
    return total


def _age(when: datetime | None, now: datetime) -> float | None:
    if when is None:
        return None
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return max(0.0, (now - when).total_seconds())


def _sub_hfr(sub: dict) -> tuple[float | None, float | None]:
    """HFR in native pixels, plus arcsec when a pixel scale is known. Never guessed."""
    psf = sub.get("psf") if isinstance(sub.get("psf"), dict) else {}
    hfr_px = _number(psf.get("hfr_px"))
    if hfr_px is None or hfr_px <= 0:
        return None, None
    hfr_as = _number(psf.get("hfr_as"))
    if hfr_as is None or hfr_as <= 0:
        scale = None
        try:
            from app.engine.quality import sub_scale
            scale, _src = sub_scale(sub)
        except Exception:
            rating = sub.get("rating") if isinstance(sub.get("rating"), dict) else {}
            scale = _number(rating.get("scale"))
            if scale is None:
                scale = _number((sub.get("header") or {}).get("pixscale"))
        if scale and scale > 0:
            hfr_as = hfr_px * float(scale)
        else:
            hfr_as = None
    return round(float(hfr_px), 3), None if hfr_as is None else round(float(hfr_as), 3)


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return round(float(ordered[mid]), 3)
    return round((float(ordered[mid - 1]) + float(ordered[mid])) / 2.0, 3)


def _hfr_stats(subs: list[dict]) -> dict:
    measured: list[tuple[datetime | None, float, float | None]] = []
    for sub in subs:
        px, arc = _sub_hfr(sub)
        if px is None:
            continue
        measured.append((_parse_ts(sub.get("received_at")), px, arc))
    measured.sort(key=lambda item: item[0] or datetime.min.replace(tzinfo=timezone.utc))
    empty = {
        "hfr_latest_px": None,
        "hfr_latest_as": None,
        "hfr_median_px": None,
        "hfr_median_as": None,
    }
    if not measured:
        return empty
    latest = measured[-1]
    window = measured[-HFR_ROLLING_WINDOW:]
    arc_values = [item[2] for item in window if item[2] is not None]
    return {
        "hfr_latest_px": latest[1],
        "hfr_latest_as": latest[2],
        "hfr_median_px": _median([item[1] for item in window]),
        "hfr_median_as": _median(arc_values) if arc_values else None,
    }
