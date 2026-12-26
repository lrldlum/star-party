"""Lifetime points and star quality for a member profile.

Ratings live on accepted party-stack subs (engine/quality.py): points = minutes × stars,
avg ★ = points / rated minutes (1 dp). A file (sha256) counts once per user, first party wins,
the same rule as the all-time leaderboard. Parties joined and hosted come from the party tables.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .engine.quality import minutes_of, standings
from .leaderboard import _manifests
from .models import Party, PartyMember

EMPTY = {
    "points": 0,
    "avg_stars": None,
    "minutes": 0.0,
    "rated_minutes": 0.0,
    "accepted_frames": 0,
    "parties_joined": 0,
    "parties_hosted": 0,
}


def _user_manifests(user_id: int) -> list[dict]:
    """Accepted subs for one member across every party stack, each file counted once."""
    uid = str(user_id)
    seen: dict[str, tuple[str, str, str]] = {}
    stacks: list[tuple[str, dict]] = []
    for stack_id, manifest in _manifests():
        if not (manifest.get("party_id") or manifest.get("retired_party_id")):
            continue
        kept = {}
        for sid, rec in (manifest.get("subs") or {}).items():
            if rec.get("status") != "accepted" or str(rec.get("member")) != uid:
                continue
            key = rec.get("sha256") or f"{stack_id}/{sid}"
            stamp = rec.get("received_at") or ""
            if key in seen and seen[key][0] <= stamp:
                continue
            seen[key] = (stamp, stack_id, sid)
            kept[sid] = rec
        if kept:
            stacks.append((stack_id, {**manifest, "subs": kept}))
    first = {(stack_id, sid) for _stamp, stack_id, sid in seen.values()}
    return [
        {**manifest, "subs": {sid: rec for sid, rec in manifest["subs"].items() if (stack_id, sid) in first}}
        for stack_id, manifest in stacks
    ]


def _party_counts(db: Session, user_id: int) -> tuple[int, int]:
    hosted = set(db.scalars(select(Party.id).where(Party.host_user_id == user_id)).all())
    joined = set(
        db.scalars(
            select(PartyMember.party_id).where(
                PartyMember.user_id == user_id,
                PartyMember.join_status.notin_(("pending", "denied")),
            )
        ).all()
    )
    joined |= hosted
    return len(joined), len(hosted)


def lifetime_stats(db: Session, user_id: int) -> dict:
    """Lifetime totals for one user. A member with no accepted party frames is all zeros."""
    manifests = _user_manifests(user_id)
    accepted = 0
    minutes = 0.0
    for manifest in manifests:
        for rec in (manifest.get("subs") or {}).values():
            if rec.get("status") != "accepted":
                continue
            accepted += 1
            minutes += minutes_of(rec)
    rows = standings(manifests)
    row = next((item for item in rows if item["member"] == str(user_id)), None)
    joined, hosted = _party_counts(db, user_id)
    if row is None:
        return {
            **EMPTY,
            "minutes": round(minutes, 4),
            "accepted_frames": accepted,
            "parties_joined": joined,
            "parties_hosted": hosted,
        }
    rated_minutes = float(row["minutes"] or 0.0)
    points_exact = float(row.get("points_exact") or 0.0)
    return {
        "points": int(row["points"] or 0),
        "avg_stars": round(points_exact / rated_minutes, 1) if rated_minutes else None,
        "minutes": round(minutes, 4),
        "rated_minutes": round(rated_minutes, 4),
        "accepted_frames": accepted,
        "parties_joined": joined,
        "parties_hosted": hosted,
    }


def public_profile(db: Session, user) -> dict:
    """Public member card: name, rig avatar, lifetime stats. No email or site coordinates."""
    from .rigs_routes import active_rigs, public_rig

    rig = active_rigs(db, [user.id]).get(user.id)
    return {
        "user": {"id": user.id, "display_name": user.display_name},
        "avatar": public_rig(rig) if rig is not None else None,
        "lifetime": lifetime_stats(db, user.id),
    }
