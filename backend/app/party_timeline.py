"""Per-rig contributor timeline from stack manifests and live telemetry.

Reads the same frame records the stacker already wrote. Does not invent
exposures, and does not return site coordinates.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .leaderboard import party_manifests
from .party_telemetry import member_payload


def _parse(value) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp


def _iso(stamp: datetime | None) -> str | None:
    return stamp.isoformat() if stamp else None


def _filter_name(header: dict) -> str:
    raw = str(header.get("filter_name") or header.get("filter") or "").strip()
    return raw or "OSC"


def _rig_name(sub: dict, members: dict) -> str:
    profile = sub.get("rig_profile") or {}
    name = str(profile.get("name") or "").strip()
    if name:
        return name
    member = str(sub.get("member") or "")
    info = members.get(member) or members.get(str(member)) or {}
    return str(info.get("name") or info.get("display_name") or member or "Rig")


def party_timeline(party) -> dict:
    telemetry = member_payload(party)
    status_by_rig: dict[str, str] = {}
    for row in telemetry.get("array") or []:
        key = str(row.get("rig_id") or row.get("member_id") or row.get("name") or "")
        if key:
            status_by_rig[key] = str(row.get("status") or "offline")
        name = str(row.get("rig_name") or row.get("name") or "")
        if name:
            status_by_rig[name] = str(row.get("status") or "offline")

    frames: list[dict] = []
    for stack_id, manifest in party_manifests(party.id):
        members = manifest.get("members") or {}
        for sid, sub in (manifest.get("subs") or {}).items():
            if not isinstance(sub, dict):
                continue
            header = sub.get("header") or {}
            start = _parse(header.get("date_obs") or sub.get("received_at"))
            exposure = header.get("exptime")
            try:
                seconds = float(exposure) if exposure is not None else 0.0
            except (TypeError, ValueError):
                seconds = 0.0
            member = str(sub.get("member") or "")
            rig = _rig_name(sub, members)
            rig_id = str((sub.get("rig_profile") or {}).get("rig_id") or member or rig)
            frames.append({
                "id": str(sid),
                "stack_id": stack_id,
                "member_id": member,
                "rig_id": rig_id,
                "rig": rig,
                "filter": _filter_name(header),
                "exposure_s": seconds,
                "started_at": _iso(start),
                "status": str(sub.get("status") or "received"),
                "rejected": str(sub.get("status") or "") in {"rejected", "failed", "flagged"},
            })

    frames.sort(key=lambda row: row.get("started_at") or "")
    rigs: dict[str, dict] = {}
    for frame in frames:
        key = frame["rig_id"] or frame["rig"]
        row = rigs.setdefault(key, {
            "id": key,
            "name": frame["rig"],
            "member_id": frame["member_id"],
            "status": status_by_rig.get(key) or status_by_rig.get(frame["rig"]) or "idle",
            "frames": [],
            "gaps": [],
            "pauses": [],
        })
        row["frames"].append(frame)

    for row in rigs.values():
        ordered = [frame for frame in row["frames"] if frame.get("started_at")]
        for prev, nxt in zip(ordered, ordered[1:]):
            start = _parse(prev["started_at"])
            end = _parse(nxt["started_at"])
            if not start or not end:
                continue
            gap = (end - start).total_seconds() - float(prev.get("exposure_s") or 0)
            if gap >= max(90.0, float(prev.get("exposure_s") or 0)):
                row["gaps"].append({
                    "started_at": _iso(start),
                    "ended_at": _iso(end),
                    "seconds": round(gap, 1),
                    "kind": "gap",
                })
        if row["status"] == "clouds" and ordered:
            last = ordered[-1]
            row["pauses"].append({
                "started_at": last["started_at"],
                "ended_at": None,
                "kind": "clouds",
                "label": "Clouds",
            })
        for frame in row["frames"]:
            if frame.get("rejected"):
                row["pauses"].append({
                    "started_at": frame.get("started_at"),
                    "ended_at": frame.get("started_at"),
                    "kind": "rejected",
                    "label": "Rejected frame",
                })

    stamps = [_parse(frame["started_at"]) for frame in frames if frame.get("started_at")]
    start = min(stamps) if stamps else None
    end = max(stamps) if stamps else None
    filters = sorted({frame["filter"] for frame in frames})
    return {
        "party_id": party.id,
        "empty": not frames,
        "started_at": _iso(start),
        "ended_at": _iso(end),
        "filters": filters,
        "rigs": list(rigs.values()),
        "frame_count": len(frames),
    }
