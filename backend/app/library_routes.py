"""Library (Nov 22 2026): the caller's finished stacks and master frames from past sessions, apart from the party
list (which shows only active parties). Read-only."""
from __future__ import annotations

import json

from fastapi import APIRouter, Request
from sqlalchemy import select

from .db import session
from .security import resolve_user

router = APIRouter()


def _frames_by_kind(stack_dir, member: str) -> dict[str, dict]:
    """{kind: {rig: frame count}} for one member's calibration uploads in one stack."""
    out: dict[str, dict] = {}
    for f in stack_dir.glob(f"calib/{member}/*/raw/frames.json"):
        rig = f.parent.parent.name
        try:
            for fr in json.loads(f.read_text()):
                k = fr.get("kind")
                if k:
                    out.setdefault(k, {}).setdefault(rig, 0)
                    out[k][rig] += 1
        except Exception:
            continue
    return out


def library_for(db, viewer) -> dict:
    from .engine_routes import _ID, live_preview_url, stacks_root
    from .models import Party, Target, TargetMaster
    from .party_logic import party_name, party_state

    me = str(viewer.id)
    stacks, masters, target_ids = [], [], set()
    root = stacks_root()
    for d in sorted(root.iterdir()) if root.exists() else []:
        mf = d / "manifest.json"
        if not _ID.match(d.name) or not mf.exists():
            continue
        try:
            m = json.loads(mf.read_text())
        except Exception:
            continue
        if me not in (m.get("members") or {}):
            continue
        party = db.get(Party, m["party_id"]) if m.get("party_id") else None
        if party is not None and party.target_id:
            target_ids.add(party.target_id)
        acc = [s for s in (m.get("subs") or {}).values() if s.get("status") == "accepted"]
        exposure = float(sum(((s.get("header") or {}).get("exptime") or 0) for s in acc))
        rigs = {(s.get("member"), s.get("rig") or (s.get("rig_profile") or {}).get("name")) for s in acc}
        rig_names = sorted({
            str((s.get("rig_profile") or {}).get("name") or s.get("rig") or "").strip()
            for s in acc
        } - {""})
        rendered = int(((m.get("last_render") or {}).get("version")) or 0)
        has_preview = (d / "outputs" / "preview.png").exists() and rendered > 0 and acc
        share = d / "outputs" / "master_share.jpg"
        from .party_logic import download_window, downloads_allowed
        window = download_window(party) if party is not None else {"downloads_expired": False, "download_hours_left": None, "download_expires_at": None}
        allow_download = downloads_allowed(party)
        stacks.append({
            "stack_id": m["id"], "party_id": m.get("party_id"),
            "party_name": party_name(db, party) if party else m.get("name"),
            "party_state": party_state(party) if party else "ended",
            "target": (party.target_label if party else None) or m.get("name"),
            "date": m.get("created_at"), "subs": len(acc), "integration_s": exposure, "rigs": len(rigs),
            "rig_names": rig_names,
            "thumb_url": live_preview_url(m["id"], rendered) if has_preview else None,
            "share_url": None if not allow_download else (
                f"/api/stacks/{m['id']}/outputs/jpeg" if share.exists() else
                (live_preview_url(m["id"], rendered) if has_preview else None)
            ),
            **window,
        })
        from .final_masters import library_masters_for_stack, library_path, read_json

        recorded = read_json(library_path(d)) or {}
        for final in library_masters_for_stack(d, party_id=m.get("party_id")):
            layer = final.get("layer") or final.get("kind")
            party_id = m.get("party_id")
            downloads = {
                fmt: f"/api/parties/{party_id}/final-masters/{layer}/{fmt}"
                for fmt in ("fits", "tiff", "png", "jpeg")
            } if party_id is not None and allow_download else {}
            masters.append({
                "kind": layer, "layer": layer, "rig": "final", "stack_id": m["id"],
                "party_id": party_id, "party_name": stacks[-1]["party_name"],
                "date": recorded.get("registered_at") or stacks[-1]["date"],
                "frames": final.get("ncombine"),
                "exptime_s": final.get("exptime"),
                "integration_s": stacks[-1]["integration_s"],
                "thumb_url": downloads.get("jpeg"),
                "downloads": downloads,
                "notes": [f"Final {layer} master"],
            })
        cal = (m.get("calibration") or {}).get(me) or {}
        counts = _frames_by_kind(d, me)
        for rig, info in cal.items():
            for kind in ("flat", "darkflat", "dark", "bias"):
                if not info.get(kind):
                    continue
                masters.append({
                    "kind": kind, "rig": rig, "stack_id": m["id"], "party_id": m.get("party_id"), "party_name": stacks[-1]["party_name"],
                    "date": info.get("updated_at") or m.get("created_at"),
                    "frames": (counts.get(kind) or {}).get(rig),
                    "exptime_s": info.get("dark_exptime") if kind == "dark" else None,
                    "integration_s": stacks[-1]["integration_s"],
                    "thumb_url": stacks[-1]["thumb_url"],
                    "notes": [n for n in (info.get("notes") or [])
                              if (("flat dark" in n) if kind == "darkflat" else (kind in n and "flat dark" not in n))],
                })
    target_masters = []
    if target_ids:
        for row in db.scalars(select(TargetMaster).where(TargetMaster.target_id.in_(target_ids))).all():
            t = db.get(Target, row.target_id)
            target_masters.append({
                "target_id": row.target_id, "target": t.name if t else None, "channel": row.channel,
                "subs": row.sub_count, "integration_s": row.total_exposure,
                "date": row.updated_at.isoformat() if row.updated_at else None,
                "fits_url": f"/api/targets/{row.target_id}/masters/{row.channel}/master.fits",
                "thumb_url": f"/api/targets/{row.target_id}/masters/{row.channel}/preview.png?v={row.stack_version}"
                if row.preview_key else None,
            })
    key = lambda x: x.get("date") or ""
    return {"stacks": sorted(stacks, key=key, reverse=True), "masters": sorted(masters, key=key, reverse=True),
            "target_masters": sorted(target_masters, key=key, reverse=True)}


@router.get("/api/library")
def library(request: Request):
    db = session()
    try:
        viewer = resolve_user(db, request, required=True)
        return library_for(db, viewer)
    finally:
        db.close()
