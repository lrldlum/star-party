"""Subs a user sent to party engine stacks (ASIAIR uploads), shaped like the DB subs on /api/me/subs.

The phone uploads ASIAIR subs to /api/stacks/{id}/subs (file-based StackSession), not to the DB Sub
table, so Tonight's counts and Recent subs need both sources.
"""
from __future__ import annotations


def engine_subs_for_user(user_id: int, display_name: str = "") -> list[dict]:
    try:
        from .engine.session import StackSession
        from .engine_routes import _ID, stacks_root
    except Exception:
        return []
    root = stacks_root()
    if not root.exists():
        return []
    uid = str(user_id)
    out: list[dict] = []
    for d in sorted(root.iterdir()):
        if not d.is_dir() or not _ID.match(d.name):
            continue
        try:
            s = StackSession(d)
        except Exception:
            continue
        if uid not in (s.m.get("members") or {}):
            continue
        for sub in (s.m.get("subs") or {}).values():
            if str(sub.get("member")) != uid:
                continue
            h = sub.get("header") or {}
            q = sub.get("quality") or {}
            out.append({
                "id": f"stack:{s.m['id']}:{sub['id']}",
                "source": "party_stack",
                "stack_id": s.m["id"],
                "stack_name": s.m.get("name"),
                "party_id": s.m.get("party_id"),
                "filename": sub.get("filename"),
                "status": sub.get("status"),
                "reject_reason": sub.get("reason"),
                "flags": list(sub.get("flags") or q.get("flags") or []),
                "exptime": h.get("exptime"),
                "filter": h.get("filter_name"),
                "channel": sub.get("channel"),
                "star_count": q.get("star_count"),
                "fwhm_arcsec": None,
                "fwhm_px": q.get("fwhm_px") or None,
                "eccentricity": q.get("eccentricity"),
                "background": q.get("background"),
                "weight": sub.get("weight"),
                "instrument": h.get("instrument"),
                "display_name": display_name,
                "target_id": None,
                "created_at": sub.get("received_at"),
                "integrated": sub.get("status") == "accepted",
            })
    return out


def engine_stats(subs: list[dict]) -> dict:
    accepted = [s for s in subs if s["status"] == "accepted"]
    return {
        "sub_count": len(accepted),
        "exposure_s": float(sum(s["exptime"] or 0 for s in accepted)),
        "stacks": len({s["stack_id"] for s in accepted}),
    }
