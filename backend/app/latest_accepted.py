"""Lightweight metadata for the newest accepted sub on a live stack.

The live room uses this to announce a newly landed frame without shipping the
full sub list. Existing clients ignore the extra object.
"""
from __future__ import annotations


def _text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _number(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return number


def display_name_for(sub: dict, member: dict | None) -> str:
    """Prefer the rig label (``Isaac's Rig``), then ``{member}'s Rig``, then the member name."""
    mem = member if isinstance(member, dict) else {}
    profile = sub.get("rig_profile") if isinstance(sub.get("rig_profile"), dict) else {}
    if not profile and isinstance(mem.get("rig"), dict):
        profile = mem["rig"]
    rig_name = _text(profile.get("name"))
    if rig_name:
        return rig_name
    member_name = _text(mem.get("name"))
    if member_name:
        if member_name.casefold().endswith(" rig") or member_name.casefold().endswith("'s rig"):
            return member_name
        return f"{member_name}'s Rig"
    return "a member"


def latest_accepted_from_manifest(manifest: dict | None, *, revision: int | None = None) -> dict | None:
    """Newest accepted light on this stack, or None when nothing has stacked yet."""
    if not isinstance(manifest, dict):
        return None
    members = manifest.get("members") if isinstance(manifest.get("members"), dict) else {}
    accepted: list[dict] = []
    for sub in (manifest.get("subs") or {}).values():
        if isinstance(sub, dict) and sub.get("status") == "accepted":
            accepted.append(sub)
    if not accepted:
        return None
    accepted.sort(key=lambda row: (str(row.get("received_at") or ""), str(row.get("id") or "")))
    sub = accepted[-1]
    mid = sub.get("member")
    member = members.get(mid) or members.get(str(mid) if mid is not None else "") or {}
    header = sub.get("header") if isinstance(sub.get("header"), dict) else {}
    exposure = _number(header.get("exptime"))
    count = len(accepted)
    rev = revision
    if rev is None:
        try:
            rev = int(((manifest.get("last_render") or {}).get("version")) or manifest.get("version") or 0)
        except (TypeError, ValueError):
            rev = 0
    return {
        "sub_number": count,
        "frame_count": count,
        "sub_id": _text(sub.get("id")),
        "member": str(mid) if mid is not None else None,
        "name": _text(member.get("name") if isinstance(member, dict) else None),
        "rig": _text(sub.get("rig")),
        "display_name": display_name_for(sub, member if isinstance(member, dict) else {}),
        "exposure_s": exposure,
        "revision": int(rev or 0),
        "received_at": _text(sub.get("received_at")),
    }


def public_latest_accepted(row: dict | None) -> dict | None:
    """Spectator-safe copy: no member ids, stack ids, or private keys."""
    if not isinstance(row, dict):
        return None
    return {
        "sub_number": row.get("sub_number") or row.get("frame_count"),
        "frame_count": row.get("frame_count") or row.get("sub_number"),
        "display_name": row.get("display_name") or row.get("name") or "a member",
        "exposure_s": row.get("exposure_s"),
        "revision": row.get("revision"),
        "received_at": row.get("received_at"),
    }
