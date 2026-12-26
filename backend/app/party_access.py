"""Who can do what in a Star Party, and which parties show up in a list.

Roles: host, co-host, contributor, spectator.
Spectators can view and chat. They cannot upload.
Upload, download, and publishing are per role.
Remote device control is not a right. The ASIAIR stays read-only.
"""

from __future__ import annotations

import json
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from .models import FramingLock, Nomination, Party, PartyMember, PartyMessage, User, Vote, VoteVeto, utcnow

VISIBILITIES = ("public", "invite", "unlisted")
# Voters decide. Most votes win. A tie uses the scorer's guide (the /100), then the host's pick.
# A vetoed candidate is never in the running. The guide score is not a vote.
DEFAULT_TIE_BREAK = "votes"
VOTE_WIN_ORDER = ("votes", "guide_score", "host_pick")
TIE_BREAKS = ("votes", "earliest", "host_nomination")
DEFAULT_MAX_RIGS = 12
DEFAULT_MAX_SPECTATORS = 25
# A framing lock counts as on target inside this many arcminutes. Near is out to 5′.
ON_TARGET_ARCMIN = 2.0
NEAR_TARGET_ARCMIN = 5.0
ROLES = ("host", "co-host", "contributor", "spectator")
IMAGING_ROLES = frozenset({"host", "co-host", "contributor"})
JOIN_ROLES = frozenset({"contributor", "spectator"})

# What each role is allowed to do. Missing means refused.
RIGHTS = {
    "host": frozenset({
        "view", "chat", "upload", "download", "publish", "vote", "nominate",
        "approve", "veto", "framing", "settings", "end", "close_vote",
    }),
    "co-host": frozenset({
        "view", "chat", "upload", "download", "publish", "vote", "nominate", "approve", "end",
    }),
    "contributor": frozenset({"view", "chat", "upload", "download", "vote", "nominate"}),
    "spectator": frozenset({"view", "chat"}),
}

_RIGHT_DENIED = {
    "upload": "Spectators can view and chat. They can't upload.",
    "download": "Your role can't download this party's data.",
    "publish": "Your role can't publish this party's data.",
    "vote": "Spectators can watch the vote. They don't cast one.",
    "nominate": "Your role can't add a target.",
    "approve": "Only the host or a co-host can approve a joiner.",
    "veto": "Only the host can veto, and only with a reason.",
    "framing": "Only the host can change the framing lock.",
    "settings": "Only the host can change party access.",
    "end": "Only the host or a co-host can close the party.",
    "close_vote": "Only the host can close voting.",
}


def normalize_visibility(value: str | None) -> str:
    text = (value or "public").strip().lower().replace("_", "-")
    if text in {"invite-only", "private"}:
        text = "invite"
    if text not in VISIBILITIES:
        raise ValueError("Visibility is public, invite-only, or unlisted.")
    return text


def normalize_tie_break(value: str | None) -> str:
    text = (value or DEFAULT_TIE_BREAK).strip().lower().replace("-", "_")
    aliases = {
        "earliest_nomination": "earliest",
        "first": "earliest",
        "host": "host_nomination",
        "host_pick": "host_nomination",
        "score": "votes",
        "highest": "votes",
        "highest_score": "votes",
        "total": "votes",
        "total_score": "votes",
        "votes_first": "votes",
    }
    text = aliases.get(text, text)
    if text not in TIE_BREAKS:
        raise ValueError("Tie-break is votes, earliest, or host_nomination.")
    return text


def offset_band(arcmin: float | None) -> str:
    """on (≤ 2′), near (2–5′), far (> 5′), or offline when there is no solve."""
    if arcmin is None:
        return "offline"
    try:
        value = float(arcmin)
    except (TypeError, ValueError):
        return "offline"
    if value <= ON_TARGET_ARCMIN:
        return "on"
    if value <= NEAR_TARGET_ARCMIN:
        return "near"
    return "far"


def policy_text(value: str | None, limit: int = 2000) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text[:limit] or None


def effective_role(party: Party, member: PartyMember | None, user_id: int | None = None) -> str:
    uid = user_id if user_id is not None else (member.user_id if member is not None else None)
    if uid is not None and uid == party.host_user_id:
        return "host"
    raw = (getattr(member, "role", None) or "").strip().lower()
    if raw in RIGHTS and raw != "host":
        return raw
    return "contributor"


def operating_role(party: Party, member: PartyMember | None, user_id: int | None = None) -> str:
    """Rights role. A co-host who took over after the primary host went offline runs as host."""
    from .party_failover import operating_role as failover_operating_role

    return failover_operating_role(party, member, user_id)


def allows(role: str, right: str) -> bool:
    return right in RIGHTS.get(role, RIGHTS["contributor"])


def rights_for(role: str) -> dict:
    bucket = RIGHTS.get(role, RIGHTS["contributor"])
    return {name: name in bucket for name in (
        "view", "chat", "upload", "download", "publish", "vote", "nominate",
        "approve", "veto", "framing", "settings", "close_vote", "end",
    )}


def enforce_party_right(db: Session, party_id: int | None, user_id: int | None, right: str) -> None:
    """Fail closed once this stack belongs to a real party.

    A missing party row is a legacy stack id with no Star Party behind it, and the older
    stack checks stay in charge. A real party requires an active member (or the host).
    Pending, denied, and former members are refused.
    """
    if party_id is None or user_id is None:
        return
    party = db.get(Party, int(party_id))
    if party is None:
        return
    member = db.scalar(select(PartyMember).where(
        PartyMember.party_id == party.id, PartyMember.user_id == int(user_id)))
    if int(user_id) != party.host_user_id and not is_active_member(member):
        raise HTTPException(status_code=403, detail="Join the party before you can do that.")
    role = operating_role(party, member, int(user_id))
    if allows(role, right):
        return
    raise HTTPException(status_code=403, detail=_RIGHT_DENIED.get(right, "Your role can't do that."))


def active_filter():
    return or_(PartyMember.join_status.is_(None), PartyMember.join_status == "active")


def is_active_member(member: PartyMember | None) -> bool:
    if member is None or member.left_at is not None:
        return False
    return (member.join_status or "active") == "active"


def needs_approval(party: Party) -> bool:
    if (getattr(party, "visibility", None) or "public") == "invite":
        return True
    return bool(getattr(party, "join_approval", False))


def terms_required(party: Party) -> bool:
    return any(policy_text(getattr(party, name, None)) for name in (
        "voting_policy", "acquisition_policy", "export_policy"))


def terms_payload(party: Party) -> dict:
    """What a joiner is shown. No coordinates."""
    start = getattr(party, "session_starts_at", None)
    end = getattr(party, "session_ends_at", None)
    return {
        "visibility": getattr(party, "visibility", None) or "public",
        "voting_policy": policy_text(getattr(party, "voting_policy", None)),
        "acquisition_policy": policy_text(getattr(party, "acquisition_policy", None)),
        "export_policy": policy_text(getattr(party, "export_policy", None)),
        "tie_break": getattr(party, "tie_break", None) or DEFAULT_TIE_BREAK,
        "win_order": list(VOTE_WIN_ORDER),
        "session": {
            "starts_at": _aware(start).isoformat() if start else None,
            "ends_at": _aware(end).isoformat() if end else None,
        },
        "max_rigs": int(getattr(party, "max_rigs", None) or 12),
        "join_approval": needs_approval(party),
        "must_accept": terms_required(party),
        "remote_control": False,
        "asiair": "read-only",
    }


def listed(party: Party, viewer: User | None = None, member_ids: set[int] | None = None) -> bool:
    """Public listings only.

    Unlisted parties never appear. Invite-only parties appear only to the host and to
    people who have already joined. Anyone else, including a signed-out caller, does not see them.
    """
    vis = getattr(party, "visibility", None) or "public"
    if vis == "unlisted":
        return False
    if vis == "invite":
        if viewer is None:
            return False
        return party.host_user_id == viewer.id or party.id in (member_ids or set())
    return True


def imaging_count(db: Session, party: Party) -> int:
    rows = db.execute(
        select(PartyMember, User)
        .join(User, User.id == PartyMember.user_id)
        .where(PartyMember.party_id == party.id, PartyMember.left_at.is_(None), active_filter())
    ).all()
    seen: set[int] = set()
    count = 0
    for member, user in rows:
        if user.id in seen:
            continue
        seen.add(user.id)
        if effective_role(party, member, user.id) in IMAGING_ROLES:
            count += 1
    if party.host_user_id not in seen:
        count += 1
    return count


def capacity_of(party: Party) -> int:
    raw = getattr(party, "max_rigs", None)
    try:
        value = int(raw) if raw is not None else DEFAULT_MAX_RIGS
    except (TypeError, ValueError):
        value = DEFAULT_MAX_RIGS
    party_cap = max(1, min(value, 500))
    try:
        from .host_hardware import hardware_party_cap

        return max(1, min(party_cap, hardware_party_cap()))
    except Exception:
        return party_cap


def spectator_capacity(party: Party) -> int:
    raw = getattr(party, "max_spectators", None)
    try:
        value = int(raw) if raw is not None else DEFAULT_MAX_SPECTATORS
    except (TypeError, ValueError):
        value = DEFAULT_MAX_SPECTATORS
    return max(0, min(value, 500))


def role_count(db: Session, party: Party, role: str) -> int:
    rows = db.scalars(select(PartyMember).where(
        PartyMember.party_id == party.id, PartyMember.left_at.is_(None), active_filter())).all()
    return sum(1 for member in rows if effective_role(party, member, member.user_id) == role)


def waitlist_on(party: Party) -> bool:
    return bool(getattr(party, "waitlist_enabled", False))


def session_open(party: Party, now: datetime | None = None) -> bool:
    now = now or utcnow()
    start = _aware(getattr(party, "session_starts_at", None))
    end = _aware(getattr(party, "session_ends_at", None))
    if start is not None and now < start:
        return False
    if end is not None and now > end:
        return False
    return True


def _aware(moment: datetime | None) -> datetime | None:
    if moment is None or moment.tzinfo is not None:
        return moment
    from datetime import timezone
    return moment.replace(tzinfo=timezone.utc)


def validate_session_window(start: datetime | None, end: datetime | None) -> None:
    """End time, when set, must be after the start time."""
    start = _aware(start)
    end = _aware(end)
    if start is not None and end is not None and end <= start:
        raise ValueError("End time must be after the start time.")


def others_have_joined(db: Session, party: Party) -> bool:
    rows = db.scalars(select(PartyMember).where(
        PartyMember.party_id == party.id,
        PartyMember.user_id != party.host_user_id,
        PartyMember.left_at.is_(None),
        active_filter(),
    )).all()
    return bool(rows)


def apply_access(party: Party, fields: dict, *, locked: bool) -> None:
    """Host edits. Terms freeze once someone else has joined. Remote control cannot be turned on."""
    if fields.get("remote_control"):
        raise ValueError("Remote device control stays off. The ASIAIR is read-only.")
    from .mobile_host import refuse_mobile_2p_capacity_edit

    refuse_mobile_2p_capacity_edit(party, fields)
    term_keys = {"visibility", "voting_policy", "acquisition_policy", "export_policy", "tie_break", "join_approval"}
    if locked and any(key in fields and fields[key] is not None for key in term_keys):
        raise ValueError("Voting, acquisition, and export terms are set before anyone joins.")
    if "visibility" in fields and fields["visibility"] is not None:
        party.visibility = normalize_visibility(fields["visibility"])
    if "tie_break" in fields and fields["tie_break"] is not None:
        party.tie_break = normalize_tie_break(fields["tie_break"])
    for key in ("voting_policy", "acquisition_policy", "export_policy"):
        if key in fields:
            setattr(party, key, policy_text(fields[key]))
    if "join_approval" in fields and fields["join_approval"] is not None:
        party.join_approval = bool(fields["join_approval"])
    if "max_rigs" in fields and fields["max_rigs"] is not None:
        from .host_hardware import clamp_max_rigs

        party.max_rigs = clamp_max_rigs(int(fields["max_rigs"]))
        from .mobile_host import is_mobile_2p, MOBILE_2P_MAX_RIGS

        if is_mobile_2p(party):
            party.max_rigs = min(party.max_rigs, MOBILE_2P_MAX_RIGS)
    if "max_spectators" in fields and fields["max_spectators"] is not None:
        party.max_spectators = max(0, min(int(fields["max_spectators"]), 500))
    if "waitlist_enabled" in fields and fields["waitlist_enabled"] is not None:
        party.waitlist_enabled = bool(fields["waitlist_enabled"])
    if "cohost_can_approve" in fields and fields["cohost_can_approve"] is not None:
        party.cohost_can_approve = bool(fields["cohost_can_approve"])
    if "session_starts_at" in fields:
        party.session_starts_at = _aware(fields["session_starts_at"])
    if "session_ends_at" in fields:
        party.session_ends_at = _aware(fields["session_ends_at"])
    if "session_starts_at" in fields or "session_ends_at" in fields:
        validate_session_window(party.session_starts_at, party.session_ends_at)
    party.remote_control = False
    if (party.visibility or "public") == "invite":
        party.join_approval = True


def guide_score(row: dict) -> float:
    """The scorer's /100. It breaks a tie. It is not a vote."""
    raw = row.get("score")
    if isinstance(raw, dict):
        return float(raw.get("total") or 0)
    if isinstance(raw, (int, float)) and row.get("total") is None:
        return float(raw)
    return float(row.get("total") or (raw if isinstance(raw, (int, float)) else 0) or 0)


def ballot_key(row: dict, host_id: int | None) -> tuple:
    """Most votes, then the guide score, then the host's own nomination."""
    votes = int(row.get("votes") or 0)
    host_pick = 1 if host_id is not None and (row.get("user_id") == host_id or row.get("by_host")) else 0
    return (votes, guide_score(row), host_pick, -int(row["id"]))


def pick_winner(rows: list[dict], tie_break: str, host_id: int | None) -> dict:
    """One winner. Vetoed nominations are out and can never win.

    Default order is VOTE_WIN_ORDER: the voters' tally, then the scorer's guide
    score for a tie, then the host's pick. ``earliest`` is tally, then oldest id.
    """
    live = [row for row in rows if not row.get("vetoed")]
    if not live:
        raise ValueError("Every candidate was vetoed. Add another target before closing the vote.")
    policy = normalize_tie_break(tie_break) if tie_break else DEFAULT_TIE_BREAK

    def key(row: dict):
        votes = int(row.get("votes") or 0)
        host_pick = 1 if host_id is not None and (row.get("user_id") == host_id or row.get("by_host")) else 0
        if policy == "host_nomination":
            return (votes, host_pick, guide_score(row), -int(row["id"]))
        if policy == "earliest":
            return (votes, -int(row["id"]))
        return ballot_key(row, host_id)

    return max(live, key=key)


def access_summary(db: Session, party: Party, with_profiles: bool = False) -> dict:
    """Settings fields for the party switcher. No coordinates."""
    requests: list = []
    pending_count = 0
    # Requester details (name, Bortle, rating, calibration, rig fit) are only for the people who can approve
    # (host, co-host). Everyone else (members, spectators, outsiders, anonymous) gets a count and nothing else.
    if with_profiles:
        from .join_profile import join_request_extras, requester_stats
        rows = db.execute(
            select(PartyMember, User)
            .join(User, User.id == PartyMember.user_id)
            .where(PartyMember.party_id == party.id, PartyMember.join_status == "pending", PartyMember.left_at.is_(None))
            .order_by(PartyMember.id)
        ).all()
        pending_count = len(rows)
        stats = requester_stats([user.id for _m, user in rows])
        fits: dict = {}
        if rows:
            from .join_profile import rig_compare
            fits = {user.id: rig_compare(db, party, user.id) for _m, user in rows}
        for member, user in rows:
            requests.append({
                "user_id": user.id,
                "display_name": user.display_name,
                "role": member.role or "contributor",
                **join_request_extras(user, member, stats.get(user.id, {}),
                                      {**fits[user.id], "has_rig": fits[user.id]["theirs"] is not None}),
                "created_at": member.joined_at.isoformat() if member.joined_at else None,
            })
    else:
        pending_count = int(db.scalar(
            select(func.count()).select_from(PartyMember)
            .where(PartyMember.party_id == party.id, PartyMember.join_status == "pending", PartyMember.left_at.is_(None))
        ) or 0)
    return {
        "code": f"P{party.id}",
        "capacity": {
            "rigs": capacity_of(party),
            "spectators": spectator_capacity(party),
            "rigs_used": imaging_count(db, party),
            "spectators_used": role_count(db, party, "spectator"),
        },
        "waitlist_enabled": waitlist_on(party),
        "cohost_can_approve": getattr(party, "cohost_can_approve", True) is not False,
        "approval_mode": "host" if needs_approval(party) else "auto",
        "join_requests": requests,
        "pending_count": pending_count,
        "win_order": list(VOTE_WIN_ORDER),
        "on_target_arcmin": ON_TARGET_ARCMIN,
    }


def vetoed_ids(db: Session, party_id: int) -> set[int]:
    return set(db.scalars(select(VoteVeto.nomination_id).where(VoteVeto.party_id == party_id)).all())


def veto_payload(db: Session, party_id: int) -> list[dict]:
    rows = db.execute(
        select(VoteVeto, User, Nomination)
        .join(User, User.id == VoteVeto.user_id)
        .join(Nomination, Nomination.id == VoteVeto.nomination_id)
        .where(VoteVeto.party_id == party_id)
        .order_by(VoteVeto.id)
    ).all()
    return [{
        "id": veto.id,
        "nomination_id": veto.nomination_id,
        "nomination": nomination.name,
        "reason": veto.reason,
        "by": user.display_name,
        "created_at": veto.created_at.isoformat() if veto.created_at else None,
    } for veto, user, nomination in rows]


def record_veto(db: Session, party: Party, host: User, nomination: Nomination, reason: str) -> VoteVeto:
    text = " ".join((reason or "").split())
    if len(text) < 3:
        raise ValueError("A veto needs a visible reason.")
    if len(text) > 500:
        text = text[:500]
    if party.status != "voting":
        raise ValueError("Voting is already closed.")
    if nomination.party_id != party.id:
        raise ValueError("That target is not on this ballot.")
    row = VoteVeto(party_id=party.id, user_id=host.id, nomination_id=nomination.id, reason=text)
    if nomination.id in vetoed_ids(db, party.id):
        raise ValueError("This target has already been vetoed.")
    db.execute(delete(Vote).where(Vote.party_id == party.id, Vote.nomination_id == nomination.id))
    db.add(row)
    db.add(PartyMessage(
        party_id=party.id, user_id=None, kind="system",
        body=f"{host.display_name} vetoed {nomination.name}. Reason: {text}",
    ))
    return row


def _filters(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raw = [part.strip() for part in raw.split(",") if part.strip()]
    if not isinstance(raw, (list, tuple)):
        raise ValueError("Filters is a list, for example L, R, G, B, Ha.")
    out = []
    for item in raw:
        text = " ".join(str(item).split())
        if not text:
            continue
        if len(text) > 24:
            raise ValueError("Each filter name stays under 24 characters.")
        out.append(text)
    if len(out) > 12:
        raise ValueError("Plan at most 12 filters.")
    return out


def framing_dict(row: FramingLock) -> dict:
    try:
        filters = json.loads(row.filters_json or "[]")
    except json.JSONDecodeError:
        filters = []
    return {
        "version": row.version,
        "ra": row.ra,
        "dec": row.dec,
        "reference_field": row.reference_field,
        "rotation_deg": row.rotation_deg,
        "mosaic_tile": row.mosaic_tile,
        "filters": filters,
        "note": row.note,
        "suggested": True,
        "forced": False,
        "locked": True,
        "tolerance_arcmin": ON_TARGET_ARCMIN,
        "near_arcmin": NEAR_TARGET_ARCMIN,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def framing_state(db: Session, party_id: int) -> dict | None:
    rows = db.scalars(select(FramingLock).where(FramingLock.party_id == party_id).order_by(FramingLock.version)).all()
    if not rows:
        return None
    current = framing_dict(rows[-1])
    current["versions"] = [framing_dict(row) for row in rows]
    current["asiair"] = "read-only"
    current["remote_control"] = False
    return current


def write_framing(db: Session, party: Party, user: User | None, spec: dict, *, announce: bool) -> FramingLock:
    if spec.get("force") or spec.get("command"):
        raise ValueError("Framing is suggested settings. Star Party never sends mount commands.")
    ra, dec = float(spec["ra"]), float(spec["dec"])
    if not (0 <= ra < 360 and -90 <= dec <= 90):
        raise ValueError("RA must be 0–360° and Dec −90–90°.")
    rotation = float(spec.get("rotation_deg") or 0)
    if not -360 <= rotation <= 360:
        raise ValueError("Rotation stays between −360° and 360°.")
    field = " ".join(str(spec.get("reference_field") or "").split())[:160]
    if len(field) < 2:
        raise ValueError("Name the reference field.")
    tile = spec.get("mosaic_tile")
    tile_text = " ".join(str(tile).split())[:80] if tile else None
    filters = _filters(spec.get("filters"))
    current = db.scalar(select(FramingLock.version).where(FramingLock.party_id == party.id)
                        .order_by(FramingLock.version.desc()))
    version = int(current or 0) + 1
    row = FramingLock(
        party_id=party.id,
        version=version,
        ra=ra,
        dec=dec,
        reference_field=field,
        rotation_deg=rotation,
        mosaic_tile=tile_text,
        filters_json=json.dumps(filters),
        note=policy_text(spec.get("note"), 500),
        created_by=user.id if user is not None else None,
    )
    db.add(row)
    if announce:
        filters_bit = f" Filters {', '.join(filters)}." if filters else ""
        tile_bit = f" Mosaic {tile_text}." if tile_text else ""
        db.add(PartyMessage(
            party_id=party.id, user_id=None, kind="system",
            body=framing_lock_chat_body(version, field, ra, dec, rotation, tile_bit, filters_bit),
        ))
    return row


def framing_lock_chat_body(
    version: int,
    field: str,
    ra: float,
    dec: float,
    rotation: float,
    tile_bit: str = "",
    filters_bit: str = "",
) -> str:
    """Full Live Chat announcement. The start must stay visible on Windows and phones."""
    return (
        f"Framing lock v{version} (suggested settings, not a command): {field} · "
        f"RA {ra:.3f}° Dec {dec:+.3f}° · rotation {rotation:.1f}°.{tile_bit}{filters_bit} "
        "The ASIAIR stays read-only."
    )


def shared_sites(db: Session, party: Party) -> list[tuple[float, float]]:
    """Party site first. Otherwise locations members chose to share. Never returned to clients."""
    if party.latitude is not None and party.longitude is not None:
        return [(float(party.latitude), float(party.longitude))]
    sites = []
    rows = db.execute(
        select(User).join(PartyMember, PartyMember.user_id == User.id).where(
            PartyMember.party_id == party.id, PartyMember.left_at.is_(None), active_filter())
    ).all()
    for (user,) in rows:
        if user.latitude is not None and user.longitude is not None:
            sites.append((float(user.latitude), float(user.longitude)))
    return sites


def member_fovs(db: Session, party: Party) -> list[tuple[float, float]]:
    from .rigs import computed
    from .rigs_routes import active_rigs

    ids = [row[0] for row in db.execute(
        select(PartyMember.user_id).where(
            PartyMember.party_id == party.id, PartyMember.left_at.is_(None), active_filter())
    ).all()]
    if party.host_user_id not in ids:
        ids.append(party.host_user_id)
    out = []
    for rig in active_rigs(db, ids).values():
        try:
            spec = json.loads(rig.spec)
            width, height = computed(spec)["fov_deg"]
            out.append((float(width), float(height)))
        except Exception:
            continue
    return out
