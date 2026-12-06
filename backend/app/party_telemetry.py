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

import json
from datetime import datetime, timezone
from pathlib import Path

# A frame inside two minutes is still on the exposure cadence (imaging).
# Inside ten minutes the rig is clearing a backlog (uploading).
# Inside the room's half-hour shooting window it is idle. Older than that, or
# never seen, it is offline.
IMAGING_MAX_AGE_S = 120
UPLOADING_MAX_AGE_S = 10 * 60
IDLE_MAX_AGE_S = 30 * 60

_REJECTED = {"rejected", "failed"}


def status_from_age(age_s: float | None) -> str:
    if age_s is None:
        return "offline"
    if age_s < IMAGING_MAX_AGE_S:
        return "imaging"
    if age_s < UPLOADING_MAX_AGE_S:
        return "uploading"
    if age_s < IDLE_MAX_AGE_S:
        return "idle"
    return "offline"


def empty_session() -> dict:
    return {
        "preview": {"updated_at": None, "version": 0, "age_s": None},
        "array": [],
        "members": [],
        "totals": _totals([], []),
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

    ids = set(by_sub) | set(by_upload)
    for mid, mem in members.items():
        if mem.get("host"):
            ids.add(str(mid))

    rows = []
    for mid in ids:
        mem = members.get(mid) or {}
        if not mem.get("host") and not by_sub.get(mid) and not by_upload.get(mid):
            continue
        rows.append(_member_row(mid, mem, by_sub.get(mid) or [], by_upload.get(mid) or [], now, target))
    rows.sort(key=lambda row: (not row["host"], (row["name"] or "").casefold(), row["member_id"]))
    return {
        "preview": _preview(manifest, now),
        "array": [_live(row) for row in rows],
        "members": [_stats(row) for row in rows],
        "totals": _totals(rows, subs),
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
    for child in sorted(root.iterdir()):
        manifest_path = child / "manifest.json"
        if not manifest_path.is_file():
            continue
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("party_id") == party_id:
            return child, data
    return None


def member_payload(party) -> dict:
    """Joiner view: the same session, without host disk figures."""
    now = datetime.now(timezone.utc)
    loaded = load_party_manifest(party.id)
    target = getattr(party, "target_label", None)
    if loaded is None:
        session = empty_session()
        stack_id = None
    else:
        root, manifest = loaded
        session = build_session(manifest, read_incoming(root), now, target=target)
        stack_id = str(manifest.get("id") or root.name)
    status = getattr(party, "status", None) or "open"
    if status == "open":
        status = "live"
    return {
        "party": {
            "id": party.id,
            "name": party.name,
            "stack_id": stack_id,
            "target": target,
            "status": status,
        },
        **session,
    }


def _member_row(mid: str, mem: dict, subs: list[dict], uploads: list[dict], now: datetime, party_target: str | None) -> dict:
    latest_sub = _newest(subs)
    latest_upload = _newest(uploads)
    activity = latest_sub
    upload_state = _outcome(latest_sub) if latest_sub else "none"
    if _is_newer(latest_upload, latest_sub):
        activity = latest_upload
        upload_state = "processing"
    when = _parse_ts((activity or {}).get("received_at")) if activity else None
    header_sub = latest_sub
    header = (header_sub or {}).get("header") or {}
    filt = _text(header.get("filter_name"))
    exposure = _number(header.get("exptime")) if header_sub else None
    target = _text(header.get("object_name")) or party_target
    received = len(subs)
    accepted = [sub for sub in subs if _outcome(sub) == "accepted"]
    rejected = [sub for sub in subs if _outcome(sub) in _REJECTED]
    uploaded_s = sum(_exptime(sub) for sub in subs)
    accepted_s = sum(_exptime(sub) for sub in accepted)
    return {
        "member_id": mid,
        "name": str(mem.get("name") or mid),
        "host": bool(mem.get("host")),
        "status": status_from_age(_age(when, now)),
        "target": target,
        "filter": filt,
        "exposure_s": exposure,
        "last_frame_at": _stamp(when),
        "upload_state": upload_state,
        "frames_received": received,
        "frames_accepted": len(accepted),
        "frames_rejected": len(rejected),
        "accept_rate": _rate(len(accepted), received),
        "hours_uploaded": _hours(uploaded_s),
        "hours_accepted": _hours(accepted_s),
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
    }


def _stats(row: dict) -> dict:
    return {
        "member_id": row["member_id"],
        "name": row["name"],
        "host": row["host"],
        "frames_received": row["frames_received"],
        "frames_accepted": row["frames_accepted"],
        "frames_rejected": row["frames_rejected"],
        "accept_rate": row["accept_rate"],
        "hours_uploaded": row["hours_uploaded"],
        "hours_accepted": row["hours_accepted"],
    }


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
        key = _text((sub.get("header") or {}).get("filter_name")) or "unknown"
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
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _stamp(when: datetime | None) -> str | None:
    if when is None:
        return None
    return when.astimezone(timezone.utc).isoformat(timespec="seconds")


def _age(when: datetime | None, now: datetime) -> float | None:
    if when is None:
        return None
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return max(0.0, (now - when).total_seconds())
