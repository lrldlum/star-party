"""Co-host replica of party state, stack progress, and the incoming frame manifest.

The snapshot is what a promoted co-host uses to resume stacking without dropping
already-accepted frames or asking members to leave and rejoin. Pixel data stays
on the host disk; this file is the control plane: target, calibration, stack
counts, accepted hashes, and in-flight uploads.
"""

from __future__ import annotations
from .engine.atomic_io import atomic_replace

import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from .models import Party, Target, utcnow
from .utc_time import as_utc


REPLICA_DIRNAME = "_replicas"


def replica_root() -> Path:
    from .engine_routes import stacks_root

    # Keep replica files beside the stacks folder so stack listing never treats them as a stack.
    root = stacks_root().parent / REPLICA_DIRNAME
    root.mkdir(parents=True, exist_ok=True)
    return root


def replica_path(party_id: int) -> Path:
    return replica_root() / f"{int(party_id)}.json"


def _iso(moment: datetime | None) -> str | None:
    stamp = as_utc(moment)
    if stamp is None:
        return None
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(timezone.utc)
    return stamp.isoformat()


def _sub_row(sub_id: str, sub: dict) -> dict:
    header = sub.get("header") if isinstance(sub.get("header"), dict) else {}
    return {
        "id": str(sub.get("id") or sub_id),
        "sha256": sub.get("sha256") or sub.get("hash"),
        "member": str(sub.get("member") or ""),
        "status": sub.get("status") or "queued",
        "filename": sub.get("filename") or sub.get("name"),
        "exptime": header.get("exptime") or sub.get("exptime"),
        "filter": header.get("filter") or sub.get("filter"),
        "channel": sub.get("channel"),
        "integrated": bool(sub.get("integrated") or sub.get("status") == "accepted"),
    }


def _incoming_row(row: dict) -> dict:
    return {
        "id": row.get("id") or row.get("upload_id"),
        "member": str(row.get("member") or row.get("member_id") or ""),
        "filename": row.get("filename") or row.get("name"),
        "sha256": row.get("sha256") or row.get("hash"),
        "received": row.get("received") or row.get("bytes"),
        "size": row.get("size") or row.get("size_bytes"),
        "status": row.get("status") or "uploading",
    }


def _calibration_from_manifest(manifest: dict) -> dict:
    members = manifest.get("members") if isinstance(manifest.get("members"), dict) else {}
    out = {}
    for member_id, row in members.items():
        if not isinstance(row, dict):
            continue
        calib = row.get("calibration") if isinstance(row.get("calibration"), dict) else {}
        kinds = row.get("calib") if isinstance(row.get("calib"), dict) else {}
        out[str(member_id)] = {
            "flat": bool(calib.get("flat") or kinds.get("flat") or row.get("flat")),
            "dark": bool(calib.get("dark") or kinds.get("dark") or row.get("dark")),
            "bias": bool(calib.get("bias") or kinds.get("bias") or row.get("bias")),
            "darkflat": bool(calib.get("darkflat") or kinds.get("darkflat") or row.get("darkflat")),
            "status": row.get("status") or "active",
        }
    masters = manifest.get("masters") if isinstance(manifest.get("masters"), dict) else {}
    return {"members": out, "masters": {str(k): True for k in masters}}


def build_replica(db: Session, party: Party) -> dict:
    """Current party snapshot a co-host can resume from. No coordinates."""
    from .party_logic import party_members, party_name, party_stack_summary, party_target_label
    from .party_telemetry import load_party_manifest, read_incoming

    target = db.get(Target, party.target_id) if party.target_id else None
    loaded = None
    try:
        loaded = load_party_manifest(party.id)
    except Exception:
        loaded = None
    manifest = loaded[1] if loaded else {}
    root = loaded[0] if loaded else None
    incoming = []
    if root is not None:
        try:
            incoming = [_incoming_row(row) for row in read_incoming(root)]
        except Exception:
            incoming = []
    subs_raw = manifest.get("subs") if isinstance(manifest.get("subs"), dict) else {}
    frames = [_sub_row(sid, sub) for sid, sub in subs_raw.items() if isinstance(sub, dict)]
    accepted = [row for row in frames if row.get("status") == "accepted"]
    stacked_hashes = sorted({row["sha256"] for row in accepted if row.get("sha256")})
    last_render = manifest.get("last_render") if isinstance(manifest.get("last_render"), dict) else {}
    stack = party_stack_summary(target, party.id) or {}
    revision = int(getattr(party, "replica_revision", 0) or 0) + 1
    members = []
    try:
        members = [
            {"id": row["id"], "display_name": row["display_name"], "role": row.get("role"), "is_host": row.get("is_host")}
            for row in party_members(db, party)
        ]
    except Exception:
        members = []
    return {
        "party_id": party.id,
        "revision": revision,
        "captured_at": _iso(utcnow()),
        "party": {
            "id": party.id,
            "name": party_name(db, party),
            "status": party.status,
            "night_label": party.night_label,
            "target_id": party.target_id,
            "target_label": party_target_label(db, party),
            "host_user_id": party.host_user_id,
            "acting_host_user_id": getattr(party, "acting_host_user_id", None),
        },
        "target": None if target is None else {
            "id": target.id,
            "name": party_target_label(db, party) or target.name,
            "ra": target.center_ra,
            "dec": target.center_dec,
            "accepted_count": target.accepted_count,
            "rejected_count": target.rejected_count,
            "total_exposure": target.total_exposure,
            "stack_version": target.stack_version,
            "status": target.status,
        },
        "stack": {
            "stack_id": manifest.get("id") or (root.name if root is not None else None),
            "accepted_count": stack.get("accepted_count") or len(accepted),
            "rejected_count": stack.get("rejected_count") or 0,
            "total_exposure": stack.get("total_exposure") or 0,
            "stack_version": last_render.get("version") or stack.get("stack_version") or 0,
            "preview_version": last_render.get("version") or stack.get("stack_version") or 0,
        },
        "calibration": _calibration_from_manifest(manifest),
        "members": members,
        "frames": frames,
        "stacked_hashes": stacked_hashes,
        "incoming": incoming,
        "resume": {
            "keep_stacked": stacked_hashes,
            "pending_frame_ids": [row["id"] for row in frames if row.get("status") not in {"accepted", "rejected", "withdrawn"}],
            "incoming_ids": [row["id"] for row in incoming if row.get("id")],
        },
    }


def write_replica(db: Session, party: Party) -> dict:
    snapshot = build_replica(db, party)
    path = replica_path(party.id)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot, separators=(",", ":")), encoding="utf-8")
    atomic_replace(tmp, path)
    party.replica_revision = int(snapshot["revision"])
    party.replica_updated_at = utcnow()
    return snapshot


def read_replica(party_id: int) -> dict | None:
    path = replica_path(party_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def resume_plan(replica: dict | None, local_hashes: set[str] | None = None) -> dict:
    """Which frames are already stacked. Resume never restacks a kept hash."""
    replica = replica or {}
    kept = set(replica.get("stacked_hashes") or replica.get("resume", {}).get("keep_stacked") or [])
    have = set(local_hashes or [])
    already = sorted(kept & have) if have else sorted(kept)
    missing = sorted(kept - have) if have else []
    pending = list((replica.get("resume") or {}).get("pending_frame_ids") or [])
    incoming = list((replica.get("resume") or {}).get("incoming_ids") or [])
    return {
        "stack_version": (replica.get("stack") or {}).get("stack_version") or 0,
        "accepted_count": (replica.get("stack") or {}).get("accepted_count") or len(kept),
        "already_stacked": already,
        "missing_locally": missing,
        "pending_frame_ids": pending,
        "incoming_ids": incoming,
        "rejoin_required": False,
    }


def forget_replica(party_id: int) -> None:
    path = replica_path(party_id)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
