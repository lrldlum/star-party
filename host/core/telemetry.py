"""Host live-session payload. The numbers come from the engine stack; this adds disk used and free."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


def host_payload(state) -> dict:
    from app.party_telemetry import (
        _refresh_manifest_weights, apply_live_flag, build_session, empty_session, read_incoming, storage_bytes,
    )
    from app.preview_control import is_paused

    party = state.party if isinstance(getattr(state, "party", None), dict) else None
    block = _party_block(party)
    now = datetime.now(timezone.utc)
    if not party or not party.get("stack_id"):
        session = empty_session()
        return apply_live_flag({"party": block, **session, "storage": None, "rig_health": []})
    from app.engine_routes import stacks_root

    root = Path(stacks_root()) / str(party["stack_id"])
    manifest = _read_manifest(root)
    if manifest is None:
        session = empty_session()
    else:
        manifest = _refresh_manifest_weights(root, manifest)
        session = build_session(manifest, read_incoming(root), now, target=party.get("target"))
    try:
        session["preview"]["paused"] = is_paused(root)
    except Exception:
        session["preview"]["paused"] = False
    payload = apply_live_flag({"party": block, **session, "storage": storage_bytes(root)})
    try:
        from app.db import session as db_session
        from app.models import Party
        from app.party_telemetry import attach_contributor_context
        db = db_session()
        try:
            row = db.get(Party, int(party["id"]))
            if row is not None:
                attach_contributor_context(row, payload)
        finally:
            db.close()
    except Exception:
        pass
    return payload


def _party_block(party: dict | None) -> dict | None:
    if not party:
        return None
    return {
        "id": party.get("id"),
        "name": party.get("name"),
        "stack_id": party.get("stack_id"),
        "target": party.get("target"),
        "status": party.get("status"),
        "members": party.get("members"),
    }


def _read_manifest(root: Path) -> dict | None:
    path = root / "manifest.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
