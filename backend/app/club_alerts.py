"""Join-request, club-night reminder, and stalled-rig push triggers."""

from __future__ import annotations

import time
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Party, PartyMember, PartyRsvp, User, utcnow
from .party_access import is_active_member
from .party_logic import engine_member_activity, party_name
from .push import notify_user
from .utc_time import as_utc

REMINDER_LEAD = timedelta(minutes=45)
REMINDER_GRACE = timedelta(minutes=10)
STALL_AFTER = timedelta(minutes=45)
STALL_STALE = timedelta(hours=4)


def _approvers(db: Session, party: Party) -> list[int]:
    ids = {party.host_user_id}
    if getattr(party, "cohost_can_approve", True) is not False:
        rows = db.scalars(select(PartyMember).where(
            PartyMember.party_id == party.id,
            PartyMember.left_at.is_(None),
            PartyMember.role == "co-host",
        )).all()
        for row in rows:
            if is_active_member(row):
                ids.add(row.user_id)
    return list(ids)


def notify_join_request(db: Session, party: Party, requester: User) -> int:
    """Tell the host (and approving co-hosts) that someone is waiting."""
    sent = 0
    title = "Join request waiting"
    body = f"{requester.display_name} asked to join {party_name(db, party)}."
    for user_id in _approvers(db, party):
        if user_id == requester.id:
            continue
        if notify_user(
            db, user_id, title=title, body=body, kind="join_request",
            data={"partyId": party.id, "kind": "join_request", "userId": requester.id},
            dedupe_key=f"join:{party.id}:{requester.id}",
        ):
            sent += 1
    db.commit()
    return sent


def _reminder_recipients(db: Session, party: Party) -> set[int]:
    ids = {party.host_user_id}
    for row in db.scalars(select(PartyMember).where(
        PartyMember.party_id == party.id, PartyMember.left_at.is_(None),
    )).all():
        if is_active_member(row):
            ids.add(row.user_id)
    for row in db.scalars(select(PartyRsvp).where(PartyRsvp.party_id == party.id)).all():
        ids.add(row.user_id)
    return ids


def dispatch_party_reminders(db: Session, now: datetime | None = None) -> int:
    now = as_utc(now or utcnow())
    sent = 0
    parties = db.scalars(select(Party).where(
        Party.status != "closed", Party.session_starts_at.is_not(None),
    )).all()
    for party in parties:
        start = as_utc(party.session_starts_at)
        if start is None:
            continue
        if now < start - REMINDER_LEAD or now > start + REMINDER_GRACE:
            continue
        name = party_name(db, party)
        title = "Club night starting"
        body = f"{name} starts soon. RSVP if you plan to image."
        key = f"remind:{party.id}:{start.isoformat()}"
        for user_id in _reminder_recipients(db, party):
            if notify_user(
                db, user_id, title=title, body=body, kind="party_reminder",
                data={"partyId": party.id, "kind": "party_reminder"},
                dedupe_key=key,
            ):
                sent += 1
    if sent:
        db.commit()
    return sent


def dispatch_stalled_rigs(
    db: Session,
    now: datetime | None = None,
    activity_for=None,
) -> int:
    """Alert a member (and the host) when a rig that was sending frames goes quiet."""
    now = as_utc(now or utcnow())
    lookup = activity_for or engine_member_activity
    sent = 0
    parties = db.scalars(select(Party).where(Party.status.in_(("live", "open")))).all()
    for party in parties:
        activity = lookup(party.id) or {}
        members = db.scalars(select(PartyMember).where(
            PartyMember.party_id == party.id, PartyMember.left_at.is_(None),
        )).all()
        name = party_name(db, party)
        for member in members:
            if not is_active_member(member):
                continue
            last = (activity.get(str(member.user_id)) or {}).get("last_sub_at")
            last = as_utc(last) if last is not None else None
            if last is None:
                continue
            age = now - last
            if age < STALL_AFTER or age > STALL_STALE:
                continue
            user = db.get(User, member.user_id)
            who = user.display_name if user else "A member"
            key = f"stall:{party.id}:{member.user_id}:{last.isoformat()}"
            title = "Rig stopped sending frames"
            body = f"{who}'s rig has not sent a frame to {name} for {int(age.total_seconds() // 60)} min."
            targets = {member.user_id, party.host_user_id}
            for user_id in targets:
                if notify_user(
                    db, user_id, title=title, body=body, kind="stalled_rig",
                    data={"partyId": party.id, "kind": "stalled_rig", "userId": member.user_id},
                    dedupe_key=key,
                ):
                    sent += 1
    if sent:
        db.commit()
    return sent


def dispatch_club_alerts(db: Session, now: datetime | None = None, activity_for=None) -> dict:
    reminders = dispatch_party_reminders(db, now=now)
    stalls = dispatch_stalled_rigs(db, now=now, activity_for=activity_for)
    return {"reminders": reminders, "stalls": stalls}


_last_sweep = 0.0


def maybe_dispatch_club_alerts(db: Session, interval_s: float = 60.0) -> dict | None:
    """Host processes may not run the worker. Listing parties still sweeps at most once a minute."""
    global _last_sweep
    now = time.time()
    if now - _last_sweep < interval_s:
        return None
    _last_sweep = now
    try:
        return dispatch_club_alerts(db)
    except Exception:
        return None
