"""Star Party votes, the live room, and routing a solved sub onto the winning field."""

from __future__ import annotations

from .engine.atomic_io import read_json_retry

import json
import os
import threading
import uuid

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import party_end_cache
from .models import Nomination, Notification, Party, PartyMember, PartyMessage, PartyMute, PartyReport, Target, User, Vote, utcnow
from .pipeline.catalog import BRIGHT_OBJECTS
from .pipeline.grouping import angular_separation_deg
from .pipeline.naming import resolve_name
from .pipeline.visibility import visibility


def _publish_deferred_masters(party_id: int) -> None:
    """The full master, PNG and TIFF are written when the night ends, not after every sub."""
    try:
        from .engine.live_accumulator import publish_deferred_masters

        publish_deferred_masters(party_id)
    except Exception:
        pass


MATCH_RADIUS_DEG = 0.7
SUGGESTED = ("M42", "M45", "M31", "M1")
RATE_LIMIT = 5
RATE_WINDOW_SEC = 20
_recent: dict[int, list[float]] = {}
CLOSED_PARTY = "This party is over."


def party_blocks_new_stack(party_id) -> str | None:
    """A closed party does not get a new stack. None means create is allowed.

    A missing party (legacy stacks, and tests that never wrote a row) is allowed.
    A database that cannot be read is left alone so stack create without a party
    database keeps working.
    """
    if party_id is None:
        return None
    try:
        pid = int(party_id)
    except (TypeError, ValueError):
        return None
    try:
        from .db import session

        with session() as db:
            party = db.get(Party, pid)
            if party is not None and party.status == "closed":
                return CLOSED_PARTY
    except Exception:
        return None
    return None


_ensure_locks_guard = threading.Lock()
_ensure_locks: dict[int, threading.Lock] = {}
_LIVE_STACK_STATUSES = ("live", "open")


def _party_ensure_lock(party_id: int) -> threading.Lock:
    with _ensure_locks_guard:
        lock = _ensure_locks.get(party_id)
        if lock is None:
            lock = threading.Lock()
            _ensure_locks[party_id] = lock
        return lock


def find_party_stack_id(party_id: int) -> str | None:
    """The active engine stack for this party, preferring the one with the most accepted lights."""
    try:
        pid = int(party_id)
    except (TypeError, ValueError):
        return None
    try:
        from .engine.session import StackSession
        from .engine_routes import _ID, stacks_root

        root = stacks_root()
        if not root.is_dir():
            return None
        best_id = None
        best_accepted = -1
        for directory in sorted(root.iterdir()):
            if not directory.is_dir() or not _ID.match(directory.name):
                continue
            manifest = directory / "manifest.json"
            if not manifest.is_file():
                continue
            try:
                data = read_json_retry(manifest)
            except (OSError, ValueError):
                continue
            try:
                same = int(data.get("party_id")) == pid
            except (TypeError, ValueError):
                same = False
            if not same:
                continue
            accepted = 0
            try:
                accepted = len(StackSession(directory).accepted_ids())
            except Exception:
                subs = data.get("subs") or {}
                accepted = sum(1 for row in subs.values() if isinstance(row, dict) and row.get("status") == "accepted")
            stack_id = str(data.get("id") or directory.name)
            if accepted > best_accepted:
                best_id = stack_id
                best_accepted = accepted
        return best_id
    except Exception:
        return None


def _join_host_on_stack(db: Session, party: Party, stack_id: str) -> None:
    from .engine.session import StackSession
    from .engine_routes import stacks_root

    host_id = getattr(party, "host_user_id", None)
    host = db.get(User, host_id) if host_id is not None else None
    if host is None:
        return
    root = stacks_root() / str(stack_id)
    if not (root / "manifest.json").is_file():
        return
    StackSession(root).join(str(host.id), host.display_name, host=True)


def ensure_live_party_stack(db: Session, party: Party) -> str | None:
    """Create the party's engine stack when it goes live. Repeated calls reuse the same stack.

    Voting parties wait until a target is chosen. Closed parties keep the stack they already have
    and do not get a new one. Safe across restarts, reconnects, and a second Go Live.
    """
    if party is None:
        return None
    try:
        party_id = int(party.id)
    except (TypeError, ValueError, AttributeError):
        return None
    status = getattr(party, "status", None)
    if status == "closed":
        return find_party_stack_id(party_id)
    if status not in _LIVE_STACK_STATUSES:
        return None
    with _party_ensure_lock(party_id):
        existing = find_party_stack_id(party_id)
        if existing:
            try:
                _join_host_on_stack(db, party, existing)
            except Exception:
                pass
            return existing
        from .engine.session import SessionError, StackSession
        from .engine_routes import stacks_root

        root = stacks_root()
        root.mkdir(parents=True, exist_ok=True)
        stack_id = uuid.uuid4().hex[:12]
        name = (getattr(party, "name", None) or getattr(party, "target_label", None) or "Star Party stack")[:80]
        try:
            session = StackSession.create(
                root / stack_id,
                name=name,
                session_id=stack_id,
                party_id=party_id,
                live={"defer_full_outputs": True},
            )
        except SessionError:
            return find_party_stack_id(party_id)
        host_id = getattr(party, "host_user_id", None)
        host = db.get(User, host_id) if host_id is not None else None
        if host is not None:
            session.join(str(host.id), host.display_name, host=True)
        stamp_party_stacks(party_id)
        return stack_id


def allow_chat(user_id: int, now: float | None = None) -> bool:
    stamp = now if now is not None else datetime.now(timezone.utc).timestamp()
    bucket = _recent.setdefault(user_id, [])
    bucket[:] = [item for item in bucket if stamp - item < RATE_WINDOW_SEC]
    if len(bucket) >= RATE_LIMIT:
        return False
    bucket.append(stamp)
    return True


OPEN = ("voting", "live")


def open_party(db: Session) -> Party | None:
    """The newest open party (any host). Several can be open at once since Nov 21 2026."""
    return db.scalar(select(Party).where(Party.status.in_(OPEN)).order_by(Party.id.desc()))


def open_parties(db: Session) -> list[Party]:
    return list(db.scalars(select(Party).where(Party.status.in_(OPEN)).order_by(Party.id.desc())).all())


def current_party_for(db: Session, viewer: User | None) -> Party | None:
    """What old builds call "the" party: the viewer's most recently joined open party, else the newest open one."""
    from .models import PartyMember

    if viewer is not None:
        mine = db.scalar(
            select(Party)
            .join(PartyMember, PartyMember.party_id == Party.id)
            .where(PartyMember.user_id == viewer.id, PartyMember.left_at.is_(None), Party.status.in_(OPEN))
            .order_by(PartyMember.joined_at.desc(), Party.id.desc())
        )
        if mine is not None:
            return mine
        hosted = db.scalar(select(Party).where(Party.host_user_id == viewer.id, Party.status.in_(OPEN))
                           .order_by(Party.id.desc()))
        if hosted is not None:
            return hosted
    return open_party(db)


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
    _seed_suggestions(db, party)
    db.add(PartyMessage(party_id=party.id, user_id=None, kind="system", body="Voting is open. One vote each. The winner is tonight's field."))
    db.commit()
    db.refresh(party)
    return party


def _seed_suggestions(db: Session, party: Party, extra: dict | None = None) -> None:
    names = []
    if extra:
        db.add(Nomination(party_id=party.id, user_id=party.host_user_id, name=extra["name"][:120],
                          ra=extra["ra"], dec=extra["dec"]))
        names.append(extra)
    for name in SUGGESTED:
        found = next((row for row in BRIGHT_OBJECTS if row[0] == name), None)
        if not found:
            continue
        if any(angular_separation_deg(found[2], found[3], e["ra"], e["dec"]) < 0.3 for e in names):
            continue
        db.add(Nomination(party_id=party.id, user_id=None, name=f"{found[0]} · {found[1]}", ra=found[2], dec=found[3]))


def resolve_target_spec(name: str | None, ra: float | None, dec: float | None) -> dict:
    """{name, ra, dec} from a catalog name ("M45", "NGC 7000", "Pleiades") or a manual RA/Dec. ValueError if neither."""
    from .pipeline import targets

    label = (name or "").strip()
    if ra is not None and dec is not None:
        ra, dec = float(ra), float(dec)
        if not (0 <= ra < 360 and -90 <= dec <= 90):
            raise ValueError("RA must be 0–360° and Dec −90–90°.")
        if not label:
            found, source = resolve_name(ra, dec, simbad=False)
            label = found if source == "bundled catalog" else f"RA {ra:.3f} Dec {dec:+.3f}"
        return {"name": label[:160], "ra": ra, "dec": dec}
    if not label:
        raise ValueError("Pick a target: a catalog name like M45 or NGC 7000, or an RA and Dec.")
    card = targets.resolve(label)
    if card is None:
        raise ValueError(f"No catalog object called \"{label}\". Try M31, NGC 7000, IC 434, Pleiades, or type RA and Dec.")
    return {"name": card["name"][:160], "ra": float(card["ra"]), "dec": float(card["dec"])}


def target_guard_for(party_id: int) -> dict | None:
    """The party's target and match radius, for the stack that will accept lights."""
    from .db import session as open_session
    from .models import Target
    from .pipeline.target_match import radius_for_fov

    db = open_session()
    try:
        party = db.get(Party, int(party_id))
        if party is None:
            return None
        ra = dec = None
        name = party.target_label
        if party.target_id:
            target = db.get(Target, party.target_id)
            if target is not None:
                ra, dec = target.center_ra, target.center_dec
                name = name or target.name
        if ra is None and name:
            from .pipeline import targets

            card = targets.resolve(str(name).split("·")[0])
            if card is None:
                card = targets.resolve(name)
            if card:
                ra, dec = card["ra"], card["dec"]
                name = card["name"]
        if ra is None:
            return None
        if party.target_match_radius_deg:
            radius = float(party.target_match_radius_deg)
            default = party.reference_fov_width is None
        else:
            radius, default = radius_for_fov(party.reference_fov_width, party.reference_fov_height)
        return {
            "name": (name or "the party target")[:160],
            "ra": float(ra), "dec": float(dec), "radius_deg": round(radius, 4),
            "default_radius": bool(default),
        }
    finally:
        db.close()


def stamp_party_stacks(party_id: int) -> None:
    """Write the target guard onto every live stack for this party. Missing stacks are left alone."""
    try:
        guard = target_guard_for(party_id)
        if not guard:
            return
        from .engine.session import StackSession
        from .engine_routes import _ID, stacks_root

        root = stacks_root()
        if not root.exists():
            return
        for directory in root.iterdir():
            if not directory.is_dir() or not _ID.match(directory.name):
                continue
            try:
                stack = StackSession(directory)
            except Exception:
                continue
            if stack.m.get("party_id") != party_id:
                continue
            with stack._locked():
                stack.m["target_guard"] = guard
    except Exception:
        return


def create_party(db: Session, host: User, target: dict | None = None, voting: bool = False,
                 vote_hours: float = 3.0, name: str | None = None, tz_offset_min: int | None = None,
                 access: dict | None = None, discovery_radius_miles: int | None = None,
                 reference_fov: tuple[float, float] | None = None, host_mode: str | None = None) -> Party:
    """A new party, alongside any others. With a target and no vote it goes live on that field at once;
    otherwise it opens a vote (the host's pick, if any, is on the ballot with the usual suggestions)."""
    from .models import PartyMember

    from .pipeline.target_match import radius_for_fov

    fov_w = reference_fov[0] if reference_fov else None
    fov_h = reference_fov[1] if reference_fov else None
    match_radius, _default_radius = radius_for_fov(fov_w, fov_h)
    party = Party(host_user_id=host.id, status="voting", night_label=_night_label(),
                  vote_closes_at=utcnow() + timedelta(hours=max(0.25, min(vote_hours, 24.0))),
                  discovery_radius_miles=discovery_radius_miles,
                  reference_fov_width=fov_w, reference_fov_height=fov_h,
                  target_match_radius_deg=match_radius)
    db.add(party)
    db.flush()
    db.add(PartyMember(party_id=party.id, user_id=host.id, role="host", join_status="active"))
    if access:
        from .party_access import apply_access

        apply_access(party, access, locked=False)
    from .host_hardware import clamp_max_rigs

    party.max_rigs = clamp_max_rigs(getattr(party, "max_rigs", None))
    from .mobile_host import HOST_MODE_MOBILE_2P, apply_mobile_2p, normalize_host_mode

    mode = normalize_host_mode(host_mode)
    party.host_mode = mode
    if mode == HOST_MODE_MOBILE_2P:
        apply_mobile_2p(party)
    if target and not voting:
        record = target_for_field(db, target["name"], target["ra"], target["dec"])
        party.status = "live"
        party.target_id = record.id
        party.target_label = target["name"]
        party.vote_closes_at = utcnow()
        db.add(PartyMessage(party_id=party.id, user_id=None, kind="system",
                            body=f"{host.display_name} started a party on {target['name']}. "
                                 "Subs uploaded here stack into this party's master."))
        from .party_access import write_framing

        write_framing(db, party, host, {
            "ra": target["ra"], "dec": target["dec"], "reference_field": target["name"],
            "rotation_deg": 0, "filters": [],
        }, announce=True)
    else:
        _seed_suggestions(db, party, target)
        db.add(PartyMessage(party_id=party.id, user_id=None, kind="system",
                            body="Voting is open. One vote each. The winner is tonight's field."))
    party.name = clean_party_name(name) or default_party_name(db, party, tz_offset_min)
    _claim_feed_if_clear(db, party)
    db.commit()
    db.refresh(party)
    stamp_party_stacks(party.id)
    if party.status in _LIVE_STACK_STATUSES:
        ensure_live_party_stack(db, party)
        notify_party_live(party.id)
    return party


def change_target(db: Session, party: Party, user: User, target: dict) -> dict:
    """Host only (checked by the route). Points the party at a new field.

    Safest handling of subs already in (documented in docs/STAR_PARTY.md): nothing is moved or deleted. The
    party's existing engine stack(s) were aligned on the old field, so they are retired from the party
    (``party_id`` → ``retired_party_id``) with their subs, master and credits intact and still downloadable by
    party members; a fresh stack is opened on the new field. Legacy plate-solved subs stay on
    their old Target row.
    """
    if party.status == "closed":
        raise ValueError("This party is over; start a new one instead.")
    old_label = party_target_label(db, party)
    record = target_for_field(db, target["name"], target["ra"], target["dec"])
    same_field = False
    if party.target_id:
        old = db.get(Target, party.target_id)
        same_field = bool(old and angular_separation_deg(old.center_ra, old.center_dec, target["ra"], target["dec"])
                          <= MATCH_RADIUS_DEG)
    retired = [] if same_field else retire_engine_stacks(party.id, old_label, target["name"])
    was_voting = party.status == "voting"
    party.status = "live"
    party.target_id = record.id
    party.target_label = target["name"]
    if was_voting:
        party.vote_closes_at = utcnow()
    kept = sum(item["accepted"] for item in retired)
    note = f"{user.display_name} changed the target"
    note += f" from {old_label} to {target['name']}." if old_label else f" to {target['name']}."
    if kept:
        note += (f" The {kept} sub(s) already stacked on {old_label} are kept in their own stack (still downloadable);"
                 " new subs start a fresh stack on the new field.")
    elif was_voting:
        note += " Voting is closed."
    from .party_access import write_framing

    write_framing(db, party, user, {
        "ra": target["ra"], "dec": target["dec"], "reference_field": target["name"],
        "rotation_deg": 0, "filters": [],
    }, announce=False)
    note += " Suggested framing was updated (not a command). The ASIAIR stays read-only."
    db.add(PartyMessage(party_id=party.id, user_id=None, kind="system", body=note))
    note_activity(party)
    db.commit()
    db.refresh(party)
    stamp_party_stacks(party.id)
    if party.status in _LIVE_STACK_STATUSES:
        ensure_live_party_stack(db, party)
        notify_party_live(party.id)
    return {"retired_stacks": retired, "message": note}


def retire_engine_stacks(party_id: int, old_label: str | None, new_label: str) -> list[dict]:
    """Detach the party's engine stacks (they are aligned on the old field). Nothing is deleted."""
    out = []
    try:
        from .engine.session import StackSession
        from .engine_routes import _ID, stacks_root

        root = stacks_root()
        if not root.exists():
            return out
        for d in sorted(root.iterdir()):
            if not d.is_dir() or not _ID.match(d.name):
                continue
            try:
                s = StackSession(d)
            except Exception:
                continue
            if s.m.get("party_id") != party_id:
                continue
            with s._locked():
                s.m["party_id"] = None
                s.m["retired_party_id"] = party_id
                s.m["retired_note"] = f"Party target changed from {old_label or 'the old field'} to {new_label}."
                s.m["retired_at"] = utcnow().isoformat()
            out.append({"engine_stack_id": s.m["id"], "name": s.m.get("name"), "accepted": len(s.accepted_ids())})
    except Exception:
        pass
    return out


def retired_stacks(party_id: int) -> list[dict]:
    out = []
    try:
        from .engine.session import StackSession
        from .engine_routes import _ID, stacks_root

        root = stacks_root()
        if not root.exists():
            return out
        for d in sorted(root.iterdir()):
            if not d.is_dir() or not _ID.match(d.name):
                continue
            try:
                s = StackSession(d)
            except Exception:
                continue
            if s.m.get("retired_party_id") == party_id:
                out.append({"engine_stack_id": s.m["id"], "name": s.m.get("name"), "accepted": len(s.accepted_ids()),
                            "note": s.m.get("retired_note")})
    except Exception:
        pass
    return out


def party_target_label(db: Session, party: Party) -> str | None:
    if party.target_label:
        return party.target_label
    if party.winning_nomination_id:
        nom = db.get(Nomination, party.winning_nomination_id)
        if nom:
            return nom.name
    if party.target_id:
        target = db.get(Target, party.target_id)
        if target:
            return target.name
    return None


def _night_label() -> str:
    now = datetime.now(timezone.utc)
    return now.strftime("%A %d %B")


def _as_utc(moment: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes. The clock is aware. Compare them as UTC."""
    from .utc_time import as_utc

    return as_utc(moment)


def maybe_close_voting(db: Session, party: Party) -> Party:
    closes = _as_utc(party.vote_closes_at)
    if party.status == "voting" and closes is not None and closes <= utcnow():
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
    from .party_access import member_fovs, pick_winner, shared_sites, vetoed_ids, write_framing
    from .party_score import score_candidate

    blocked = vetoed_ids(db, party.id)
    sites = shared_sites(db, party)
    fovs = member_fovs(db, party)
    ranked = []
    by_id = {}
    for item in nominations:
        by_id[item.id] = item
        scored = score_candidate(item.ra, item.dec, sites, fovs)
        total = scored.get("total") or 0
        ranked.append({
            "id": item.id,
            "votes": counts.get(item.id, 0),
            "score": total,
            "total": total,
            "average": scored.get("average") if scored.get("average") is not None else total,
            "user_id": item.user_id,
            "vetoed": item.id in blocked,
        })
    from .party_access import DEFAULT_TIE_BREAK

    winner = by_id[pick_winner(ranked, getattr(party, "tie_break", None) or DEFAULT_TIE_BREAK, party.host_user_id)["id"]]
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
    write_framing(db, party, None, {
        "ra": winner.ra, "dec": winner.dec, "reference_field": winner.name,
        "rotation_deg": 0, "filters": [],
    }, announce=True)
    db.commit()
    db.refresh(party)
    stamp_party_stacks(party.id)
    if party.status in _LIVE_STACK_STATUSES:
        ensure_live_party_stack(db, party)
        notify_party_live(party.id)
    return party


def remember_open_status(party: Party) -> None:
    """Keep the status a reopen should restore. A second close does not overwrite it."""
    if party.status in ("live", "voting", "open"):
        party.status_before_close = party.status


def restored_status(party: Party) -> str:
    """The status an inactivity reopen uses.

    The saved pre-close status wins. Older rows have none: a target, a target label,
    or the ASIAIR feed means the party was live. Otherwise it was still voting.
    """
    saved = getattr(party, "status_before_close", None) or ""
    if saved == "open" or saved == "live":
        return "live"
    if saved == "voting":
        return "voting"
    label = (getattr(party, "target_label", None) or "").strip()
    if party.target_id or label or getattr(party, "ingest_selected", False):
        return "live"
    return "voting"


_party_closed_hook = None
_party_live_hook = None
_frames_held_reader = None


def set_party_closed_hook(fn) -> None:
    """The host process registers this so a close updates its feed before the next frame."""
    global _party_closed_hook
    _party_closed_hook = fn


def set_party_live_hook(fn) -> None:
    """The host process registers this so Go Live binds the new stack before the next frame."""
    global _party_live_hook
    _party_live_hook = fn


def set_frames_held_reader(fn) -> None:
    """The host process registers this. It returns a short notice, or None."""
    global _frames_held_reader
    _frames_held_reader = fn


def notify_party_closed(party_id: int) -> None:
    hook = _party_closed_hook
    if hook is None:
        return
    try:
        hook(party_id)
    except Exception:
        return


def notify_party_live(party_id: int) -> None:
    hook = _party_live_hook
    if hook is None:
        return
    try:
        hook(party_id)
    except Exception:
        return


def frames_held_notice() -> str | None:
    reader = _frames_held_reader
    if reader is None:
        return None
    try:
        text = reader()
    except Exception:
        return None
    if not isinstance(text, str):
        return None
    text = text.strip()
    return text or None


def end_party(db: Session, party: Party) -> Party:
    if party.status == "closed":
        return party
    if party.status == "voting":
        close_voting(db, party)
        db.refresh(party)
    remember_open_status(party)
    party.status = "closed"
    party.closed_at = utcnow()
    party.close_reason = "host"
    db.add(PartyMessage(party_id=party.id, user_id=None, kind="system", body="The party is closed. The master, the frames, the chat, and the credits stay here."))
    db.commit()
    party_end_cache.forget(party.id)
    db.refresh(party)
    _publish_deferred_masters(party.id)
    notify_party_closed(party.id)
    from .party_recap import try_generate_recap
    try_generate_recap(db, party)
    return party


def _target_for_nomination(db: Session, nomination: Nomination) -> Target:
    return target_for_field(db, nomination.name, nomination.ra, nomination.dec)


def target_for_field(db: Session, label: str, ra: float, dec: float) -> Target:
    """The Target row for a field: an existing one within MATCH_RADIUS_DEG, else a new one."""
    best = None
    best_distance = MATCH_RADIUS_DEG
    for target in db.scalars(select(Target)).all():
        distance = angular_separation_deg(ra, dec, target.center_ra, target.center_dec)
        if distance < best_distance:
            best = target
            best_distance = distance
    if best:
        return best
    name, source = resolve_name(ra, dec, simbad=False)
    target = Target(
        name=(name if source == "bundled catalog" else label)[:160],
        name_source=source if source == "bundled catalog" else "party host",
        center_ra=ra,
        center_dec=dec,
        status="collecting",
    )
    db.add(target)
    db.flush()
    return target


def live_party_target(db: Session, ra: float, dec: float) -> Target | None:
    """The field of whichever live party this solve lands on (newest party first; several can be live)."""
    parties = db.scalars(select(Party).where(Party.status == "live").order_by(Party.id.desc())).all()
    for party in parties:
        if party.target_id is None:
            continue
        target = db.get(Target, party.target_id)
        if target is None:
            continue
        if angular_separation_deg(ra, dec, target.center_ra, target.center_dec) <= MATCH_RADIUS_DEG:
            return target
    return None


def note_master_updated(db: Session, target: Target) -> None:
    parties = db.scalars(select(Party).where(Party.target_id == target.id, Party.status == "live")).all()
    minutes = target.total_exposure / 60.0
    for party in parties:
        db.add(
            PartyMessage(
                party_id=party.id,
                user_id=None,
                kind="system",
                body=f"Master updated · {target.accepted_count} subs · {minutes:.0f} min integration",
            )
        )


def nomination_payload(db: Session, party: Party, nomination: Nomination, viewer: User | None,
                       array: dict | None = None, vetoed: bool = False) -> dict:
    votes = 0 if vetoed else db.scalar(select(func.count()).select_from(Vote).where(Vote.nomination_id == nomination.id)) or 0
    mine = None
    if viewer:
        mine = db.scalar(select(Vote.nomination_id).where(Vote.party_id == party.id, Vote.user_id == viewer.id))
    sky = None
    if viewer and viewer.latitude is not None and viewer.longitude is not None:
        sky = visibility(nomination.ra, nomination.dec, viewer.latitude, viewer.longitude)
    score = None
    if array is not None:
        from .party_score import score_candidate

        score = score_candidate(nomination.ra, nomination.dec, array.get("sites"), array.get("fovs"))
    return {
        "id": nomination.id,
        "name": nomination.name,
        "ra": nomination.ra,
        "dec": nomination.dec,
        "votes": int(votes),
        "mine": not vetoed and mine == nomination.id,
        "suggested": nomination.user_id is None,
        "visibility": sky,
        "score": score,
        "vetoed": vetoed,
        "by_host": nomination.user_id == party.host_user_id,
    }


def _home_copied_onto_party(db: Session, party: Party) -> bool:
    """True when stored party coordinates are exactly the host's home, not an explicit site."""
    if party.latitude is None or party.longitude is None:
        return False
    if (party.site_name or "").strip():
        return False
    host = db.get(User, party.host_user_id)
    if host is None or host.latitude is None or host.longitude is None:
        return False
    return float(party.latitude) == float(host.latitude) and float(party.longitude) == float(host.longitude)


def party_site_coords(db: Session, party: Party) -> tuple[float, float] | None:
    """Explicit party site only. Never a member's home coordinates."""
    if party.latitude is None or party.longitude is None:
        return None
    if _home_copied_onto_party(db, party):
        return None
    return float(party.latitude), float(party.longitude)


def _party_site(db: Session, party: Party) -> dict | None:
    """The party's own site. Home coordinates of members are not part of this."""
    from .bortle import party_site_bortle

    coords = party_site_coords(db, party)
    if coords is None:
        return None
    lat, lon = coords
    return {
        "name": party.site_name,
        "latitude": lat,
        "longitude": lon,
        "elevation_m": party.elevation_m,
        "bortle": party_site_bortle(lat, lon),
    }


def _can_approve(party: Party, role: str | None) -> bool:
    """Host, or a co-host the host let approve joiners (same rule as _require_right(..., "approve"))."""
    if role == "host":
        return True
    return role == "co-host" and getattr(party, "cohost_can_approve", True) is not False


def _operating_role(party: Party, member, user_id: int | None) -> str | None:
    from .party_access import operating_role

    if user_id is None:
        return None
    return operating_role(party, member, user_id)


def _failover_fields(db: Session, party: Party, viewer: User | None) -> dict:
    from .party_failover import failover_active, failover_payload, is_acting_host

    payload = failover_payload(db, party, viewer)
    acting = bool(viewer is not None and failover_active(party) and is_acting_host(party, viewer.id))
    return {
        "is_acting_host": acting,
        "host_online": payload["host_online"],
        "failover": payload,
        "heartbeat_timeout_s": payload["timeout_s"],
        "replica_revision": payload["replica_revision"],
    }
def _rsvp_fields(db: Session, party: Party, viewer: User | None) -> dict:
    from .party_rsvp import rsvp_payload

    return rsvp_payload(db, party, viewer)


def party_payload(db: Session, party: Party, viewer: User | None) -> dict:
    from .models import PartyMember
    from .party_access import (
        access_summary, ballot_key, capacity_of, effective_role, framing_state, imaging_count, member_fovs,
        needs_approval, rights_for, shared_sites, terms_payload, veto_payload, vetoed_ids,
    )
    from .mobile_host import party_mode_fields

    blocked = vetoed_ids(db, party.id)
    array = {"sites": shared_sites(db, party), "fovs": member_fovs(db, party)}
    nominations = db.scalars(select(Nomination).where(Nomination.party_id == party.id).order_by(Nomination.id)).all()
    cards = [nomination_payload(db, party, item, viewer, array, item.id in blocked) for item in nominations]
    open_cards = [card for card in cards if not card.get("vetoed")]
    leading = max(open_cards, key=lambda card: ballot_key(card, party.host_user_id))["id"] if open_cards else None
    host = db.get(User, party.host_user_id)
    target = db.get(Target, party.target_id) if party.target_id else None
    member = party_member(db, party, viewer) if viewer is not None else None
    role = effective_role(party, member, viewer.id) if viewer is not None and (member is not None or viewer.id == party.host_user_id) else None
    operate = _operating_role(party, member, viewer.id) if viewer is not None and role else role
    # Site coordinates and site name are for people in the party (host, co-host, members, spectators). Anonymous callers,
    # outsiders and pending requesters get none of them (QA, Dec 8 2026).
    terms = terms_payload(party)
    join_status = "active" if member is not None else None
    if viewer is not None and member is None:
        join_row = db.scalar(select(PartyMember).where(
            PartyMember.party_id == party.id, PartyMember.user_id == viewer.id,
            PartyMember.join_status.in_(("pending", "denied")),
        ))
        if join_row is not None:
            join_status = join_row.join_status
    # Match the forecast endpoint: the observing site is available to active members.
    show_site = member is not None
    ballots = sum(card["votes"] for card in cards)
    # Host and members see which calibration the party actually has. Guests get none of it.
    party_cal = None
    if viewer is not None and member is not None:
        try:
            from .party_calibration import party_calibration

            party_cal = party_calibration(db, party)
        except Exception:
            party_cal = None
    return {
        "id": party.id,
        "name": party_name(db, party),
        "name_is_default": not party.name,
        "state": party_state(party),
        "status": "live" if party.status == "open" else party.status,
        "night_label": party.night_label,
        "created_at": _iso_utc(party.created_at),
        "vote_closes_at": party.vote_closes_at.isoformat(),
        "closed_at": _iso_utc(party.closed_at),
        "close_reason": getattr(party, "close_reason", None),
        "recap_url": f"/api/parties/{party.id}/recap.png" if party.status == "closed" else None,
        "can_reopen": can_reopen(party),
        "ingest_selected": bool(getattr(party, "ingest_selected", False)) and party.status in OPEN,
        "needs_ingest_choice": needs_ingest_choice(db, party.host_user_id) if viewer and (viewer.id == party.host_user_id or operate == "host") else False,
        "ingest_choices": ingest_choices(db, party.host_user_id) if viewer and (viewer.id == party.host_user_id or operate == "host") else [],
        "frames_held_notice": frames_held_notice() if viewer and (viewer.id == party.host_user_id or operate == "host") else None,
        "host": {"id": host.id, "display_name": host.display_name} if host else None,
        "is_host": bool(viewer and viewer.id == party.host_user_id),
        "nominations": cards,
        "leading_id": leading if party.status == "voting" else (party.winning_nomination_id or leading),
        "winning_nomination_id": party.winning_nomination_id,
        "ballot": {
            "phase": "leading" if party.status == "voting" else "winner",
            "nomination_id": leading if party.status == "voting" else (party.winning_nomination_id or leading),
        },
        "target_id": party.target_id,
        "viewer_location": None,
        "location": (
            {"latitude": coords[0], "longitude": coords[1]}
            if show_site and (coords := party_site_coords(db, party)) is not None
            else None
        ),
        "site": _party_site(db, party) if show_site else None,
        "stack": party_stack_summary(target, party.id),
        "party_calibration": party_cal,
        # Added Nov 21 2026 (old builds ignore these).
        "target": _target_card(db, party, target, viewer),
        "member_count": member_count(db, party),
        "previous_stacks": retired_stacks(party.id),
        "visibility": terms["visibility"],
        "max_rigs": capacity_of(party),
        "imaging_rigs": imaging_count(db, party),
        **party_mode_fields(party),
        "join_approval": needs_approval(party),
        "discovery_radius_miles": party.discovery_radius_miles,
        "tie_break": terms["tie_break"],
        "session": terms["session"],
        "session_starts_at": terms["session"]["starts_at"],
        "session_ends_at": terms["session"]["ends_at"],
        "terms": terms,
        **_rsvp_fields(db, party, viewer),
        "access": access_summary(db, party, with_profiles=_can_approve(party, operate)),
        "remote_control": False,
        "asiair": "read-only",
        "my_role": role,
        "my_join_status": join_status,
        "rights": rights_for(operate) if role and operate else None,
        **_cleanup_fields(db, party, viewer),
        **_failover_fields(db, party, viewer),
        "framing": framing_state(db, party.id),
        "vetoes": veto_payload(db, party.id),
        "tally": {"ballots": ballots, "candidates": len(cards), "deadline": party.vote_closes_at.isoformat() if party.vote_closes_at else None},
        "spectator_link": (
            {"enabled": bool(getattr(party, "spectator_token_hash", None))}
            if viewer and viewer.id == party.host_user_id else None
        ),
    }


SHOOTING_WINDOW_MIN = 30  # "N rigs shooting now": present members with a sub received in the last 30 min
_member_activity_cache: dict[str, tuple[int, dict]] = {}


def _parse_ts(v) -> datetime | None:
    from .utc_time import parse_utc

    return parse_utc(v) if v else None


def engine_member_activity(party_id: int) -> dict[str, dict]:
    """member id (str) -> {last_sub_at, calibration: {flat, dark, bias, darkflat}} over the party's engine stacks.

    Read from each stack's manifest (cached by mtime, like stack_activity). A light counts from when it was received,
    whatever happened to it after. Calibration is the union over the member's rigs in the stack."""
    import json as _json
    out: dict[str, dict] = {}
    try:
        from .engine_routes import _ID, stacks_root
        root = stacks_root()
        if not root.exists():
            return out
        for d in root.iterdir():
            mf = d / "manifest.json"
            if not _ID.match(d.name) or not mf.exists():
                continue
            mtime = mf.stat().st_mtime_ns
            cached = _member_activity_cache.get(d.name)
            if cached and cached[0] == mtime:
                summary = cached[1]
            else:
                try:
                    m = _json.loads(mf.read_text())
                except Exception:
                    continue
                per: dict[str, dict] = {}
                accepted_by: dict[str, list] = {}
                for sub in (m.get("subs") or {}).values():
                    mid = str(sub.get("member"))
                    t = _parse_ts(sub.get("received_at"))
                    e = per.setdefault(mid, {"last_sub_at": None, "calibration": {}})
                    if t and (e["last_sub_at"] is None or t > e["last_sub_at"]):
                        e["last_sub_at"] = t
                    if sub.get("status") == "accepted":
                        accepted_by.setdefault(mid, []).append(sub)
                from .engine.sky_background import contributor_sky
                for mid, rows in accepted_by.items():
                    per.setdefault(mid, {"last_sub_at": None, "calibration": {}})["sky"] = contributor_sky(rows)
                for mid, rigs in (m.get("calibration") or {}).items():
                    e = per.setdefault(str(mid), {"last_sub_at": None, "calibration": {}})
                    for rig, info in (rigs or {}).items():
                        for k in ("flat", "dark", "bias"):
                            e["calibration"][k] = bool(e["calibration"].get(k) or (info or {}).get(k))
                        raw_df = d / "calib" / str(mid) / str(rig) / "raw" / "darkflat"
                        e["calibration"]["darkflat"] = bool(e["calibration"].get("darkflat")
                                                            or (raw_df.exists() and any(raw_df.glob("*.fits"))))
                from .engine.autocal import member_activity
                for mid in list(per):
                    per[mid]["autocal"] = member_activity(m, mid, d)
                summary = {"party_id": m.get("party_id"), "members": per}
                _member_activity_cache[d.name] = (mtime, summary)
            if summary.get("party_id") != party_id:
                continue
            for mid, e in summary["members"].items():
                cur = out.setdefault(mid, {"last_sub_at": None, "calibration": {}})
                if e["last_sub_at"] and (cur["last_sub_at"] is None or e["last_sub_at"] > cur["last_sub_at"]):
                    cur["last_sub_at"] = e["last_sub_at"]
                if e.get("sky"):
                    cur["sky"] = e["sky"]
                for k, v in e["calibration"].items():
                    cur["calibration"][k] = bool(cur["calibration"].get(k) or v)
                incoming = e.get("autocal")
                if incoming:
                    prev = cur.get("autocal") or {"active": False, "dither": "unknown", "warning": None}
                    rank = {"unknown": 0, "not_dithering": 1, "dithering": 2}
                    dither = incoming["dither"] if rank.get(incoming["dither"], 0) >= rank.get(prev["dither"], 0) else prev["dither"]
                    cur["autocal"] = {"active": bool(prev["active"] or incoming.get("active")), "dither": dither,
                                      "warning": incoming.get("warning") or prev.get("warning")}
    except Exception:
        return out
    return out


def _decorate_members(db: Session, party: Party, members: list[dict], now: datetime | None = None) -> list[dict]:
    """rig-avatars SPEC 1.5: each member's active rig (with photo) and calibration; plus last_sub_at / shooting.
    The avatar stack order is host first, then most recent sub, then join order."""
    from .rigs_routes import active_rigs, public_rig
    now = now or utcnow()
    rigs = active_rigs(db, [m["id"] for m in members])
    act = engine_member_activity(party.id)
    for m in members:
        a = act.get(str(m["id"])) or {}
        cal = a.get("calibration") or {}
        last = a.get("last_sub_at")
        m["rig"] = public_rig(rigs.get(m["id"]))
        m["calibration"] = {k: bool(cal.get(k)) for k in ("flat", "dark", "bias", "darkflat")}
        from .calibration_status import calibration_status
        m["calibration_status"] = calibration_status(m["calibration"])  # only a missing flat warns (CDS)
        m["autocal"] = a.get("autocal") or {"active": False, "dither": "unknown", "warning": None}
        m["last_sub_at"] = last.isoformat() if last else None
        m["shooting"] = bool(last and now - last <= timedelta(minutes=SHOOTING_WINDOW_MIN))
        m["sky"] = a.get("sky")
    host = [m for m in members if m.get("is_host")]
    rest = [m for m in members if not m.get("is_host")]
    order = {id(m): i for i, m in enumerate(rest)}
    rest.sort(key=lambda m: (m["last_sub_at"] is None, -(_parse_ts(m["last_sub_at"]).timestamp()) if m["last_sub_at"] else 0,
                             order[id(m)]))
    return host + rest


def engine_member_stats(party_id: int, user_id: int) -> dict:
    """This member's subs in the party's engine stacks: accepted count and minutes (points come with the leaderboard)."""
    import json as _json
    subs = minutes = 0
    try:
        from .engine_routes import _ID, stacks_root
        root = stacks_root()
        for d in (root.iterdir() if root.exists() else []):
            mf = d / "manifest.json"
            if not _ID.match(d.name) or not mf.exists():
                continue
            try:
                m = _json.loads(mf.read_text())
            except Exception:
                continue
            if m.get("party_id") != party_id:
                continue
            for sub in (m.get("subs") or {}).values():
                if str(sub.get("member")) == str(user_id) and sub.get("status") == "accepted":
                    subs += 1
                    minutes += float(((sub.get("header") or {}).get("exptime")) or 0) / 60.0
    except Exception:
        pass
    out = {"subs": subs, "minutes": round(minutes, 2), "points": None}
    try:  # points = minutes x stars (step 8), same numbers as the leaderboard
        from .engine.quality import standings
        from .leaderboard import party_manifests
        row = next((r for r in standings([m for _s, m in party_manifests(party_id)]) if r["member"] == str(user_id)), None)
        if row:
            out.update(points=row["points"], avg_stars=row["avg_stars"], rank=row["rank"])
    except Exception:
        pass
    return out


def rigs_shooting(members: list[dict]) -> int:
    return sum(1 for m in members if m.get("shooting"))


def party_members(db: Session, party: Party) -> list[dict]:
    """Active participants in the party (host first, then by most recent sub, then join order), each with their
    active rig, calibration and whether they are shooting now (rig-avatars SPEC 1.5)."""
    return _decorate_members(db, party, _party_members_basic(db, party))


def _party_members_basic(db: Session, party: Party) -> list[dict]:
    from .models import PartyMember

    from .party_access import active_filter, effective_role

    rows = db.execute(
        select(PartyMember, User)
        .join(User, User.id == PartyMember.user_id)
        .where(PartyMember.party_id == party.id, PartyMember.left_at.is_(None), active_filter())
        .order_by(PartyMember.joined_at.asc(), PartyMember.id.asc())
    ).all()
    seen: set[int] = set()
    members: list[dict] = []
    host_entry: dict | None = None
    for pm, user in rows:
        if user.id in seen:
            continue
        seen.add(user.id)
        from .bortle import bortle_card

        role = effective_role(party, pm, user.id)
        entry = {
            "id": user.id,
            "display_name": user.display_name,
            "is_host": user.id == party.host_user_id,
            "role": role,
            "joined_at": pm.joined_at.isoformat() if pm.joined_at else None,
            "bortle": bortle_card(user, public=True, session_bortle=pm.session_bortle),
        }
        if entry["is_host"]:
            host_entry = entry
        else:
            members.append(entry)
    if host_entry is None and party.host_user_id is not None:
        host = db.get(User, party.host_user_id)
        if host is not None:
            from .bortle import bortle_card

            host_entry = {
                "id": host.id,
                "display_name": host.display_name,
                "is_host": True,
                "role": "host",
                "joined_at": party.created_at.isoformat() if party.created_at else None,
                "bortle": bortle_card(host, public=True),
            }
    return ([host_entry] if host_entry is not None else []) + members


def member_count(db: Session, party: Party) -> int:
    from .models import PartyMember

    from .party_access import active_filter

    n = db.scalar(select(func.count()).select_from(PartyMember)
                  .where(PartyMember.party_id == party.id, PartyMember.left_at.is_(None), active_filter())) or 0
    host_in = db.scalar(select(PartyMember.id).where(PartyMember.party_id == party.id,
                                                     PartyMember.user_id == party.host_user_id,
                                                     PartyMember.left_at.is_(None), active_filter()))
    return int(n) + (0 if host_in else 1)


def _target_card(db: Session, party: Party, target: Target | None, viewer: User | None) -> dict | None:
    label = party_target_label(db, party)
    if target is None or label is None:
        return None
    sky = None
    if viewer and viewer.latitude is not None and viewer.longitude is not None:
        try:
            sky = visibility(target.center_ra, target.center_dec, viewer.latitude, viewer.longitude)
        except Exception:
            sky = None
    return {"name": label, "ra": target.center_ra, "dec": target.center_dec, "target_id": target.id,
            "visibility": sky, "match_radius_deg": party.target_match_radius_deg,
            "match_default": party.reference_fov_width is None}


def party_stack_summary(target: Target | None, party_id: int) -> dict | None:
    """Use the shared target stack, unless it is still empty while phones are filling the party's engine stack."""
    shared = _stack_payload(target)
    engine = _engine_stack_payload(party_id)
    if shared and shared.get("accepted_count"):
        # Keep the shared-stack card, and attach the engine's latest accepted sub
        # so live-arrival toasts still have contributor / exposure metadata.
        if engine and engine.get("latest_accepted") and not shared.get("latest_accepted"):
            shared = {**shared, "latest_accepted": engine["latest_accepted"]}
        return shared
    # Phones upload ASIAIR subs to the party's engine stack: show it (even while it is still empty,
    # so the app can say how many subs have arrived) whenever the shared target stack has nothing.
    return engine or shared


def _engine_stack_payload(party_id: int) -> dict | None:
    """The party's engine stack (where phones send ASIAIR subs): counts, and a live preview image that the
    engine re-renders after every accepted sub (the URL carries the stack version, so it refreshes)."""
    try:
        from .engine.session import StackSession
        from .engine_routes import (_ID, live_autocal_before_url, live_before_url, live_full_url, live_preview_token,
                                    live_preview_url, stacks_root)
        from .engine.progressive import progressive_payload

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
                try:
                    import json as _json
                    manifest = read_json_retry(d / "manifest.json")
                except Exception:
                    continue
                if manifest.get("party_id") != party_id:
                    continue
                subs = [s for s in (manifest.get("subs") or {}).values() if isinstance(s, dict)]
                accepted_rows = [s for s in subs if s.get("status") == "accepted"]
                exposure = float(sum(((s.get("header") or {}).get("exptime") or 0) for s in accepted_rows))
                rendered = int(((manifest.get("last_render") or {}).get("version")) or 0)
                preview = live_preview_url(d.name, rendered) if rendered and (d / "outputs" / "preview.png").exists() else None
                extra = progressive_payload(d.name, d, live_preview_token(d.name), rendered) if rendered else {
                    "progressive_preview_url": None, "tiles": None}
                from .latest_accepted import latest_accepted_from_manifest

                candidate = {
                    "name": manifest.get("name"),
                    "engine_stack_id": d.name,
                    "accepted_count": len(accepted_rows),
                    "received_count": len(subs),
                    "total_exposure": exposure,
                    "preview_url": preview,
                    "progressive_preview_url": extra.get("progressive_preview_url") if preview else None,
                    "tiles": extra.get("tiles") if preview else None,
                    "status": "stacking" if accepted_rows else "waiting",
                    "latest_accepted": latest_accepted_from_manifest(manifest, revision=rendered),
                }
                if best is None or candidate["accepted_count"] > best["accepted_count"]:
                    best = candidate
                continue
            if st.get("party_id") != party_id:
                continue
            counts = st.get("counts") or {}
            accepted = counts.get("accepted", 0)
            received = sum(v for k, v in counts.items() if k != "withdrawn")
            try:  # lights stored and waiting to be stacked (async ingest) count as received
                from .engine_routes import processing_count

                processing = processing_count(st["id"])
            except Exception:
                processing = 0
            received += processing
            if best is None or accepted > best["accepted_count"]:
                version = st.get("version") or 0
                # The image URL carries the version that was actually RENDERED (written after preview.png), not
                # the stack version, which is bumped before the render finishes: never an old image under a new URL.
                try:
                    _m = StackSession(d).m
                    rendered = int(((_m.get("last_render") or {}).get("version")) or 0)
                    updated_at = ((_m.get("live_preview") or {}).get("at") or (_m.get("last_render") or {}).get("at"))
                    quick = bool(_m.get("quick_preview"))  # reduced first look before the first light (P2-1)
                    # QA e8cd59c P2-D: how many subs the full-resolution master vs the Live view hold; the app shows the
                    # full-res zoom layer only when it is not behind the Live view.
                    full_subs = (_m.get("last_integration") or {}).get("subs")
                    preview_subs = (_m.get("live_preview") or {}).get("subs")
                    before = _m.get("before_recal") if (d / "outputs" / "before_recal.png").exists() else None
                except Exception:
                    rendered, quick, full_subs, preview_subs, before, updated_at = 0, False, None, None, None, None
                has_preview = (d / "outputs" / "preview.png").exists() and (accepted > 0 or quick) and rendered > 0
                calib = _calibration_counts(d)
                display_look = None
                display_url = None
                try:
                    from .engine.display_look import chip_text, read_look

                    display_look = read_look(d)
                    applied = int(display_look.get("applied_version") or 0)
                    if applied > 0 and ((d / "outputs" / "display_preview.jpg").is_file() or (d / "outputs" / "display_preview.png").is_file()):
                        display_url = f"/api/stacks/{st['id']}/live/display.jpg?v={applied}&t={live_preview_token(st['id'])}"
                except Exception:
                    display_look = None
                    display_url = None
                preview_url = display_url or (live_preview_url(st["id"], rendered) if has_preview else None)
                progressive = progressive_payload(
                    st["id"], d, live_preview_token(st["id"]), rendered, display_override=bool(display_url),
                ) if has_preview else {"progressive_preview_url": None, "tiles": None}
                best = {
                    "name": st["name"],
                    "engine_stack_id": st["id"],
                    "accepted_count": accepted,
                    "received_count": received,
                    "processing_count": processing,
                    "rejected_count": counts.get("rejected", 0) + counts.get("failed", 0) + counts.get("flagged", 0),
                    "frame_notices": [
                        {"member": c.get("name") or "A member", "file": item.get("file"), "reason": item.get("reason")}
                        for c in (st.get("contributions") or [])
                        for item in (c.get("rejections") or [])
                        if item.get("reason")
                    ][:12],
                    "frame_warnings": [
                        {"member": c.get("name") or "A member", "file": item.get("file"), "code": item.get("code")}
                        for c in (st.get("contributions") or [])
                        for item in (c.get("warnings") or [])
                        if item.get("code")
                    ][:12],
                    "calibration_frames": calib,
                    "total_exposure": float(sum(c["exposure_s"] for c in st.get("contributions") or [])),
                    "contributions": [
                        {k: c.get(k) for k in ("member", "name", "subs_in_stack", "stack_weight",
                                               "stack_weight_pct", "weight_pct", "weight_breakdown", "subs")}
                        for c in (st.get("contributions") or [])
                    ],
                    "stack_weights": st.get("stack_weights") or [],
                    "stack_version": version,
                    "status": "stacking" if accepted else ("processing" if received else "waiting"),
                    "preview_url": preview_url,
                    "progressive_preview_url": progressive.get("progressive_preview_url"),
                    "tiles": progressive.get("tiles"),
                    "display_preview_url": display_url,
                    "display_look": display_look,
                    "display_chip": chip_text(display_look) if display_look else None,
                    # fullscreen zoom: the full-resolution master, versioned by when the engine last integrated it
                    "full_url": (f"{live_full_url(st['id'])}&m={int((d / 'outputs' / 'master_linear.npy').stat().st_mtime)}"
                                 if has_preview and (d / "outputs" / "master_linear.npy").exists() else None),
                    "preview_version": rendered if has_preview else None,
                    "preview_updated_at": updated_at,
                    "full_subs": full_subs,
                    "preview_subs": preview_subs,
                    "latest_accepted": _latest_accepted_for_dir(d, rendered),
                    "before_url": live_before_url(st["id"], before["version"]) if before else None,
                    "before_version": before["version"] if before else None,
                    "before_member": before["member"] if before else None,
                    "before_kinds": before.get("kinds") if before else None,
                    "master_url": None,
                    # Synthetic calibration (phase 1+): dither and toggle per member/rig, plus the
                    # before/after slot the app will show once a preview exists.
                    "autocal": (st.get("calibration_state") or {}).get("autocal") or {},
                    "before_after": (st.get("calibration_state") or {}).get("before_after") or {
                        "available": False, "version": None, "member": None, "rig": None, "at": None, "kinds": []},
                    "autocal_before_url": (
                        live_autocal_before_url(st["id"], ((st.get("calibration_state") or {}).get("before_after") or {}).get("version") or 0)
                        if ((st.get("calibration_state") or {}).get("before_after") or {}).get("available") else None),
                }
                try:
                    from .engine.first_sub_preview import stack_compare_fields
                    from .engine.session import StackSession as _CompareSession

                    best.update(stack_compare_fields(
                        _CompareSession(d),
                        preview_token=live_preview_token(st["id"]),
                        rendered=rendered,
                        has_preview=has_preview,
                    ))
                    # Keep the live stack URL on the raw preview even when a display look is showing.
                    if has_preview:
                        best["raw_preview_url"] = live_preview_url(st["id"], rendered)
                except Exception:
                    best.setdefault("first_sub_preview_available", False)
                    best.setdefault("first_sub_preview_url", None)
                    best.setdefault("compare_mode", None)
        return best
    except Exception:
        return None


def _latest_accepted_for_dir(stack_dir, revision: int | None) -> dict | None:
    """Newest accepted sub on this engine stack, or None if the manifest cannot be read."""
    try:
        from .latest_accepted import latest_accepted_from_manifest

        manifest = read_json_retry(stack_dir / "manifest.json")
        return latest_accepted_from_manifest(manifest, revision=revision)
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
        "target_id": target.id,  # the shared stack's identity (an engine stack carries engine_stack_id): QA B4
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


def join_party(db: Session, party: Party, user: User, *, accept_terms: bool = False,
               role: str = "contributor") -> "PartyMember":
    from .models import PartyMember
    from .party_access import (
        IMAGING_ROLES, JOIN_ROLES, capacity_of, effective_role, imaging_count, is_active_member,
        needs_approval, role_count, session_open, spectator_capacity, terms_required, waitlist_on,
    )

    chosen = "host" if user.id == party.host_user_id else (role or "contributor").strip().lower()
    if chosen not in JOIN_ROLES and chosen != "host":
        raise ValueError("Join as a contributor or a spectator.")
    if user.id != party.host_user_id and not session_open(party):
        raise ValueError("This party is outside its session window.")
    member = db.scalar(select(PartyMember).where(PartyMember.party_id == party.id, PartyMember.user_id == user.id))
    if terms_required(party) and user.id != party.host_user_id and not accept_terms:
        if member is None or member.terms_accepted_at is None:
            raise ValueError("Accept the party terms to join.")
    already = is_active_member(member)
    already_imaging = bool(already and effective_role(party, member, user.id) in IMAGING_ROLES)
    hold = False
    from .mobile_host import assert_member_slot

    if not already:
        assert_member_slot(db, party, already_active=False)
    if chosen == "spectator" and not (already and effective_role(party, member, user.id) == "spectator"):
        if role_count(db, party, "spectator") >= spectator_capacity(party):
            if already or not waitlist_on(party):
                raise ValueError(f"This party is at spectator capacity ({spectator_capacity(party)}).")
            hold = True
    elif chosen in IMAGING_ROLES and not already_imaging and imaging_count(db, party) >= capacity_of(party):
        if already or not waitlist_on(party):
            raise ValueError(f"This party is at capacity ({capacity_of(party)} imaging rigs).")
        hold = True
    if member is None:
        member = PartyMember(party_id=party.id, user_id=user.id, role=chosen, join_status="active")
        db.add(member)
    else:
        # Rejoining does not bring withdrawn subs back; it only lets new subs in.
        member.left_at = None
        member.subs_on_leave = None
    if accept_terms:
        member.terms_accepted_at = utcnow()
    if user.id == party.host_user_id:
        member.role = "host"
        member.join_status = "active"
    elif already:
        current = effective_role(party, member, user.id)
        upgrading = current == "spectator" and chosen in IMAGING_ROLES
        if upgrading or hold:
            # A spectator does not promote themselves. Capacity was checked above.
            # The host's role route is what makes them a contributor.
            member.role = chosen
            member.join_status = "pending"
        else:
            # Same role, or a downgrade to spectator, stays active.
            member.role = chosen
            member.join_status = "active"
    elif needs_approval(party) or hold:
        member.role = chosen
        member.join_status = "pending"
    else:
        member.role = chosen
        member.join_status = "active"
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
    from .party_access import is_active_member

    member = db.scalar(select(PartyMember).where(PartyMember.party_id == party.id, PartyMember.user_id == user.id))
    if is_active_member(member):
        return member
    if user.id == party.host_user_id:
        if member is None:
            member = PartyMember(party_id=party.id, user_id=user.id, role="host", join_status="active")
            db.add(member)
        else:
            member.left_at = None
            member.join_status = "active"
            member.role = "host"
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


# ------------------------------------------------------------------ names, active/ended (Nov 22 2026)
NAME_MAX = 60
# No subs, joins, votes, or host actions for this long closes the party. PARTY_IDLE_HOURS overrides it.
IDLE_END_HOURS = 24.0
PARTY_MAX_HOURS = 24.0
DOWNLOAD_WINDOW_HOURS = 48.0
REOPEN_DAYS = 7.0
INACTIVITY_NOTE = (
    "This party was closed for inactivity. Stacks, frames, and member data are kept. "
    "The host can reopen it within 7 days."
)


def idle_hours() -> float:
    raw = os.environ.get("PARTY_IDLE_HOURS")
    if raw:
        try:
            return float(raw)
        except ValueError:
            pass
    return IDLE_END_HOURS


def reopen_days() -> float:
    raw = os.environ.get("PARTY_REOPEN_DAYS")
    if raw:
        try:
            return float(raw)
        except ValueError:
            pass
    return REOPEN_DAYS


def _iso_utc(moment: datetime | None) -> str | None:
    stamp = _as_utc(moment)
    if stamp is None:
        return None
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(timezone.utc)
    return stamp.isoformat()


def note_activity(party: Party, when: datetime | None = None) -> None:
    """Remember a host action. Joins and votes keep their own timestamps."""
    party.activity_at = when or utcnow()


def clean_party_name(raw: str | None) -> str | None:
    """Trimmed, inner whitespace collapsed, at most NAME_MAX characters; None when empty."""
    if raw is None:
        return None
    name = " ".join(str(raw).split())
    return name[:NAME_MAX].rstrip() or None


def default_party_name(db: Session, party: Party, tz_offset_min: int | None = None) -> str:
    import os
    from zoneinfo import ZoneInfo

    when = party.created_at or utcnow()
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    try:
        if tz_offset_min is not None and -840 <= int(tz_offset_min) <= 840:
            # QA e8cd59c P3: the device's local date (JS getTimezoneOffset: minutes west of UTC), as the app prefills it
            from datetime import timedelta
            when = when.astimezone(timezone(timedelta(minutes=-int(tz_offset_min))))
        elif os.environ.get("PARTY_TZ"):
            when = when.astimezone(ZoneInfo(os.environ["PARTY_TZ"]))
        else:
            # QA 263bb4b P3: a client that does not say its offset (older builds, direct API) gets the UTC date, not
            # New York's (which was a day behind for most of the world's evening).
            when = when.astimezone(timezone.utc)
    except Exception:
        pass
    label = party_target_label(db, party) or "Star party"
    label = label.split(" · ")[0] if len(label) > 40 else label
    return clean_party_name(f"{label} · {when.day} {when.strftime('%b')}") or "Star party"


def party_name(db: Session, party: Party) -> str:
    return party.name or default_party_name(db, party)


def backfill_party_names(db: Session) -> int:
    rows = db.scalars(select(Party).where(Party.name.is_(None))).all()
    for party in rows:
        party.name = default_party_name(db, party)
    if rows:
        db.commit()
    return len(rows)


def party_state(party: Party) -> str:
    return "ended" if party.status == "closed" else "active"


_activity_cache: dict[str, tuple[int, int | None]] = {}


def stack_activity() -> dict[int, datetime]:
    """party_id -> newest write to any of its engine stacks (manifest mtime): the 'last upload' clock."""
    import json as _json
    out: dict[int, datetime] = {}
    try:
        from .engine_routes import _ID, stacks_root

        root = stacks_root()
        if not root.exists():
            return out
        for d in root.iterdir():
            mf = d / "manifest.json"
            if not _ID.match(d.name) or not mf.exists():
                continue
            mtime = mf.stat().st_mtime_ns
            cached = _activity_cache.get(d.name)
            if cached and cached[0] == mtime:
                pid = cached[1]
            else:
                try:
                    pid = _json.loads(mf.read_text()).get("party_id")
                except Exception:
                    continue
                _activity_cache[d.name] = (mtime, pid)
            if pid is None:
                continue
            at = datetime.fromtimestamp(mtime / 1e9, tz=timezone.utc)
            if pid not in out or at > out[pid]:
                out[int(pid)] = at
    except Exception:
        pass
    return out


def last_activity(party: Party, activity: dict[int, datetime] | None = None, db: Session | None = None) -> datetime:
    """Newest of the start, a new sub, a join, a vote, or a host action. All compared in UTC."""
    created = _as_utc(party.created_at) or utcnow()
    stamps = [created]
    seen = (activity if activity is not None else stack_activity()).get(party.id)
    if seen is not None:
        stamps.append(_as_utc(seen) or created)
    acted = _as_utc(getattr(party, "activity_at", None))
    if acted is not None:
        stamps.append(acted)
    if db is not None:
        joined = db.scalar(select(func.max(PartyMember.joined_at)).where(
            PartyMember.party_id == party.id, PartyMember.user_id != party.host_user_id))
        if joined is not None:
            stamps.append(_as_utc(joined) or created)
        voted = db.scalar(select(func.max(Vote.created_at)).where(Vote.party_id == party.id))
        if voted is not None:
            stamps.append(_as_utc(voted) or created)
    return max(stamps)


def party_has_imaging_data(party: Party, db: Session | None = None) -> bool:
    target = db.get(Target, party.target_id) if db is not None and party.target_id else None
    stack = party_stack_summary(target, party.id) or {}
    accepted = int(stack.get("accepted_count") or 0)
    received = int(stack.get("received_count") or 0)
    return accepted > 0 or received > 0


def download_window(party: Party, now: datetime | None = None) -> dict:
    now = _as_utc(now) or utcnow()
    closed = _as_utc(party.closed_at)
    if party.status != "closed" or closed is None:
        return {"downloads_expired": False, "download_hours_left": None, "download_expires_at": None}
    expires = closed + timedelta(hours=DOWNLOAD_WINDOW_HOURS)
    left = max(0, int((expires - now).total_seconds() // 3600 + (1 if (expires - now).total_seconds() % 3600 else 0)))
    expired = now >= expires
    return {
        "downloads_expired": expired,
        "download_hours_left": 0 if expired else left,
        "download_expires_at": _iso_utc(expires),
    }


def downloads_allowed(party: Party | None, now: datetime | None = None) -> bool:
    if party is None or party.status != "closed":
        return True
    return not download_window(party, now)["downloads_expired"]


def _cleanup_fields(db: Session, party: Party, viewer: User | None) -> dict:
    has_data = party_has_imaging_data(party, db)
    host = bool(viewer and viewer.id == party.host_user_id)
    return {
        "has_imaging_data": has_data,
        "can_delete": host and not has_data,
        **download_window(party),
    }


def auto_end_after_start(db: Session, party: Party, now: datetime | None = None) -> bool:
    """Parties that already have frames or stacks close 24 hours after they start."""
    if party.status == "closed":
        return False
    if not party_has_imaging_data(party, db):
        return False
    now = _as_utc(now) or utcnow()
    start = _as_utc(getattr(party, "session_starts_at", None)) or _as_utc(party.created_at)
    if start is None or now - start < timedelta(hours=PARTY_MAX_HOURS):
        return False
    if party.status == "voting":
        close_voting(db, party)
        db.refresh(party)
    remember_open_status(party)
    party.status = "closed"
    party.closed_at = now
    party.close_reason = "duration"
    name = party_name(db, party)
    db.add(PartyMessage(party_id=party.id, user_id=None, kind="system",
                        body="This party ended after 24 hours. Downloads stay available for 48 hours."))
    db.add(Notification(
        user_id=party.host_user_id,
        title="Party ended",
        body=f"{name} ended after 24 hours. Downloads stay available for 48 hours.",
    ))
    db.commit()
    party_end_cache.forget(party.id)
    db.refresh(party)
    _publish_deferred_masters(party.id)
    notify_party_closed(party.id)
    from .party_recap import try_generate_recap
    try_generate_recap(db, party)
    return True


def delete_empty_party(db: Session, party: Party, viewer: User) -> None:
    from sqlalchemy import delete
    from .models import (
        FramingLock, Invite, Nomination, PartyMember, PartyMute, PartyPin, PartyReport, PartyRsvp,
        RigFilterGoal, Vote, VoteVeto,
    )

    if viewer.id != party.host_user_id:
        raise PermissionError("Only the host can delete this party.")
    if party_has_imaging_data(party, db):
        raise ValueError("This party has frames or stacks, so it cannot be deleted.")
    pid = party.id
    for model in (Vote, VoteVeto, Nomination, PartyReport, PartyMessage, PartyMute, PartyMember,
                  PartyRsvp, RigFilterGoal, FramingLock, Invite, PartyPin):
        db.execute(delete(model).where(model.party_id == pid))
    db.delete(party)
    db.commit()
    party_end_cache.forget(pid)


def auto_end_if_idle(db: Session, party: Party, activity: dict[int, datetime] | None = None,
                     now: datetime | None = None) -> bool:
    """No subs, joins, votes, or host actions for idle_hours() closes the party. Rows stay; nothing is deleted."""
    if party.status == "closed":
        return False
    now = _as_utc(now) or utcnow()
    if now - last_activity(party, activity, db) < timedelta(hours=idle_hours()):
        return False
    if party.status == "voting":
        close_voting(db, party)
        db.refresh(party)
    remember_open_status(party)
    party.status = "closed"
    party.closed_at = now
    party.close_reason = "inactivity"
    name = party_name(db, party)
    db.add(PartyMessage(party_id=party.id, user_id=None, kind="system", body=INACTIVITY_NOTE))
    db.add(Notification(
        user_id=party.host_user_id,
        title="Party closed for inactivity",
        body=f"{name} was closed for inactivity. You can reopen it within {reopen_days():g} days. Stacks and frames are kept.",
    ))
    db.commit()
    party_end_cache.forget(party.id)
    db.refresh(party)
    _publish_deferred_masters(party.id)
    notify_party_closed(party.id)
    from .party_recap import try_generate_recap
    try_generate_recap(db, party)
    return True


def sweep_idle_parties(db: Session, now: datetime | None = None) -> list[int]:
    """Close every open party that has been quiet for longer than the idle window."""
    now = now or utcnow()
    activity = stack_activity()
    closed: list[int] = []
    rows = db.scalars(select(Party).where(Party.status.in_(OPEN))).all()
    for party in rows:
        if auto_end_after_start(db, party, now) or auto_end_if_idle(db, party, activity, now):
            closed.append(party.id)
    return closed


_sweep_started = False


def start_idle_sweep() -> None:
    """Background close. Tests set PARTY_IDLE_SWEEP=0 and call sweep_idle_parties with a clock they choose."""
    global _sweep_started
    if _sweep_started or os.environ.get("PARTY_IDLE_SWEEP", "1") != "1":
        return
    _sweep_started = True
    interval = 60.0
    try:
        interval = max(5.0, float(os.environ.get("PARTY_IDLE_SWEEP_S", "60")))
    except ValueError:
        interval = 60.0

    def loop() -> None:
        import time
        while True:
            time.sleep(interval)
            try:
                from .db import session
                with session() as db:
                    sweep_idle_parties(db)
            except Exception:
                continue

    threading.Thread(target=loop, name="party-idle-sweep", daemon=True).start()


def can_reopen(party: Party, now: datetime | None = None) -> bool:
    if party.status != "closed" or getattr(party, "close_reason", None) != "inactivity":
        return False
    closed = _as_utc(party.closed_at)
    if closed is None:
        return False
    now = _as_utc(now) or utcnow()
    return now - closed <= timedelta(days=reopen_days())


def reopen_party(db: Session, party: Party, now: datetime | None = None) -> Party:
    """Bring an inactivity-closed party back. Host-closed parties stay closed. Data was never removed."""
    now = _as_utc(now) or utcnow()
    if party.status != "closed":
        return party
    if getattr(party, "close_reason", None) != "inactivity":
        raise ValueError("Only a party closed for inactivity can be reopened.")
    if not can_reopen(party, now):
        raise ValueError("The reopen window has passed.")
    party.status = restored_status(party)
    party.status_before_close = None
    party.closed_at = None
    party.close_reason = None
    party.ingest_selected = False
    note_activity(party, now)
    db.add(PartyMessage(party_id=party.id, user_id=None, kind="system", body="The host reopened the party. Stacks and frames are still here."))
    _claim_feed_if_clear(db, party)
    db.commit()
    party_end_cache.forget(party.id)
    db.refresh(party)
    notify_party_closed(party.id)
    if party.status in _LIVE_STACK_STATUSES:
        ensure_live_party_stack(db, party)
        notify_party_live(party.id)
    from .party_recap import forget_recap
    forget_recap(party.id)
    return party


def _claim_feed_if_clear(db: Session, party: Party) -> None:
    """The only open party with no closed feed tombstone becomes the ASIAIR feed. A second party does not steal it."""
    others = db.scalars(select(Party).where(
        Party.host_user_id == party.host_user_id,
        Party.id != party.id,
        Party.status.in_(OPEN),
    )).all()
    if others:
        return
    tomb = db.scalar(select(Party.id).where(
        Party.host_user_id == party.host_user_id,
        Party.ingest_selected.is_(True),
        Party.status == "closed",
    ))
    if tomb is not None:
        return
    party.ingest_selected = True


def resolve_ingest_party(db: Session, host_user_id: int) -> Party | None:
    """Which open party this host's ASIAIR feeds.

    An explicit choice wins. A choice whose party has been closed stops ingest.
    It does not fall through to a newer party. With no choice and exactly one open
    party, that party is the feed. Several open parties and no choice: nothing.
    """
    chosen = db.scalar(select(Party).where(
        Party.host_user_id == host_user_id,
        Party.ingest_selected.is_(True),
    ).order_by(Party.id.desc()))
    if chosen is not None:
        if chosen.status in OPEN:
            return chosen
        return None
    opens = list(db.scalars(select(Party).where(
        Party.host_user_id == host_user_id,
        Party.status.in_(OPEN),
    ).order_by(Party.id)).all())
    if len(opens) == 1:
        opens[0].ingest_selected = True
        db.commit()
        return opens[0]
    return None


def set_ingest_party(db: Session, party: Party) -> Party:
    if party.status not in OPEN:
        raise ValueError("That party is closed. Pick an open party for the ASIAIR.")
    rows = db.scalars(select(Party).where(
        Party.host_user_id == party.host_user_id, Party.ingest_selected.is_(True))).all()
    for row in rows:
        if row.id != party.id:
            row.ingest_selected = False
    party.ingest_selected = True
    note_activity(party)
    db.commit()
    db.refresh(party)
    return party


def ingest_choices(db: Session, host_user_id: int) -> list[dict]:
    rows = db.scalars(select(Party).where(
        Party.host_user_id == host_user_id, Party.status.in_(OPEN)).order_by(Party.id)).all()
    return [{"id": row.id, "name": party_name(db, row), "selected": bool(row.ingest_selected)} for row in rows]


def needs_ingest_choice(db: Session, host_user_id: int) -> bool:
    choices = ingest_choices(db, host_user_id)
    if not choices:
        return False
    return not any(item["selected"] for item in choices)


def set_party_state(db: Session, party: Party, state: str) -> Party:
    """Admin, reversible: 'ended' hides a party from lists (nothing deleted, no chat message);
    'active' brings it back (live when it has a target, else voting)."""
    if state == "ended":
        if party.status != "closed":
            party.status = "closed"
            party.closed_at = utcnow()
            if not party.close_reason:
                party.close_reason = "host"
    elif state == "active":
        party.status = "live" if party.target_id else "voting"
        party.closed_at = None
        party.close_reason = None
        closes = _as_utc(party.vote_closes_at)
        if party.status == "voting" and closes is not None and closes < utcnow():
            party.vote_closes_at = utcnow() + timedelta(hours=3)
    else:
        raise ValueError("state must be ended or active")
    db.commit()
    party_end_cache.forget(party.id)
    db.refresh(party)
    if party.status in _LIVE_STACK_STATUSES:
        ensure_live_party_stack(db, party)
        notify_party_live(party.id)
    from .party_recap import forget_recap, try_generate_recap
    if party.status == "closed":
        try_generate_recap(db, party)
    else:
        forget_recap(party.id)
    return party
