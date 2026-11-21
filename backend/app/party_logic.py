"""Star Party votes, the live room, and routing a solved sub onto the winning field."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Nomination, Party, PartyMessage, PartyMute, PartyReport, Target, User, Vote, utcnow
from .pipeline.catalog import BRIGHT_OBJECTS
from .pipeline.grouping import angular_separation_deg
from .pipeline.naming import resolve_name
from .pipeline.visibility import visibility

MATCH_RADIUS_DEG = 0.7
SUGGESTED = ("M42", "M45", "M31", "M1")
RATE_LIMIT = 5
RATE_WINDOW_SEC = 20
_recent: dict[int, list[float]] = {}


def allow_chat(user_id: int, now: float | None = None) -> bool:
    stamp = now if now is not None else datetime.now(timezone.utc).timestamp()
    bucket = _recent.setdefault(user_id, [])
    bucket[:] = [item for item in bucket if stamp - item < RATE_WINDOW_SEC]
    if len(bucket) >= RATE_LIMIT:
        return False
    bucket.append(stamp)
    return True


def open_party(db: Session) -> Party | None:
    return db.scalar(select(Party).where(Party.status.in_(("voting", "live"))).order_by(Party.id.desc()))


def ensure_party(db: Session, host: User) -> Party:
    current = open_party(db)
    if current:
        maybe_close_voting(db, current)
        return current
    party = Party(
        host_user_id=host.id,
        status="voting",
        night_label=_night_label(),
        vote_closes_at=utcnow() + timedelta(hours=3),
    )
    db.add(party)
    db.flush()
    for name in SUGGESTED:
        found = next((row for row in BRIGHT_OBJECTS if row[0] == name), None)
        if not found:
            continue
        db.add(Nomination(party_id=party.id, user_id=None, name=f"{found[0]} · {found[1]}", ra=found[2], dec=found[3]))
    db.add(PartyMessage(party_id=party.id, user_id=None, kind="system", body="Voting is open. One vote each. The winner is tonight's field."))
    db.commit()
    db.refresh(party)
    return party


def _night_label() -> str:
    now = datetime.now(timezone.utc)
    return now.strftime("%A %d %B")


def maybe_close_voting(db: Session, party: Party) -> Party:
    if party.status == "voting" and party.vote_closes_at <= utcnow():
        close_voting(db, party)
    return party


def close_voting(db: Session, party: Party) -> Party:
    if party.status != "voting":
        return party
    nominations = db.scalars(select(Nomination).where(Nomination.party_id == party.id).order_by(Nomination.id)).all()
    if not nominations:
        raise ValueError("Nominate at least one target before closing the vote.")
    counts = dict(
        db.execute(
            select(Vote.nomination_id, func.count())
            .where(Vote.party_id == party.id)
            .group_by(Vote.nomination_id)
        ).all()
    )
    winner = max(nominations, key=lambda item: (counts.get(item.id, 0), -item.id))
    target = _target_for_nomination(db, winner)
    party.status = "live"
    party.winning_nomination_id = winner.id
    party.target_id = target.id
    db.add(
        PartyMessage(
            party_id=party.id,
            user_id=None,
            kind="system",
            body=f"Voting closed. Tonight is {winner.name}. Subs that plate-solve onto this field join the party master.",
        )
    )
    db.commit()
    db.refresh(party)
    return party


def end_party(db: Session, party: Party) -> Party:
    if party.status == "closed":
        return party
    if party.status == "voting":
        close_voting(db, party)
        db.refresh(party)
    party.status = "closed"
    party.closed_at = utcnow()
    db.add(PartyMessage(party_id=party.id, user_id=None, kind="system", body="The party is over. The master, the chat, and the credits stay here."))
    db.commit()
    db.refresh(party)
    return party


def _target_for_nomination(db: Session, nomination: Nomination) -> Target:
    best = None
    best_distance = MATCH_RADIUS_DEG
    for target in db.scalars(select(Target)).all():
        distance = angular_separation_deg(nomination.ra, nomination.dec, target.center_ra, target.center_dec)
        if distance < best_distance:
            best = target
            best_distance = distance
    if best:
        return best
    name, source = resolve_name(nomination.ra, nomination.dec, simbad=False)
    target = Target(
        name=name if source == "bundled catalog" else nomination.name,
        name_source=source,
        center_ra=nomination.ra,
        center_dec=nomination.dec,
        status="collecting",
    )
    db.add(target)
    db.flush()
    return target


def live_party_target(db: Session, ra: float, dec: float) -> Target | None:
    """The open party's field, when this solve lands on it."""
    party = db.scalar(select(Party).where(Party.status == "live").order_by(Party.id.desc()))
    if party is None or party.target_id is None:
        return None
    target = db.get(Target, party.target_id)
    if target is None:
        return None
    if angular_separation_deg(ra, dec, target.center_ra, target.center_dec) <= MATCH_RADIUS_DEG:
        return target
    return None


def note_master_updated(db: Session, target: Target) -> None:
    party = db.scalar(select(Party).where(Party.target_id == target.id, Party.status == "live"))
    if party is None:
        return
    minutes = target.total_exposure / 60.0
    db.add(
        PartyMessage(
            party_id=party.id,
            user_id=None,
            kind="system",
            body=f"Master updated · {target.accepted_count} subs · {minutes:.0f} min integration",
        )
    )


def nomination_payload(db: Session, party: Party, nomination: Nomination, viewer: User | None) -> dict:
    votes = db.scalar(select(func.count()).select_from(Vote).where(Vote.nomination_id == nomination.id)) or 0
    mine = None
    if viewer:
        mine = db.scalar(select(Vote.nomination_id).where(Vote.party_id == party.id, Vote.user_id == viewer.id))
    sky = None
    if viewer and viewer.latitude is not None and viewer.longitude is not None:
        sky = visibility(nomination.ra, nomination.dec, viewer.latitude, viewer.longitude)
    return {
        "id": nomination.id,
        "name": nomination.name,
        "ra": nomination.ra,
        "dec": nomination.dec,
        "votes": int(votes),
        "mine": mine == nomination.id,
        "suggested": nomination.user_id is None,
        "visibility": sky,
    }


def party_payload(db: Session, party: Party, viewer: User | None) -> dict:
    nominations = db.scalars(select(Nomination).where(Nomination.party_id == party.id).order_by(Nomination.id)).all()
    cards = [nomination_payload(db, party, item, viewer) for item in nominations]
    leading = max(cards, key=lambda card: card["votes"])["id"] if cards else None
    host = db.get(User, party.host_user_id)
    target = db.get(Target, party.target_id) if party.target_id else None
    return {
        "id": party.id,
        "status": party.status,
        "night_label": party.night_label,
        "vote_closes_at": party.vote_closes_at.isoformat(),
        "closed_at": party.closed_at.isoformat() if party.closed_at else None,
        "host": {"id": host.id, "display_name": host.display_name} if host else None,
        "is_host": bool(viewer and viewer.id == party.host_user_id),
        "nominations": cards,
        "leading_id": leading,
        "target_id": party.target_id,
        "viewer_location": (
            {"latitude": viewer.latitude, "longitude": viewer.longitude}
            if viewer and viewer.latitude is not None
            else None
        ),
        "stack": party_stack_summary(target, party.id),
    }


def party_stack_summary(target: Target | None, party_id: int) -> dict | None:
    """Use the shared target stack, unless it is still empty while phones are filling the party's engine stack."""
    shared = _stack_payload(target)
    if shared and shared.get("accepted_count"):
        return shared
    # Phones upload ASIAIR subs to the party's engine stack: show it (even while it is still empty,
    # so the app can say how many subs have arrived) whenever the shared target stack has nothing.
    return _engine_stack_payload(party_id) or shared


def _engine_stack_payload(party_id: int) -> dict | None:
    """The party's engine stack (where phones send ASIAIR subs): counts, and a live preview image that the
    engine re-renders after every accepted sub (the URL carries the stack version, so it refreshes)."""
    try:
        from .engine.session import StackSession
        from .engine_routes import _ID, live_preview_url, stacks_root

        root = stacks_root()
        if not root.exists():
            return None
        best = None
        for d in sorted(root.iterdir()):
            if not d.is_dir() or not _ID.match(d.name):
                continue
            try:
                st = StackSession(d).status()
            except Exception:
                continue
            if st.get("party_id") != party_id:
                continue
            counts = st.get("counts") or {}
            accepted = counts.get("accepted", 0)
            received = sum(v for k, v in counts.items() if k != "withdrawn")
            if best is None or accepted > best["accepted_count"]:
                version = st.get("version") or 0
                # The image URL carries the version that was actually RENDERED (written after preview.png), not
                # the stack version, which is bumped before the render finishes: never an old image under a new URL.
                try:
                    rendered = int(((StackSession(d).m.get("last_render") or {}).get("version")) or 0)
                except Exception:
                    rendered = 0
                has_preview = (d / "outputs" / "preview.png").exists() and accepted > 0 and rendered > 0
                calib = _calibration_counts(d)
                best = {
                    "name": st["name"],
                    "engine_stack_id": st["id"],
                    "accepted_count": accepted,
                    "received_count": received,
                    "rejected_count": counts.get("rejected", 0) + counts.get("failed", 0),
                    "calibration_frames": calib,
                    "total_exposure": float(sum(c["exposure_s"] for c in st.get("contributions") or [])),
                    "stack_version": version,
                    "status": "stacking" if accepted else ("processing" if received else "waiting"),
                    "preview_url": live_preview_url(st["id"], rendered) if has_preview else None,
                    "preview_version": rendered if has_preview else None,
                    "before_url": None,
                    "master_url": None,
                }
        return best
    except Exception:
        return None


def _calibration_counts(stack_dir) -> dict:
    """Calibration frames received for this stack, by type (all members)."""
    import json as _json
    out: dict[str, int] = {}
    for f in stack_dir.glob("calib/*/*/raw/frames.json"):
        try:
            for fr in _json.loads(f.read_text()):
                out[fr["kind"]] = out.get(fr["kind"], 0) + 1
        except Exception:
            continue
    return out


def _stack_payload(target: Target | None) -> dict | None:
    if target is None:
        return None
    version = target.stack_version or 0
    return {
        "name": target.name,
        "accepted_count": target.accepted_count,
        "total_exposure": target.total_exposure,
        "stack_version": version,
        "status": target.status,
        "preview_url": f"/api/targets/{target.id}/preview.png?version={version}" if version else None,
        "before_url": f"/api/targets/{target.id}/preview.png?version={version - 1}" if version > 1 else None,
        "master_url": f"/api/targets/{target.id}/master.fits" if target.master_key else None,
    }


def message_payload(db: Session, message: PartyMessage) -> dict:
    author = db.get(User, message.user_id) if message.user_id else None
    reports = db.scalar(select(func.count()).select_from(PartyReport).where(PartyReport.message_id == message.id)) or 0
    return {
        "id": message.id,
        "party_id": message.party_id,
        "kind": message.kind,
        "body": "" if message.deleted_at else message.body,
        "deleted": message.deleted_at is not None,
        "display_name": author.display_name if author else "Star Party",
        "user_id": message.user_id,
        "created_at": message.created_at.isoformat(),
        "reports": int(reports),
    }


def leaderboard(db: Session, party: Party) -> list[dict]:
    if not party.target_id:
        return []
    from .serialize import contributors

    rows = contributors(db, party.target_id)
    rows.sort(key=lambda row: row["exposure_s"], reverse=True)
    return [
        {"display_name": row["display_name"], "minutes": round(row["exposure_s"] / 60.0, 1), "sub_count": row["sub_count"]}
        for row in rows
    ]


def is_muted(db: Session, party_id: int, user_id: int) -> bool:
    return db.scalar(select(PartyMute).where(PartyMute.party_id == party_id, PartyMute.user_id == user_id)) is not None


# ---------------------------------------------------------------- membership
SUBS_KEPT = "kept"
SUBS_WITHDRAWN = "withdrawn"


def join_party(db: Session, party: Party, user: User) -> "PartyMember":
    from .models import PartyMember

    member = db.scalar(select(PartyMember).where(PartyMember.party_id == party.id, PartyMember.user_id == user.id))
    if member is None:
        member = PartyMember(party_id=party.id, user_id=user.id)
        db.add(member)
    else:
        # Rejoining does not bring withdrawn subs back; it only lets new subs in.
        member.left_at = None
        member.subs_on_leave = None
    db.commit()
    db.refresh(member)
    return member


def _party_subs(db: Session, party: Party, user_id: int):
    from .models import Sub

    if not party.target_id:
        return []
    query = select(Sub).where(Sub.user_id == user_id, Sub.target_id == party.target_id, Sub.status == "accepted",
                              Sub.created_at >= party.created_at)
    if party.closed_at is not None:
        query = query.where(Sub.created_at <= party.closed_at)
    return db.scalars(query).all()


def leave_party(db: Session, party: Party, user: User, remove_subs: bool = False) -> dict:
    """Leave a party. Default (Justin, Nov 14 2026): subs STAY in the shared stack.

    With ``remove_subs=True`` the member's subs from this party are marked
    ``withdrawn`` (the stacker only integrates ``accepted``) and a restack is queued.
    """
    from .models import PartyMember

    member = db.scalar(select(PartyMember).where(PartyMember.party_id == party.id, PartyMember.user_id == user.id))
    if member is None:
        member = PartyMember(party_id=party.id, user_id=user.id)
        db.add(member)
    member.left_at = utcnow()
    member.subs_on_leave = SUBS_WITHDRAWN if remove_subs else SUBS_KEPT
    withdrawn = 0
    if remove_subs:
        for sub in _party_subs(db, party, user.id):
            sub.status = "withdrawn"
            sub.reject_reason = "pulled out by its owner when leaving the party"
            withdrawn += 1
        member.withdrawn_count = (member.withdrawn_count or 0) + withdrawn
        if withdrawn and party.target_id:
            from .processing import enqueue

            enqueue(db, "stack", target_id=party.target_id)
    kept = 0 if remove_subs else len(_party_subs(db, party, user.id))
    text = (
        f"{user.display_name} left the party and took {withdrawn} sub(s) out of the stack."
        if remove_subs
        else f"{user.display_name} left the party. Their subs stay in the stack."
    )
    db.add(PartyMessage(party_id=party.id, user_id=None, kind="system", body=text))
    db.commit()
    return {"subs_on_leave": member.subs_on_leave, "withdrawn": withdrawn, "kept": kept,
            "left_at": member.left_at.isoformat()}


CHAT_MAX_LEN = 500


def party_member(db: Session, party: Party, user: User | None):
    """The user's active membership row, or None. The host always counts as a member."""
    from .models import PartyMember

    if user is None:
        return None
    member = db.scalar(select(PartyMember).where(PartyMember.party_id == party.id, PartyMember.user_id == user.id))
    if member is not None and member.left_at is None:
        return member
    if user.id == party.host_user_id:
        if member is None:
            member = PartyMember(party_id=party.id, user_id=user.id)
            db.add(member)
        else:
            member.left_at = None
        db.commit()
        db.refresh(member)
        return member
    return None


def chat_unread(db: Session, party: Party, member) -> int:
    q = select(func.count()).select_from(PartyMessage).where(
        PartyMessage.party_id == party.id,
        PartyMessage.kind == "chat",
        PartyMessage.deleted_at.is_(None),
        PartyMessage.user_id != member.user_id,
    )
    if member.last_read_message_id:
        q = q.where(PartyMessage.id > member.last_read_message_id)
    return int(db.scalar(q) or 0)
