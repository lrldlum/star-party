"""Human-readable labels for frames the stacker already rejected.

This only rewrites stored reason text for the live screens. Accept/reject
decisions and stacking math stay in the engine.
"""

from __future__ import annotations


def human_reject_reason(reason: str | None) -> str:
    text = " ".join(str(reason or "").split())
    if not text:
        return "rejected"
    lowered = text.casefold()
    if "trail" in lowered or "elongat" in lowered:
        return "trailed stars"
    if "too few stars" in lowered or "few stars" in lowered or "no stars" in lowered:
        return "too few stars"
    if "different target" in lowered:
        return "different target"
    if "coordinate" in lowered or "plate-solve" in lowered or "platesolve" in lowered:
        return "no coordinates"
    return text


def rejection_record(sub: dict, member_name: str) -> dict | None:
    status = str(sub.get("status") or "")
    if status not in {"rejected", "failed"}:
        quality = sub.get("quality") if isinstance(sub.get("quality"), dict) else {}
        status = str(quality.get("status") or status)
    if status not in {"rejected", "failed"}:
        return None
    raw = sub.get("reason")
    if not raw and isinstance(sub.get("quality"), dict):
        raw = sub["quality"].get("reason")
    label = human_reject_reason(raw if isinstance(raw, str) else None)
    return {
        "member_id": str(sub.get("member") or ""),
        "name": member_name or "A member",
        "file": sub.get("filename") or sub.get("file"),
        "reason": raw if isinstance(raw, str) and raw.strip() else label,
        "label": label,
        "received_at": sub.get("received_at"),
    }
