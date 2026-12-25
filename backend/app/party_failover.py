"""Primary-host heartbeat, co-host presence, and offline failover.

A party host names one or more co-hosts. While the party is live the host
stamps a heartbeat. If that heartbeat is older than the timeout, a co-host
who is still present can take over (automatically, or by asking). Takeover
is idempotent. When the primary host reconnects they reclaim with handback.
Members stay in the party; stacked frames stay stacked.
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Party, PartyMember, PartyMessage, User, utcnow
from .party_access import effective_role, is_active_member
from .utc_time import as_utc

DEFAULT_TIMEOUT_S = 45
MIN_TIMEOUT_S = 5
MAX_TIMEOUT_S = 3600
OPEN = ("voting", "live", "open")
FAILOVER_BANNER = "Primary host offline — Co-host took over"

_sweep_started = False


def heartbeat_timeout_s(party: Party | None = None) -> int:
    raw = None
    if party is not None:
        raw = getattr(party, "heartbeat_timeout_s", None)
    if raw is None:
        raw = os.environ.get("HOST_HEARTBEAT_TIMEOUT_S", str(DEFAULT_TIMEOUT_S))
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = DEFAULT_TIMEOUT_S
    return max(MIN_TIMEOUT_S, min(value, MAX_TIMEOUT_S))


def _now(now: datetime | None) -> datetime:
    return as_utc(now) or utcnow()


def host_online(party: Party, now: datetime | None = None) -> bool:
    """True while the primary host has checked in, or has never been asked to.

    Parties that have not sent a heartbeat yet stay online so a deploy does
    not fail over every existing night.
    """
    stamp = as_utc(getattr(party, "host_heartbeat_at", None))
    if stamp is None:
        return True
    age = _now(now) - stamp
    return age <= timedelta(seconds=heartbeat_timeout_s(party))


def failover_active(party: Party) -> bool:
    acting = getattr(party, "acting_host_user_id", None)
    return acting is not None and int(acting) != int(party.host_user_id)


def is_acting_host(party: Party, user_id: int | None) -> bool:
    if user_id is None:
        return False
    if failover_active(party):
        return int(user_id) == int(party.acting_host_user_id)
    return int(user_id) == int(party.host_user_id)


def operating_role(party: Party, member: PartyMember | None, user_id: int | None = None) -> str:
    """Role used for rights. An acting co-host runs the party as host."""
    uid = user_id if user_id is not None else (member.user_id if member is not None else None)
    if uid is not None and is_acting_host(party, uid) and failover_active(party):
        return "host"
    return effective_role(party, member, uid)


def _member(db: Session, party: Party, user_id: int) -> PartyMember | None:
    return db.scalar(select(PartyMember).where(
        PartyMember.party_id == party.id, PartyMember.user_id == user_id))


def stamp_heartbeat(db: Session, party: Party, user: User, now: datetime | None = None) -> dict:
    """Record that this operator is present. Host heartbeat also refreshes the replica."""
    from .party_replica import write_replica

    now = _now(now)
    member = _member(db, party, user.id)
    if user.id != party.host_user_id and not is_active_member(member):
        raise PermissionError("Join the party to send a heartbeat.")
    role = effective_role(party, member, user.id)
    if member is not None:
        member.last_heartbeat_at = now
    if user.id == party.host_user_id:
        party.host_heartbeat_at = now
        if not failover_active(party):
            party.acting_host_user_id = None
    elif failover_active(party) and user.id == party.acting_host_user_id:
        party.host_heartbeat_at = party.host_heartbeat_at  # primary stays stale until they return
    if role in {"host", "co-host"} or is_acting_host(party, user.id):
        try:
            write_replica(db, party)
        except Exception:
            pass
    db.commit()
    db.refresh(party)
    return failover_payload(db, party, user, now)


def _cohost_candidates(db: Session, party: Party, now: datetime) -> list[PartyMember]:
    timeout = timedelta(seconds=heartbeat_timeout_s(party))
    rows = db.scalars(select(PartyMember).where(
        PartyMember.party_id == party.id,
        PartyMember.left_at.is_(None),
    )).all()
    ready: list[PartyMember] = []
    for member in rows:
        if not is_active_member(member):
            continue
        if effective_role(party, member, member.user_id) != "co-host":
            continue
        seen = as_utc(member.last_heartbeat_at)
        if seen is None:
            # A co-host who has not heartbeated can still take over: they were named for this.
            ready.append(member)
            continue
        if now - seen <= timeout * 3:
            ready.append(member)
    ready.sort(key=lambda row: (
        -(as_utc(row.last_heartbeat_at).timestamp() if row.last_heartbeat_at else 0),
        row.joined_at.timestamp() if row.joined_at else 0,
        row.id,
    ))
    return ready


def promote_takeover(db: Session, party: Party, actor: User | None, *, reason: str,
                     now: datetime | None = None, cohost_id: int | None = None) -> dict:
    """Give a co-host acting-host control. Second call is a no-op."""
    now = _now(now)
    if party.status not in OPEN and party.status != "open":
        raise ValueError("This party is over.")
    target_id = cohost_id
    if actor is not None and target_id is None:
        target_id = actor.id
    if actor is not None and actor.id != party.host_user_id:
        actor_member = _member(db, party, actor.id)
        if effective_role(party, actor_member, actor.id) != "co-host":
            raise PermissionError("Only a co-host can take over.")
    if failover_active(party):
        current = party.acting_host_user_id
        if cohost_id is None or int(cohost_id) == int(current) or (actor is not None and actor.id == current):
            viewer = actor
            return {**failover_payload(db, party, viewer, now), "idempotent": True}
        raise ValueError("A co-host already took over. The primary host hands back first.")
    if host_online(party, now) and reason != "manual-force":
        raise ValueError("The primary host is still online.")
    if target_id is None:
        candidates = _cohost_candidates(db, party, now)
        if not candidates:
            raise ValueError("No co-host is available to take over.")
        target_id = candidates[0].user_id
    member = _member(db, party, int(target_id))
    if member is None or not is_active_member(member):
        raise ValueError("That co-host is not in the party.")
    if effective_role(party, member, member.user_id) != "co-host":
        raise PermissionError("Only a co-host can take over.")
    if actor is not None and actor.id not in {party.host_user_id, member.user_id}:
        raise PermissionError("Only the host or that co-host can start a takeover.")
    party.acting_host_user_id = member.user_id
    party.failover_at = now
    party.failover_reason = "timeout" if reason == "timeout" else "manual"
    from .party_replica import write_replica

    try:
        write_replica(db, party)
    except Exception:
        pass
    who = db.get(User, member.user_id)
    name = who.display_name if who is not None else "A co-host"
    db.add(PartyMessage(
        party_id=party.id, user_id=None, kind="system",
        body=f"{FAILOVER_BANNER}. {name} is running the stack. Members stay in the party.",
    ))
    db.commit()
    db.refresh(party)
    return {**failover_payload(db, party, actor, now), "idempotent": False}


def handback(db: Session, party: Party, host: User, now: datetime | None = None) -> dict:
    """Primary host reclaims after reconnect. Idempotent if they already hold the party."""
    now = _now(now)
    if host.id != party.host_user_id:
        raise PermissionError("Only the primary host can reclaim the party.")
    party.host_heartbeat_at = now
    member = _member(db, party, host.id)
    if member is not None:
        member.last_heartbeat_at = now
    if not failover_active(party):
        db.commit()
        db.refresh(party)
        return {**failover_payload(db, party, host, now), "idempotent": True}
    previous = party.acting_host_user_id
    party.acting_host_user_id = None
    party.failover_at = None
    party.failover_reason = None
    from .party_replica import write_replica

    try:
        write_replica(db, party)
    except Exception:
        pass
    db.add(PartyMessage(
        party_id=party.id, user_id=None, kind="system",
        body=f"{host.display_name} is back and running the party again.",
    ))
    db.commit()
    db.refresh(party)
    payload = failover_payload(db, party, host, now)
    payload["idempotent"] = False
    payload["previous_acting_host_id"] = previous
    return payload


def maybe_failover(db: Session, party: Party, now: datetime | None = None) -> dict | None:
    """Automatic takeover when the primary heartbeat is past the timeout."""
    now = _now(now)
    if party.status not in OPEN:
        return None
    if failover_active(party) or host_online(party, now):
        return None
    if getattr(party, "host_heartbeat_at", None) is None:
        return None
    try:
        return promote_takeover(db, party, None, reason="timeout", now=now)
    except (ValueError, PermissionError):
        return None


def sweep_failovers(db: Session, now: datetime | None = None) -> list[int]:
    now = _now(now)
    changed: list[int] = []
    rows = db.scalars(select(Party).where(Party.status.in_(OPEN))).all()
    for party in rows:
        result = maybe_failover(db, party, now)
        if result and not result.get("idempotent"):
            changed.append(party.id)
    return changed


def start_failover_sweep() -> None:
    """Background takeover. Tests set PARTY_FAILOVER_SWEEP=0 and call sweep_failovers."""
    global _sweep_started
    if _sweep_started or os.environ.get("PARTY_FAILOVER_SWEEP", "1") != "1":
        return
    _sweep_started = True
    interval = 10.0
    try:
        interval = max(2.0, float(os.environ.get("PARTY_FAILOVER_SWEEP_S", "10")))
    except ValueError:
        interval = 10.0

    def loop() -> None:
        import time
        while True:
            time.sleep(interval)
            try:
                from .db import session
                with session() as db:
                    sweep_failovers(db)
            except Exception:
                continue

    threading.Thread(target=loop, name="party-failover-sweep", daemon=True).start()


def failover_payload(db: Session, party: Party, viewer: User | None, now: datetime | None = None) -> dict:
    now = _now(now)
    acting_id = getattr(party, "acting_host_user_id", None) if failover_active(party) else party.host_user_id
    acting = db.get(User, acting_id) if acting_id else None
    timeout = heartbeat_timeout_s(party)
    stamp = as_utc(getattr(party, "host_heartbeat_at", None))
    age = None if stamp is None else max(0.0, (now - stamp).total_seconds())
    active = failover_active(party)
    viewer_id = viewer.id if viewer is not None else None
    return {
        "timeout_s": timeout,
        "host_online": host_online(party, now),
        "host_heartbeat_at": stamp.isoformat() if stamp else None,
        "heartbeat_age_s": age,
        "active": active,
        "reason": getattr(party, "failover_reason", None) if active else None,
        "at": as_utc(party.failover_at).isoformat() if active and party.failover_at else None,
        "acting_host": {"id": acting.id, "display_name": acting.display_name} if acting else None,
        "primary_host_id": party.host_user_id,
        "banner": FAILOVER_BANNER if active else None,
        "replica_revision": int(getattr(party, "replica_revision", 0) or 0),
        "you_are_acting_host": bool(viewer_id is not None and is_acting_host(party, viewer_id)),
        "you_can_take_over": bool(
            viewer_id is not None
            and not active
            and not host_online(party, now)
            and effective_role(party, _member(db, party, viewer_id), viewer_id) == "co-host"
        ),
        "you_can_handback": bool(viewer_id == party.host_user_id and active),
        "rejoin_required": False,
    }
