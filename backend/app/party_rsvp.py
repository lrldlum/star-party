"""RSVP ahead of a scheduled club night. RSVP does not join the party."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Party, PartyRsvp, User, utcnow
from .party_access import listed


def rsvp_count(db: Session, party_id: int) -> int:
    return int(db.scalar(select(func.count()).select_from(PartyRsvp).where(PartyRsvp.party_id == party_id)) or 0)


def my_rsvp(db: Session, party_id: int, viewer: User | None) -> bool:
    if viewer is None:
        return False
    return db.scalar(select(PartyRsvp.id).where(
        PartyRsvp.party_id == party_id, PartyRsvp.user_id == viewer.id,
    )) is not None


def rsvp_payload(db: Session, party: Party, viewer: User | None) -> dict:
    return {"rsvp_count": rsvp_count(db, party.id), "my_rsvp": my_rsvp(db, party.id, viewer)}


def can_rsvp(db: Session, party: Party, viewer: User) -> bool:
    if party.status == "closed":
        return False
    from .models import PartyMember
    from .party_access import is_active_member

    if party.host_user_id == viewer.id:
        return True
    row = db.scalar(select(PartyMember).where(
        PartyMember.party_id == party.id, PartyMember.user_id == viewer.id,
    ))
    if is_active_member(row) or (row is not None and (row.join_status or "") == "pending"):
        return True
    vis = getattr(party, "visibility", None) or "public"
    if vis == "unlisted":
        return True
    member_ids = {party.id} if is_active_member(row) else set()
    return listed(party, viewer, member_ids)


def set_rsvp(db: Session, party: Party, viewer: User, going: bool | None = None) -> dict:
    if party.status == "closed":
        raise ValueError("This party is over.")
    if not can_rsvp(db, party, viewer):
        raise PermissionError("You cannot RSVP to this party.")
    existing = db.scalar(select(PartyRsvp).where(
        PartyRsvp.party_id == party.id, PartyRsvp.user_id == viewer.id,
    ))
    want = (not bool(existing)) if going is None else bool(going)
    if want and existing is None:
        db.add(PartyRsvp(party_id=party.id, user_id=viewer.id, created_at=utcnow()))
    elif not want and existing is not None:
        db.delete(existing)
    db.commit()
    return {
        "party_id": party.id,
        "going": want,
        "rsvp_count": rsvp_count(db, party.id),
        "my_rsvp": want,
    }
