"""HTTP and websocket routes for Star Party."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from .db import session

_log = logging.getLogger("starparty.host")
from .models import Nomination, Party, PartyMessage, PartyMute, PartyReport, PartyMember, Rig, User, Vote
from .party_discovery import DISTANCE_BANDS, DistanceMiles, discover_parties, join_summary, rig_fov
from .party_hub import hub
from .party_pins import create_pin, delete_pin, list_pins, require_member as require_pin_member
from .party_logic import (
    CHAT_MAX_LEN,
    allow_chat,
    chat_unread,
    close_voting,
    end_party,
    ensure_party,
    is_muted,
    leaderboard,
    maybe_close_voting,
    message_payload,
    change_target,
    create_party,
    current_party_for,
    open_party,
    party_member,
    party_payload,
    resolve_target_spec,
)
from .pipeline.catalog import BRIGHT_OBJECTS
from .pipeline.grouping import angular_separation_deg
from .security import resolve_user

router = APIRouter()
MATCH_DUP_DEG = 0.3


class NominateBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    ra: float | None = None
    dec: float | None = None


class TargetBody(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    ra: float | None = None
    dec: float | None = None


class CreatePartyBody(BaseModel):
    target: TargetBody | None = None
    name: str | None = Field(default=None, max_length=400)  # trimmed to 60; empty -> "<target> · <date>"
    tz_offset_min: int | None = None  # the device's Date.getTimezoneOffset(): the default name uses its local date
    voting: bool = False  # True: open a vote (the host's pick, if any, is on the ballot with suggestions)
    vote_hours: float = 3.0
    discovery_radius_miles: DistanceMiles | None = None
    reference_rig_id: int | None = Field(default=None, gt=0)
    visibility: str | None = None  # public | invite | unlisted
    max_rigs: int | None = Field(default=None, ge=1, le=500)
    join_approval: bool | None = None
    voting_policy: str | None = Field(default=None, max_length=4000)
    acquisition_policy: str | None = Field(default=None, max_length=4000)
    export_policy: str | None = Field(default=None, max_length=4000)
    tie_break: str | None = None
    session_starts_at: datetime | None = None
    session_ends_at: datetime | None = None
    remote_control: bool | None = None
    max_spectators: int | None = Field(default=None, ge=0, le=500)
    waitlist_enabled: bool | None = None
    cohost_can_approve: bool | None = None
    host_mode: str | None = None  # pc | mobile_2p


class PatchPartyBody(BaseModel):
    target: TargetBody | None = None
    name: str | None = Field(default=None, max_length=400)  # host rename; "" -> back to the default name


class VoteBody(BaseModel):
    nomination_id: int


class ChatBody(BaseModel):
    # Length is checked in _send_chat so the phone gets a readable message, not a 422 list.
    body: str = Field(default="", max_length=20000)
    client_id: str | None = Field(default=None, max_length=64)  # uuid per composed message (resend = same message)


class ReadBody(BaseModel):
    last_id: int | None = None


class LeaveBody(BaseModel):
    remove_subs: bool = False  # default: subs stay in the shared stack


class JoinAccessBody(BaseModel):
    accept_terms: bool = False
    role: str = "contributor"


class AccessBody(BaseModel):
    visibility: str | None = None
    max_rigs: int | None = Field(default=None, ge=1, le=500)
    join_approval: bool | None = None
    voting_policy: str | None = Field(default=None, max_length=4000)
    acquisition_policy: str | None = Field(default=None, max_length=4000)
    export_policy: str | None = Field(default=None, max_length=4000)
    tie_break: str | None = None
    session_starts_at: datetime | None = None
    session_ends_at: datetime | None = None
    remote_control: bool | None = None
    max_spectators: int | None = Field(default=None, ge=0, le=500)
    waitlist_enabled: bool | None = None
    cohost_can_approve: bool | None = None


class RoleBody(BaseModel):
    role: str


class ReviewBody(BaseModel):
    decision: str  # approve | deny
    role: str | None = None


class VetoBody(BaseModel):
    nomination_id: int
    reason: str = ""


class FramingBody(BaseModel):
    ra: float
    dec: float
    reference_field: str = Field(min_length=2, max_length=160)
    rotation_deg: float = 0
    mosaic_tile: str | None = Field(default=None, max_length=80)
    filters: list[str] | None = None
    note: str | None = Field(default=None, max_length=500)
    force: bool = False
    command: bool = False


def _access_fields(body) -> dict:
    keys = (
        "visibility", "max_rigs", "join_approval", "voting_policy", "acquisition_policy",
        "export_policy", "tie_break", "session_starts_at", "session_ends_at", "remote_control",
        "max_spectators", "waitlist_enabled", "cohost_can_approve",
    )
    fields = {key: getattr(body, key) for key in keys if getattr(body, key, None) is not None}
    # Explicit null clears a scheduled start or end. Omitting the key leaves it alone.
    for key in ("session_starts_at", "session_ends_at"):
        if key in body.model_fields_set:
            fields[key] = getattr(body, key)
    return fields


class RsvpBody(BaseModel):
    going: bool | None = None


class LocationBody(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


def _invite_guest(db, viewer) -> bool:
    """A phone that joined with an invite must not be given a party of its own."""
    from sqlalchemy import select

    from .models import Device

    row = db.scalar(select(Device.id).where(Device.user_id == viewer.id, Device.invite_id.is_not(None)))
    return row is not None


def _viewer(db, request: Request, required: bool = False) -> User | None:
    # The party page keeps a revoked guest visible during the undo window.
    # An upload does not: engine current_member leaves grace off.
    return resolve_user(db, request, required=required, grace=True)


def _require_member(db, party: Party, viewer: User | None):
    member = party_member(db, party, viewer)
    if member is None:
        raise HTTPException(status_code=403, detail="Join the party to read and post in its chat.")
    return member


def _party_or_404(db, party_id: int) -> Party:
    party = db.get(Party, party_id)
    if party is None:
        raise HTTPException(status_code=404, detail="No such star party.")
    return maybe_close_voting(db, party)


def _ballot_for_write(db, party_id: int) -> Party:
    # A no-op write serializes ballot mutations on both SQLite and PostgreSQL.
    db.execute(update(Party).where(Party.id == party_id).values(status=Party.status))
    return _party_or_404(db, party_id)


def _members_event(db, party: Party) -> dict:
    """Authoritative membership snapshot pushed to the room: clients replace their member list atomically."""
    from .party_logic import party_members

    members = party_members(db, party)
    from .party_logic import rigs_shooting

    from .party_telemetry import rig_health_for_party

    try:
        rig_health = rig_health_for_party(party)
    except Exception:
        rig_health = []
    return {"type": "members", "party_id": party.id, "members": members, "member_count": len(members),
            "rigs_shooting": rigs_shooting(members), "rig_health": rig_health}


def _publish_since(db, party: Party, since_id: int) -> None:
    """Push rows written by this request (system messages) right away instead of waiting for the pump."""
    rows = db.scalars(select(PartyMessage).where(PartyMessage.party_id == party.id, PartyMessage.id > since_id)
                      .order_by(PartyMessage.id)).all()
    for row in rows:
        if row.id in hub._seen or row.deleted_at is not None:
            continue
        hub._seen.add(row.id)
        hub.publish(party.id, {"type": "chat", "message": message_payload(db, row)})


def _last_message_id(db, party_id: int) -> int:
    return db.scalar(select(PartyMessage.id).where(PartyMessage.party_id == party_id).order_by(PartyMessage.id.desc()).limit(1)) or 0


def _resolve_target(body: NominateBody) -> tuple[str, float, float]:
    if body.ra is not None and body.dec is not None:
        return body.name.strip(), float(body.ra), float(body.dec)
    key = body.name.strip().lower()
    for catalog_name, common, ra, dec in BRIGHT_OBJECTS:
        label = f"{catalog_name} · {common}"
        if key in {catalog_name.lower(), common.lower(), label.lower()}:
            return label, ra, dec
    # Any Messier / NGC / IC object or common name (Nov 21 2026).
    try:
        spec = resolve_target_spec(body.name, None, None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return spec["name"][:120], spec["ra"], spec["dec"]


def _target_spec(body: TargetBody | None) -> dict | None:
    if body is None or (not (body.name or "").strip() and (body.ra is None or body.dec is None)):
        return None
    try:
        return resolve_target_spec(body.name, body.ra, body.dec)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/targets/search")
def search_targets(q: str = "", limit: int = 20):
    """Messier / NGC / IC / common names / 'NGC 7000' / 'RA Dec'. Offline (bundled CDS/SIMBAD snapshot)."""
    from .pipeline import targets

    return {"query": q, "results": targets.search(q, limit=limit), "credit": targets.CREDIT}


@router.post("/api/targets/from-header")
async def target_from_header(file: UploadFile = File(...)):
    """Read RA/Dec from a plate-solved sub (CRVAL or OBJCTRA/OBJCTDEC) and name it from the catalog.

    The file is not stored. Only the header is read.
    """
    from astropy.io import fits

    from .engine.fitsio import describe
    from .pipeline import targets

    raw = await file.read(2_000_000)
    from .engine.frameio import frame_kind, load_frame
    kind = frame_kind(raw[:16])
    if kind is None:
        raise HTTPException(status_code=400, detail="That file is not a FITS, XISF, or TIFF header.")
    try:
        if kind == "fits":
            padded = raw if len(raw) % 2880 == 0 else raw + b" " * (2880 - len(raw) % 2880)
            header = fits.Header.fromstring(padded)
            info = describe(header)
        else:
            rest = await file.read(128 * 1024 * 1024)
            raw = raw + rest
            import tempfile
            suffix = ".xisf" if kind == "xisf" else ".tif"
            with tempfile.NamedTemporaryFile(suffix=suffix) as tmp:
                tmp.write(raw)
                tmp.flush()
                _image, header, info = load_frame(tmp.name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Could not read a RA and Dec from that light-frame header.") from exc
    ra, dec = info.ra, info.dec
    if ra is None or dec is None:
        try:
            ra, dec = float(header["CRVAL1"]), float(header["CRVAL2"])
        except (KeyError, TypeError, ValueError):
            ra = dec = None
    if ra is None or dec is None or not (0 <= float(ra) < 360 and -90 <= float(dec) <= 90):
        raise HTTPException(
            status_code=422,
            detail="This frame has no plate-solve or FITS coordinates (no CRVAL and no OBJCTRA/OBJCTDEC).",
        )
    card = targets.nearest(float(ra), float(dec), radius_deg=1.0)
    label = card["name"] if card else (info.object_name or f"RA {float(ra):.3f} Dec {float(dec):+.3f}")
    return {
        "ra": float(ra), "dec": float(dec), "object_name": info.object_name,
        "name": label, "catalog": card, "credit": targets.CREDIT,
    }


@router.get("/api/targets/guess")
def guess_target(object: str | None = None, plan: str | None = None, folder: str | None = None,
                 filename: str | None = None):
    """Suggest a party target from a FITS OBJECT header, an ASIAIR plan name, a folder or a file name."""
    from .pipeline import targets

    card = targets.guess_from_text(object, plan, folder, filename)
    return {"suggestion": card}


@router.get("/api/host/readiness")
def host_readiness(request: Request):
    """Hardware probe, GPU fallback alert, and the hardware-tiered party size cap."""
    db = session()
    try:
        _viewer(db, request, required=True)
    finally:
        db.close()
    from .host_hardware import host_readiness as probe

    return probe()


@router.post("/api/parties")
def create_new_party(body: CreatePartyBody, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        spec = _target_spec(body.target)
        if spec is None and not body.voting:
            raise HTTPException(status_code=400, detail="Pick a target, or start a vote.")
        field = None
        if body.reference_rig_id is not None:
            rig = db.scalar(select(Rig).where(Rig.id == body.reference_rig_id, Rig.user_id == viewer.id))
            field = rig_fov(rig)
            if field is None:
                raise HTTPException(status_code=400, detail="Select one of your saved imaging rigs.")
        if body.discovery_radius_miles is not None and (viewer.latitude is None or viewer.longitude is None):
            raise HTTPException(status_code=400, detail="Save an observing location before setting a discovery radius.")
        try:
            party = create_party(db, viewer, spec, voting=body.voting, vote_hours=body.vote_hours, name=body.name,
                                 tz_offset_min=body.tz_offset_min, access=_access_fields(body) or None,
                                 discovery_radius_miles=body.discovery_radius_miles, reference_fov=field,
                                 host_mode=body.host_mode)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {**party_payload(db, party, viewer), "is_member": True}
    finally:
        db.close()


@router.patch("/api/parties/{party_id}")
def patch_party(party_id: int, body: PatchPartyBody, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if viewer.id != party.host_user_id:
            raise HTTPException(status_code=403, detail="Only the host can change the party.")
        if body.target is None and body.name is None:
            raise HTTPException(status_code=400, detail="Nothing to change.")
        if body.name is not None:
            from .party_logic import clean_party_name, default_party_name, note_activity

            party.name = clean_party_name(body.name) or default_party_name(db, party)
            note_activity(party)
            db.commit()
            db.refresh(party)
            try:
                hub.publish(party.id, {"type": "party", "event": "renamed", "party_id": party.id, "name": party.name})
            except Exception:
                pass
            if body.target is None:
                return {**party_payload(db, party, viewer), "is_member": True}
        spec = _target_spec(body.target)
        if spec is None:
            raise HTTPException(status_code=400, detail="Pick a target: a catalog name or an RA and Dec.")
        try:
            result = change_target(db, party, viewer, spec)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        payload = party_payload(db, party, viewer)
        try:  # every member's room reloads now (the app reloads on any message), not on its next poll
            # QA B4: the event carries the new (usually empty) stack, so a guest can drop the old preview at once.
            hub.publish(party.id, {"type": "party", "event": "target", "party_id": party.id,
                                   "target_id": party.target_id,
                                   "target": {"name": spec["name"], "ra": spec["ra"], "dec": spec["dec"]},
                                   "stack": payload.get("stack"),
                                   "retired_stacks": [r.get("engine_stack_id") for r in result.get("retired_stacks") or []],
                                   "message": result.get("message")})
        except Exception:
            pass
        return {**payload, "is_member": True, "change": result}
    finally:
        db.close()


@router.get("/api/parties/current")
def current_party(request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=False)
        party = current_party_for(db, viewer)
        if party is None:
            if viewer is None or _invite_guest(db, viewer):
                return {"party": None}
            party = ensure_party(db, viewer)
        else:
            party = maybe_close_voting(db, party)
        return {"party": party_payload(db, party, viewer), "leaderboard": leaderboard(db, party)}
    finally:
        db.close()


@router.get("/api/parties")
def list_parties(request: Request, status: str = "active", q: str = ""):
    """Default (Nov 22 2026): only ACTIVE parties the caller hosts or belongs to (idle ones auto-end first);
    signed out: none. status=open (voting or live), closed, or all: every party, as before.

    Unlisted parties are left out of open, closed, and all, and out of ``q`` search. The caller's own
    active list still includes an unlisted party they host. Open any party by its id."""
    from .models import PartyMember
    from .party_access import active_filter
    from .party_logic import auto_end_if_idle, party_members, stack_activity

    db = session()
    try:
        viewer = _viewer(db, request, required=False)
        from .club_alerts import maybe_dispatch_club_alerts
        maybe_dispatch_club_alerts(db)
        if status == "active":
            if viewer is None:
                return {"parties": []}
            mine_ids = set(db.scalars(select(PartyMember.party_id).where(
                PartyMember.user_id == viewer.id, PartyMember.left_at.is_(None), active_filter())).all())
            rows = db.scalars(select(Party).where(Party.status != "closed",
                                                  (Party.host_user_id == viewer.id) | Party.id.in_(mine_ids or {-1}))
                              .order_by(Party.id.desc())).all()
            activity = stack_activity()
            out = []
            for row in rows:
                from .party_logic import auto_end_after_start
                if auto_end_after_start(db, row) or auto_end_if_idle(db, row, activity):
                    continue
                members = party_members(db, row)
                out.append({**party_payload(db, row, viewer), "is_member": True, "members": members, "member_count": len(members),
                            "rigs_shooting": sum(1 for m in members if m.get("shooting"))})
            return {"parties": out}
        query = select(Party).order_by(Party.id.desc())
        if status == "open":
            query = query.where(Party.status.in_(("voting", "live")))
        elif status == "history":
            if viewer is None:
                return {"parties": []}
            rows = db.scalars(select(Party).where(
                Party.host_user_id == viewer.id, Party.status == "closed").order_by(Party.id.desc())).all()
            out = []
            for row in rows:
                payload = party_payload(db, row, viewer)
                payload["is_member"] = True
                payload["history_label"] = "Downloads expired" if payload.get("downloads_expired") else "Closed"
                out.append(payload)
            return {"parties": out}
        elif status == "closed":
            query = query.where(Party.status == "closed")
        from .party_access import listed

        rows = db.scalars(query).all()
        mine = set()
        if viewer is not None:
            mine = set(db.scalars(select(PartyMember.party_id).where(
                PartyMember.user_id == viewer.id, PartyMember.left_at.is_(None), active_filter())).all())
        needle = (q or "").strip().lower()
        out = []
        for row in rows:
            if not listed(row, viewer, mine):
                continue
            if needle:
                blob = " ".join(str(part) for part in (row.name, row.night_label, row.target_label, row.id) if part)
                if needle not in blob.lower():
                    continue
            payload = party_payload(db, row, viewer)
            members = party_members(db, row)
            payload["is_member"] = bool(viewer and (row.id in mine or row.host_user_id == viewer.id))
            payload["members"] = members
            payload["member_count"] = len(members)
            payload["rigs_shooting"] = sum(1 for m in members if m.get("shooting"))
            out.append(payload)
        return {"parties": out}
    finally:
        db.close()


@router.get("/api/parties/discover")
def discover(request: Request, response: Response, view: Literal["discover", "region", "matches"] = "discover",
             within: int | None = Query(default=None), visibility: Literal["public", "unlisted", "invite"] | None = None,
             matching: bool = False):
    if within is not None and within not in DISTANCE_BANDS:
        raise HTTPException(status_code=422, detail="Select a supported distance band.")
    response.headers["Cache-Control"] = "private, no-store"
    with session() as db:
        from .club_alerts import maybe_dispatch_club_alerts
        maybe_dispatch_club_alerts(db)
        return discover_parties(db, _viewer(db, request), view, within, visibility, matching)


@router.get("/api/parties/{party_id}/join-info")
def get_join_info(party_id: int, request: Request, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    with session() as db:
        viewer = _viewer(db, request)
        party = _party_or_404(db, party_id)
        member = db.scalar(select(PartyMember).where(
            PartyMember.party_id == party.id, PartyMember.user_id == viewer.id,
        )) if viewer is not None else None
        return {"party": join_summary(db, party, viewer, member)}


@router.get("/api/parties/{party_id}")
def get_party(party_id: int, request: Request):
    from .party_logic import party_members

    db = session()
    try:
        viewer = _viewer(db, request, required=False)
        party = _party_or_404(db, party_id)
        member = party_member(db, party, viewer)
        members = party_members(db, party)
        messages = db.scalars(
            select(PartyMessage).where(PartyMessage.party_id == party.id).order_by(PartyMessage.id)
        ).all() if member is not None else []
        rig_health = []
        if member is not None:
            from .party_telemetry import rig_health_for_party
            try:
                rig_health = rig_health_for_party(party)
            except Exception:
                rig_health = []
        return {
            "viewer_id": viewer.id if viewer is not None else None,
            "sync": {"last_message_id": _last_message_id(db, party.id), "member_count": len(members)},
            "party": {
                **party_payload(db, party, viewer),
                "is_member": member is not None,
                "viewer_signed_in": viewer is not None,
                "members": members,
                "member_count": len(members),
                "rigs_shooting": sum(1 for m in members if m.get("shooting")),
                "rig_health": rig_health,
            },
            "members": members,
            "rig_health": rig_health,
            "leaderboard": leaderboard(db, party),
            # Chat is members-only; everyone else sees the room without the conversation.
            "messages": [message_payload(db, message) for message in messages],
            "chat_unread": chat_unread(db, party, member) if member is not None else 0,
        }
    finally:
        db.close()


def _goal_rows(db, party_id: int) -> list[dict]:
    from sqlalchemy import select

    from .models import PartyMember, Rig, RigFilterGoal
    from .party_telemetry import parse_filter_goals

    stored = db.scalars(select(RigFilterGoal).where(RigFilterGoal.party_id == party_id)).all()
    if not stored:
        # 006 stored one map per member. Keep it by attaching it to that member's default rig.
        for member in db.scalars(select(PartyMember).where(PartyMember.party_id == party_id)).all():
            goals = parse_filter_goals(member.filter_goals)
            if not goals:
                continue
            rig = db.scalars(
                select(Rig).where(Rig.user_id == member.user_id, Rig.is_default.is_(True)).order_by(Rig.id)
            ).first()
            if rig is None:
                rig = db.scalars(select(Rig).where(Rig.user_id == member.user_id).order_by(Rig.id)).first()
            if rig is None:
                continue
            db.add(RigFilterGoal(party_id=party_id, rig_id=rig.id, user_id=member.user_id, filter_goals=json.dumps(goals)))
        db.commit()
        stored = db.scalars(select(RigFilterGoal).where(RigFilterGoal.party_id == party_id)).all()
    return [
        {"rig_id": str(row.rig_id), "member_id": str(row.user_id), "goals": parse_filter_goals(row.filter_goals)}
        for row in stored
    ]


def _with_goals(db, party, payload: dict) -> dict:
    from .party_telemetry import apply_filter_goals

    return apply_filter_goals(payload, _goal_rows(db, party.id))


class FilterGoalsBody(BaseModel):
    rig_id: int
    goals: dict[str, float | None] = Field(default_factory=dict)


@router.put("/api/parties/{party_id}/filter-goals")
def set_filter_goals(party_id: int, body: FilterGoalsBody, request: Request):
    """This rig's planned hours per filter. Merges into the saved map. Not an ASIAIR write."""
    from .models import Rig, RigFilterGoal
    from .party_telemetry import merge_filter_goals, parse_filter_goals

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        member = party_member(db, party, viewer)
        if member is None:
            raise HTTPException(status_code=403, detail="Join the party to set filter goals.")
        rig = db.get(Rig, body.rig_id)
        if rig is None or rig.user_id != viewer.id:
            raise HTTPException(status_code=404, detail="No such rig.")
        row = db.scalars(
            select(RigFilterGoal).where(RigFilterGoal.party_id == party.id, RigFilterGoal.rig_id == rig.id)
        ).first()
        try:
            cleaned = merge_filter_goals(parse_filter_goals(row.filter_goals) if row else {}, body.goals)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if row is None:
            row = RigFilterGoal(party_id=party.id, rig_id=rig.id, user_id=viewer.id)
            db.add(row)
        row.filter_goals = json.dumps(cleaned) if cleaned else None
        db.commit()
        return {"rig_id": rig.id, "goals": cleaned}
    finally:
        db.close()


@router.get("/api/parties/{party_id}/telemetry")
def party_live_telemetry(party_id: int, request: Request):
    """Read-only live session for a member. Host disk figures stay on the host route."""
    from .party_telemetry import member_payload

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if party_member(db, party, viewer) is None:
            raise HTTPException(status_code=403, detail="Join the party to see the live session.")
        payload = member_payload(party)
        from .party_failover import is_acting_host

        if party.host_user_id == viewer.id or is_acting_host(party, viewer.id):
            from .party_telemetry import load_party_manifest, storage_bytes
            loaded = load_party_manifest(party.id)
            if loaded is not None:
                raw = storage_bytes(loaded[0])
                payload["storage"] = {**(payload.get("storage") or {}), "used_bytes": raw["used_bytes"], "free_bytes": raw["free_bytes"]}
        from .party_failover import failover_payload

        payload["failover"] = failover_payload(db, party, viewer)
        return _with_goals(db, party, payload)
    finally:
        db.close()


@router.get("/api/parties/{party_id}/timeline")
def party_contributor_timeline(party_id: int, request: Request):
    """Per-rig exposure timeline from frames the stacker already stored."""
    from .party_timeline import party_timeline

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if party_member(db, party, viewer) is None:
            raise HTTPException(status_code=403, detail="Join the party to see the live session.")
        return party_timeline(party)
    finally:
        db.close()


@router.post("/api/parties/{party_id}/nominations")
def nominate(party_id: int, body: NominateBody, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _ballot_for_write(db, party_id)
        if party.status != "voting":
            raise HTTPException(status_code=400, detail="Voting is closed.")
        _require_right(db, party, viewer, "nominate")
        name, ra, dec = _resolve_target(body)
        existing = db.scalars(select(Nomination).where(Nomination.party_id == party.id)).all()
        for item in existing:
            if angular_separation_deg(ra, dec, item.ra, item.dec) < MATCH_DUP_DEG:
                raise HTTPException(status_code=409, detail="That target is already on the list.")
        db.add(Nomination(party_id=party.id, user_id=viewer.id, name=name, ra=ra, dec=dec))
        db.commit()
        return party_payload(db, party, viewer)
    finally:
        db.close()


@router.post("/api/parties/{party_id}/votes")
def cast_vote(party_id: int, body: VoteBody, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _ballot_for_write(db, party_id)
        if party.status != "voting":
            raise HTTPException(status_code=400, detail="Voting is closed.")
        _require_right(db, party, viewer, "vote")
        nomination = db.get(Nomination, body.nomination_id)
        if nomination is None or nomination.party_id != party.id:
            raise HTTPException(status_code=404, detail="That target is not on tonight's list.")
        from .party_access import vetoed_ids

        if nomination.id in vetoed_ids(db, party.id):
            raise HTTPException(status_code=409, detail="That target has been vetoed.")
        existing = db.scalar(select(Vote).where(Vote.party_id == party.id, Vote.user_id == viewer.id))
        if existing:
            existing.nomination_id = nomination.id
        else:
            db.add(Vote(party_id=party.id, user_id=viewer.id, nomination_id=nomination.id))
        db.commit()
        return party_payload(db, party, viewer)
    finally:
        db.close()


@router.post("/api/parties/{party_id}/close-voting")
def close_now(party_id: int, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _ballot_for_write(db, party_id)
        if viewer.id != party.host_user_id:
            raise HTTPException(status_code=403, detail="Only the host can close voting.")
        try:
            close_voting(db, party)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return party_payload(db, party, viewer)
    finally:
        db.close()


@router.delete("/api/parties/{party_id}")
def delete_party(party_id: int, request: Request):
    from .party_logic import delete_empty_party

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        try:
            delete_empty_party(db, party, viewer)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"ok": True, "id": party_id}
    finally:
        db.close()


@router.post("/api/parties/{party_id}/end")
def end_now(party_id: int, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if not _may_close(db, party, viewer):
            raise HTTPException(status_code=403, detail="Only the host or a co-host can close the party.")
        was_closed = party.status == "closed"
        end_party(db, party)
        if not was_closed:
            _finalize_leaderboard(db, party)
        return party_payload(db, party, viewer)
    finally:
        db.close()


def _require_recap_access(db, party: Party, viewer: User) -> None:
    from .party_recap import may_fetch_recap

    if may_fetch_recap(db, party, viewer):
        return
    raise HTTPException(status_code=403, detail="Join the party to open its recap card.")


@router.get("/api/parties/{party_id}/recap")
def get_recap(party_id: int, request: Request):
    from .party_recap import load_or_generate, public_recap_payload

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        _require_recap_access(db, party, viewer)
        if party.status != "closed":
            raise HTTPException(status_code=409, detail="Close the party to open its recap card.")
        load_or_generate(db, party)
        return public_recap_payload(db, party)
    finally:
        db.close()


@router.get("/api/parties/{party_id}/recap.png")
def get_recap_png(party_id: int, request: Request):
    from .party_recap import load_or_generate

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        _require_recap_access(db, party, viewer)
        if party.status != "closed":
            raise HTTPException(status_code=409, detail="Close the party to open its recap card.")
        png = load_or_generate(db, party)
        filename = f"star-party-{party.id}-recap.png"
        return Response(
            content=png,
            media_type="image/png",
            headers={
                "Content-Disposition": f'inline; filename="{filename}"',
                "Cache-Control": "private, max-age=60",
            },
        )
    finally:
        db.close()


@router.post("/api/parties/{party_id}/recap")
def rebuild_recap(party_id: int, request: Request):
    from .party_recap import generate_and_store, public_recap_payload

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if not _may_close(db, party, viewer):
            raise HTTPException(status_code=403, detail="Only the host or a co-host can rebuild the recap card.")
        if party.status != "closed":
            raise HTTPException(status_code=409, detail="Close the party to open its recap card.")
        generate_and_store(db, party)
        return public_recap_payload(db, party)
    finally:
        db.close()


def _may_close(db, party: Party, viewer: User) -> bool:
    """The host, including a host who is the only member, or an active co-host."""
    from .party_access import allows, effective_role, is_active_member

    if viewer.id == party.host_user_id:
        return True
    member = party_member(db, party, viewer)
    if not is_active_member(member):
        return False
    return allows(effective_role(party, member, viewer.id), "end")


@router.post("/api/parties/{party_id}/reopen")
def reopen_now(party_id: int, request: Request):
    from .party_logic import reopen_party

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if not _may_close(db, party, viewer):
            raise HTTPException(status_code=403, detail="Only the host or a co-host can reopen the party.")
        try:
            reopen_party(db, party)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return party_payload(db, party, viewer)
    finally:
        db.close()


@router.post("/api/parties/{party_id}/ingest")
def select_ingest(party_id: int, request: Request):
    """The host picks which open party the ASIAIR feeds. Closing one does not switch to another."""
    from .party_logic import set_ingest_party

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        from .party_failover import is_acting_host

        if viewer.id != party.host_user_id and not is_acting_host(party, viewer.id):
            raise HTTPException(status_code=403, detail="Only the host can choose which party the ASIAIR feeds.")
        try:
            set_ingest_party(db, party)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return party_payload(db, party, viewer)
    finally:
        db.close()


def _require_right(db, party: Party, viewer: User, right: str) -> None:
    from .party_access import allows, effective_role

    member = party_member(db, party, viewer)
    if member is None:
        raise HTTPException(status_code=403, detail="Join the party first.")
    from .party_access import operating_role

    role = operating_role(party, member, viewer.id)
    if right == "approve" and role == "co-host" and getattr(party, "cohost_can_approve", True) is False:
        raise HTTPException(status_code=403, detail="The host has not let co-hosts approve joiners.")
    if not allows(role, right):
        from .party_access import _RIGHT_DENIED

        raise HTTPException(status_code=403, detail=_RIGHT_DENIED.get(right, "Your role can't do that."))


@router.post("/api/parties/{party_id}/join")
def join_now(party_id: int, request: Request, body: JoinAccessBody | None = None):
    from .party_logic import join_party

    body = body or JoinAccessBody()
    with session() as db:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if party.status == "closed":
            raise HTTPException(status_code=409, detail="This party is over.")
        before = party_member(db, party, viewer)
        since = _last_message_id(db, party.id)
        try:
            member = join_party(db, party, viewer, accept_terms=body.accept_terms, role=body.role)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        pending = (member.join_status or "active") != "active"
        if before is None and not pending and viewer.id != party.host_user_id:
            db.add(PartyMessage(party_id=party.id, user_id=None, kind="system", body=f"{viewer.display_name} joined the party."))
            db.commit()
        if pending and (before is None or (before.join_status or "") != "pending"):
            from .club_alerts import notify_join_request
            notify_join_request(db, party, viewer)
        out = {"party_id": party.id, "user_id": viewer.id, "joined_at": member.joined_at.isoformat(),
               "status": member.join_status or "active", "role": member.role or "contributor"}
        event = _members_event(db, party)
        out["members"] = event["members"]
        out["member_count"] = event["member_count"]
        _publish_since(db, party, since)
    hub.publish(party_id, event)
    return out


@router.post("/api/parties/{party_id}/rsvp")
def rsvp_party(party_id: int, request: Request, body: RsvpBody | None = None):
    from .party_rsvp import set_rsvp

    body = body or RsvpBody()
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        try:
            return set_rsvp(db, party, viewer, going=body.going)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    finally:
        db.close()


@router.patch("/api/parties/{party_id}/access")
def patch_access(party_id: int, body: AccessBody, request: Request):
    from .party_access import apply_access, others_have_joined

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if viewer.id != party.host_user_id:
            raise HTTPException(status_code=403, detail="Only the host can change party access.")
        fields = _access_fields(body)
        # Empty string clears a policy. Distinguish "not sent" (None) from "clear" ("").
        for key in ("voting_policy", "acquisition_policy", "export_policy"):
            if key in body.model_fields_set:
                fields[key] = getattr(body, key)
        if not fields:
            raise HTTPException(status_code=400, detail="Nothing to change.")
        try:
            apply_access(party, fields, locked=others_have_joined(db, party))
        except ValueError as exc:
            code = 409 if "before anyone joins" in str(exc) else 400
            raise HTTPException(status_code=code, detail=str(exc)) from exc
        from .party_logic import note_activity
        note_activity(party)
        db.commit()
        db.refresh(party)
        return {**party_payload(db, party, viewer), "is_member": True}
    finally:
        db.close()


@router.post("/api/parties/{party_id}/members/{user_id}/role")
def set_member_role(party_id: int, user_id: int, body: RoleBody, request: Request):
    from .models import PartyMember
    from .party_access import IMAGING_ROLES, allows, capacity_of, effective_role, imaging_count

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        _require_right(db, party, viewer, "approve")
        role = (body.role or "").strip().lower()
        if role not in {"co-host", "contributor", "spectator"}:
            raise HTTPException(status_code=400, detail="Role is co-host, contributor, or spectator.")
        actor = effective_role(party, party_member(db, party, viewer), viewer.id)
        previous_guess = None
        target_member = db.scalar(select(PartyMember).where(PartyMember.party_id == party.id, PartyMember.user_id == user_id,
                                                           PartyMember.left_at.is_(None)))
        if target_member is not None:
            previous_guess = effective_role(party, target_member, user_id)
        if (role == "co-host" or previous_guess == "co-host") and not allows(actor, "settings"):
            raise HTTPException(status_code=403, detail="Only the host can name or remove a co-host.")
        if user_id == party.host_user_id:
            raise HTTPException(status_code=403, detail="The host keeps the host role.")
        member = db.scalar(select(PartyMember).where(PartyMember.party_id == party.id, PartyMember.user_id == user_id,
                                                     PartyMember.left_at.is_(None)))
        if member is None or (member.join_status or "active") != "active":
            raise HTTPException(status_code=404, detail="That person is not in the party.")
        previous = effective_role(party, member, user_id)
        if role in IMAGING_ROLES and previous not in IMAGING_ROLES and imaging_count(db, party) >= capacity_of(party):
            raise HTTPException(status_code=409, detail=f"This party is at capacity ({capacity_of(party)} imaging rigs).")
        member.role = role
        user = db.get(User, user_id)
        db.add(PartyMessage(party_id=party.id, user_id=None, kind="system",
                            body=f"{viewer.display_name} set {user.display_name if user else 'a member'} to {role}."))
        db.commit()
        try:
            from .party_replica import write_replica

            write_replica(db, party)
            db.commit()
        except Exception:
            pass
        return party_payload(db, party, viewer)
    finally:
        db.close()


class HeartbeatBody(BaseModel):
    timeout_s: int | None = Field(default=None, ge=5, le=3600)


class FailoverBody(BaseModel):
    user_id: int | None = None


@router.post("/api/parties/{party_id}/heartbeat")
def party_heartbeat(party_id: int, request: Request, body: HeartbeatBody | None = None):
    from .party_failover import stamp_heartbeat

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if body is not None and body.timeout_s is not None:
            if viewer.id != party.host_user_id:
                raise HTTPException(status_code=403, detail="Only the host can set the heartbeat timeout.")
            party.heartbeat_timeout_s = int(body.timeout_s)
        try:
            state = stamp_heartbeat(db, party, viewer)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {"ok": True, "failover": state, "party": party_payload(db, party, viewer)}
    finally:
        db.close()


@router.get("/api/parties/{party_id}/failover")
def party_failover_state(party_id: int, request: Request):
    from .party_failover import failover_payload, maybe_failover

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if party_member(db, party, viewer) is None:
            raise HTTPException(status_code=403, detail="Join the party to see host status.")
        try:
            maybe_failover(db, party)
            db.refresh(party)
        except Exception:
            db.rollback()
            party = _party_or_404(db, party_id)
        return failover_payload(db, party, viewer)
    finally:
        db.close()


@router.post("/api/parties/{party_id}/failover")
def party_failover_takeover(party_id: int, request: Request, body: FailoverBody | None = None):
    from .party_failover import promote_takeover

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if party_member(db, party, viewer) is None:
            raise HTTPException(status_code=403, detail="Join the party first.")
        try:
            state = promote_takeover(
                db, party, viewer, reason="manual",
                cohost_id=body.user_id if body is not None else None,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"ok": True, "failover": state, "party": party_payload(db, party, viewer)}
    finally:
        db.close()


@router.post("/api/parties/{party_id}/handback")
def party_handback(party_id: int, request: Request):
    from .party_failover import handback

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        try:
            state = handback(db, party, viewer)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {"ok": True, "failover": state, "party": party_payload(db, party, viewer)}
    finally:
        db.close()


@router.get("/api/parties/{party_id}/replica")
def party_replica(party_id: int, request: Request):
    from .party_access import effective_role
    from .party_failover import is_acting_host
    from .party_replica import resume_plan, write_replica

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        member = party_member(db, party, viewer)
        if member is None:
            raise HTTPException(status_code=403, detail="Join the party to sync the stack.")
        role = effective_role(party, member, viewer.id)
        if role not in {"host", "co-host"} and not is_acting_host(party, viewer.id):
            raise HTTPException(status_code=403, detail="Only the host or a co-host can sync the stack.")
        snapshot = write_replica(db, party)
        db.commit()
        return {"replica": snapshot, "resume": resume_plan(snapshot)}
    finally:
        db.close()


@router.post("/api/parties/{party_id}/replica/resume")
def party_replica_resume(party_id: int, request: Request):
    """Idempotent resume plan: already-stacked hashes stay stacked; members stay joined."""
    from .party_access import effective_role
    from .party_failover import is_acting_host
    from .party_replica import resume_plan, write_replica

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        member = party_member(db, party, viewer)
        if member is None:
            raise HTTPException(status_code=403, detail="Join the party to resume the stack.")
        role = effective_role(party, member, viewer.id)
        if role not in {"host", "co-host"} and not is_acting_host(party, viewer.id):
            raise HTTPException(status_code=403, detail="Only the host or a co-host can resume the stack.")
        snapshot = write_replica(db, party)
        db.commit()
        plan = resume_plan(snapshot)
        return {"ok": True, "resume": plan, "replica_revision": snapshot.get("revision"), "rejoin_required": False}
    finally:
        db.close()


@router.get("/api/parties/{party_id}/join-requests/{user_id}/rig")
def join_request_rig(party_id: int, user_id: int, request: Request):
    """Host / co-host: the waiting person's active rig next to the host's, with the scale / field disparity.
    Mixing wide and narrow rigs is always allowed; this only shows the gap."""
    from .join_profile import rig_compare
    from .models import PartyMember

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        _require_right(db, party, viewer, "approve")
        member = db.scalar(select(PartyMember).where(PartyMember.party_id == party.id, PartyMember.user_id == user_id))
        if member is None or (member.join_status or "") != "pending":
            raise HTTPException(status_code=404, detail="No one is waiting with that id.")
        user = db.get(User, user_id)
        return {**rig_compare(db, party, user_id), "display_name": user.display_name if user else None}
    finally:
        db.close()


@router.post("/api/parties/{party_id}/members/{user_id}/review")
def review_join(party_id: int, user_id: int, body: ReviewBody, request: Request):
    from .models import PartyMember, utcnow
    from .party_access import IMAGING_ROLES, capacity_of, effective_role, imaging_count

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        _require_right(db, party, viewer, "approve")
        decision = (body.decision or "").strip().lower()
        if decision not in {"approve", "deny"}:
            raise HTTPException(status_code=400, detail="Decision is approve or deny.")
        member = db.scalar(select(PartyMember).where(PartyMember.party_id == party.id, PartyMember.user_id == user_id))
        if member is None or (member.join_status or "") != "pending":
            raise HTTPException(status_code=404, detail="No one is waiting with that id.")
        user = db.get(User, user_id)
        if decision == "deny":
            member.join_status = "denied"
            member.left_at = utcnow()
            db.add(PartyMessage(party_id=party.id, user_id=None, kind="system",
                                body=f"{viewer.display_name} declined {user.display_name if user else 'a request'}."))
            db.commit()
            return {"status": "denied", "user_id": user_id}
        role = (body.role or member.role or "contributor").strip().lower()
        if role not in {"co-host", "contributor", "spectator"}:
            raise HTTPException(status_code=400, detail="Role is co-host, contributor, or spectator.")
        if role == "co-host" and viewer.id != party.host_user_id:
            raise HTTPException(status_code=403, detail="Only the host can name a co-host.")
        previous = effective_role(party, member, user_id)
        if role in IMAGING_ROLES and previous not in IMAGING_ROLES and imaging_count(db, party) >= capacity_of(party):
            raise HTTPException(status_code=409, detail=f"This party is at capacity ({capacity_of(party)} imaging rigs).")
        # A pending contributor is not imaging yet, so capacity counts the people already in.
        if role in IMAGING_ROLES and imaging_count(db, party) >= capacity_of(party):
            raise HTTPException(status_code=409, detail=f"This party is at capacity ({capacity_of(party)} imaging rigs).")
        from .mobile_host import assert_member_slot

        try:
            assert_member_slot(db, party, already_active=False)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        member.role = role
        member.join_status = "active"
        member.left_at = None
        name = user.display_name if user else "A member"
        db.add(PartyMessage(party_id=party.id, user_id=None, kind="system", body=f"{name} joined the party as {role}."))
        db.commit()
        return {"status": "active", "role": role, "user_id": user_id}
    finally:
        db.close()


@router.post("/api/parties/{party_id}/veto")
def veto_nomination(party_id: int, body: VetoBody, request: Request):
    from .party_access import record_veto

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _ballot_for_write(db, party_id)
        if viewer.id != party.host_user_id:
            raise HTTPException(status_code=403, detail="Only the host can veto, and only with a reason.")
        nomination = db.get(Nomination, body.nomination_id)
        if nomination is None or nomination.party_id != party.id:
            raise HTTPException(status_code=404, detail="That target is not on tonight's list.")
        try:
            record_veto(db, party, viewer, nomination, body.reason)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        db.commit()
        return party_payload(db, party, viewer)
    finally:
        db.close()


@router.get("/api/parties/{party_id}/framing")
def get_framing(party_id: int, request: Request):
    from .party_access import framing_state

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if party_member(db, party, viewer) is None:
            raise HTTPException(status_code=403, detail="Join the party to see the framing lock.")
        state = framing_state(db, party.id)
        return {"framing": state, "suggested": True, "forced": False, "asiair": "read-only", "remote_control": False,
                "viewer_id": viewer.id if viewer else None}
    finally:
        db.close()


@router.post("/api/parties/{party_id}/framing")
def post_framing(party_id: int, body: FramingBody, request: Request):
    from .party_access import write_framing

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if viewer.id != party.host_user_id:
            raise HTTPException(status_code=403, detail="Only the host can change the framing lock.")
        if party.status == "closed":
            raise HTTPException(status_code=409, detail="This party is over.")
        try:
            write_framing(db, party, viewer, body.model_dump(), announce=True)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        db.commit()
        db.refresh(party)
        return party_payload(db, party, viewer)
    finally:
        db.close()


@router.post("/api/parties/{party_id}/publish")
def publish_party(party_id: int, request: Request):
    """Record that this role may publish. Does not run a pipeline or talk to a mount."""
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        _require_right(db, party, viewer, "publish")
        db.add(PartyMessage(
            party_id=party.id, user_id=None, kind="system",
            body=f"{viewer.display_name} published under the export terms. The ASIAIR stays read-only.",
        ))
        db.commit()
        return {"ok": True, "remote_control": False, "asiair": "read-only"}
    finally:
        db.close()


@router.post("/api/parties/{party_id}/leave")
def leave_now(party_id: int, request: Request, body: LeaveBody | None = None):
    from .party_logic import leave_party

    body = body or LeaveBody()
    with session() as db:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        since = _last_message_id(db, party.id)
        result = leave_party(db, party, viewer, remove_subs=body.remove_subs)
        event = _members_event(db, party)
        result = {**result, "members": event["members"], "member_count": event["member_count"]}
        _publish_since(db, party, since)
        viewer_id = viewer.id
    hub.publish(party_id, event)
    # The leaver's open sockets (every tab / device) stop receiving the room now: 4403, like a non-member.
    hub.publish_kick(party_id, viewer_id)
    return result


@router.get("/api/parties/{party_id}/messages")
def list_messages(party_id: int, request: Request, after_id: int = 0, limit: int = 0, tail: int = 0):
    """Members-only chat history, ascending by id (the id is the sync key).

    - no params: everything (legacy);
    - ``?after_id=N&limit=L``: catch-up, the next L (<= 200) messages after N;
    - ``?tail=T``: the newest T (<= 200) messages, the authoritative window a client reconciles against.
    ``deleted_ids`` lists deleted ids in the returned window plus every deletion after ``after_id``, so a client that
    missed a delete event converges.
    """
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        member = _require_member(db, party, viewer)
        q = select(PartyMessage).where(PartyMessage.party_id == party.id)
        if tail:
            n = max(1, min(int(tail), 200))
            rows = list(reversed(db.scalars(q.order_by(PartyMessage.id.desc()).limit(n)).all()))
        elif after_id or limit:
            n = max(1, min(int(limit or 200), 200))
            rows = db.scalars(q.where(PartyMessage.id > max(0, int(after_id))).order_by(PartyMessage.id).limit(n)).all()
        else:
            rows = db.scalars(q.order_by(PartyMessage.id)).all()
        deleted = {row.id for row in rows if row.deleted_at is not None}
        lo = rows[0].id if rows else (after_id or 0)
        # deletions of older rows the client already holds (recent moderation)
        deleted.update(db.scalars(select(PartyMessage.id).where(PartyMessage.party_id == party.id,
                                                              PartyMessage.deleted_at.is_not(None),
                                                              PartyMessage.id >= max(0, lo - 200))).all())
        return {
            "messages": [message_payload(db, row) for row in rows],
            "last_id": _last_message_id(db, party.id),
            "deleted_ids": sorted(int(i) for i in deleted),
            "unread": chat_unread(db, party, member) if member is not None else 0,
            "max_length": CHAT_MAX_LEN,
            "can_post": party.status != "closed" and not is_muted(db, party.id, viewer.id),
        }
    finally:
        db.close()


def _age_seconds(ts) -> float:
    from datetime import datetime, timezone
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - ts).total_seconds()


import threading as _threading
_chat_locks: dict[int, _threading.Lock] = {}
_chat_locks_guard = _threading.Lock()


def _chat_lock(user_id: int) -> _threading.Lock:
    with _chat_locks_guard:
        return _chat_locks.setdefault(user_id, _threading.Lock())


LEGACY_SAME_TEXT_S = 15


def _send_chat(db, party: Party, viewer: User, body: str, client_id: str | None = None) -> dict:
    with _chat_lock(viewer.id):  # serialises a person's own sends, so a double tap is caught below
        return _send_chat_locked(db, party, viewer, body, client_id)


def _send_chat_locked(db, party: Party, viewer: User, body: str, client_id: str | None = None) -> dict:
    if party.status == "closed":
        raise HTTPException(status_code=400, detail="This party is in the archive. Chat is closed.")
    _require_member(db, party, viewer)
    if is_muted(db, party.id, viewer.id):
        raise HTTPException(status_code=403, detail="The host muted you for this party.")
    text = (body or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Write a message first.")
    if len(text) > CHAT_MAX_LEN:
        raise HTTPException(status_code=400, detail=f"Keep messages under {CHAT_MAX_LEN} characters ({len(text)} now).")
    client_id = (client_id or "").strip()[:64] or None
    if client_id:  # the same composed message sent again (retap after a reconnect, a retry): any age
        same = db.scalar(select(PartyMessage).where(PartyMessage.party_id == party.id, PartyMessage.user_id == viewer.id,
                                                    PartyMessage.client_id == client_id))
        if same is not None:
            return message_payload(db, same)
    # The same text from the same person within a few seconds is a double tap or a retry (older apps send no
    # client_id): return the message already stored instead of posting it again.
    recent = db.scalar(select(PartyMessage).where(PartyMessage.party_id == party.id, PartyMessage.user_id == viewer.id,
                                                  PartyMessage.kind == "chat", PartyMessage.deleted_at.is_(None))
                       .order_by(PartyMessage.id.desc()).limit(1))
    # QA e8cd59c P3: only for a message WITHOUT a client_id (a distinct client_id is a new message even with the same
    # text), and a little longer than a double tap (a legacy retap after a reconnect came at ~6 s).
    if client_id is None and recent is not None and recent.body == text and _age_seconds(recent.created_at) < LEGACY_SAME_TEXT_S:
        return message_payload(db, recent)
    if not allow_chat(viewer.id):
        raise HTTPException(status_code=429, detail="Slow down a little. Five messages every twenty seconds.")
    message = PartyMessage(party_id=party.id, user_id=viewer.id, kind="chat", body=text, client_id=client_id)
    db.add(message)
    db.commit()
    db.refresh(message)
    payload = {"type": "chat", "message": message_payload(db, message)}
    hub._seen.add(message.id)
    hub.publish(party.id, payload)
    return payload["message"]


@router.post("/api/parties/{party_id}/messages")
def post_message(party_id: int, body: ChatBody, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        return _send_chat(db, party, viewer, body.body, body.client_id)
    finally:
        db.close()


@router.get("/api/parties/{party_id}/chat")
def chat_list(party_id: int, request: Request, after: int = 0, limit: int = 100):
    """Members-only chat feed. Poll with ?after=<last id> every few seconds."""
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        member = _require_member(db, party, viewer)
        limit = max(1, min(limit, 200))
        q = select(PartyMessage).where(PartyMessage.party_id == party.id)
        if after:
            rows = db.scalars(q.where(PartyMessage.id > after).order_by(PartyMessage.id).limit(limit)).all()
        else:
            rows = list(reversed(db.scalars(q.order_by(PartyMessage.id.desc()).limit(limit)).all()))
        last = db.scalar(select(PartyMessage.id).where(PartyMessage.party_id == party.id).order_by(PartyMessage.id.desc()).limit(1))
        return {
            "messages": [message_payload(db, row) for row in rows],
            "last_id": last or 0,
            "unread": chat_unread(db, party, member),
            "last_read_id": member.last_read_message_id or 0,
            "max_length": CHAT_MAX_LEN,
            "can_post": party.status != "closed" and not is_muted(db, party.id, viewer.id),
        }
    finally:
        db.close()


@router.post("/api/parties/{party_id}/chat")
def chat_post(party_id: int, body: ChatBody, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        message = _send_chat(db, party, viewer, body.body, body.client_id)
        member = party_member(db, party, viewer)
        if member is not None:
            member.last_read_message_id = max(member.last_read_message_id or 0, message["id"])
            db.commit()
        return message
    finally:
        db.close()


@router.post("/api/parties/{party_id}/chat/read")
def chat_read(party_id: int, request: Request, body: ReadBody | None = None):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        member = _require_member(db, party, viewer)
        newest = db.scalar(select(PartyMessage.id).where(PartyMessage.party_id == party.id).order_by(PartyMessage.id.desc()).limit(1)) or 0
        upto = min(body.last_id, newest) if body and body.last_id is not None else newest
        member.last_read_message_id = max(member.last_read_message_id or 0, upto)
        db.commit()
        return {"last_read_id": member.last_read_message_id, "unread": chat_unread(db, party, member)}
    finally:
        db.close()


@router.get("/api/parties/{party_id}/chat/unread")
def chat_unread_count(party_id: int, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        member = _require_member(db, party, viewer)
        return {"unread": chat_unread(db, party, member)}
    finally:
        db.close()


@router.post("/api/parties/{party_id}/messages/{message_id}/report")
def report_message(party_id: int, message_id: int, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        message = db.get(PartyMessage, message_id)
        if message is None or message.party_id != party_id or message.kind != "chat":
            raise HTTPException(status_code=404, detail="No such message.")
        if message.user_id == viewer.id:
            raise HTTPException(status_code=400, detail="You cannot report your own message.")
        existing = db.scalar(
            select(PartyReport).where(PartyReport.message_id == message.id, PartyReport.user_id == viewer.id)
        )
        if existing is None:
            db.add(PartyReport(party_id=party_id, message_id=message.id, user_id=viewer.id))
            db.commit()
        return {"ok": True}
    finally:
        db.close()


@router.delete("/api/parties/{party_id}/messages/{message_id}")
def delete_message(party_id: int, message_id: int, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if viewer.id != party.host_user_id:
            raise HTTPException(status_code=403, detail="Only the host can delete a message.")
        from .models import utcnow

        message = db.get(PartyMessage, message_id)
        if message is None or message.party_id != party.id:
            raise HTTPException(status_code=404, detail="No such message.")
        message.deleted_at = utcnow()
        db.commit()
        hub._deleted.add(message.id)
        hub.publish(party.id, {"type": "delete", "party_id": party.id, "id": message.id})
        return {"ok": True}
    finally:
        db.close()


@router.post("/api/parties/{party_id}/mute/{user_id}")
def mute_user(party_id: int, user_id: int, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if viewer.id != party.host_user_id:
            raise HTTPException(status_code=403, detail="Only the host can mute someone.")
        if user_id == party.host_user_id:
            raise HTTPException(status_code=400, detail="The host stays in the conversation.")
        if not is_muted(db, party.id, user_id):
            since = _last_message_id(db, party.id)
            db.add(PartyMute(party_id=party.id, user_id=user_id))
            person = db.get(User, user_id)
            db.add(
                PartyMessage(
                    party_id=party.id,
                    user_id=None,
                    kind="system",
                    body=f"{person.display_name if person else 'A member'} was muted by the host.",
                )
            )
            db.commit()
            _publish_since(db, party, since)
            hub.publish(party.id, {"type": "muted", "party_id": party.id, "user_id": user_id})
        return {"ok": True}
    finally:
        db.close()


def _finalize_leaderboard(db, party) -> None:
    """Party end (step 8): ratings re-computed once against the whole night, marked final, podium in the chat."""
    from .leaderboard import final_rerate_party, podium_line
    try:
        if final_rerate_party(party.id):
            line = podium_line(db, party)
            if line:
                db.add(PartyMessage(party_id=party.id, user_id=None, kind="system", body=line))
                db.commit()
    except Exception:
        import logging
        logging.getLogger(__name__).exception("final leaderboard for party %s failed", party.id)


def _board_party(db, request, party_id):
    viewer = _viewer(db, request, required=True)
    party = _party_or_404(db, party_id)
    return viewer, party


@router.get("/api/parties/{party_id}/leaderboard")
def party_leaderboard(party_id: int, request: Request):
    """Tonight's ranking (screen 22): points = minutes x stars, one ranking."""
    from .leaderboard import party_board
    db = session()
    try:
        viewer, party = _board_party(db, request, party_id)
        board = party_board(db, party)
        for r in board["rows"]:
            r["is_you"] = r["member"] == str(viewer.id)
        return board
    finally:
        db.close()


@router.get("/api/parties/{party_id}/leaderboard/{member_id}/subs")
def party_leaderboard_subs(party_id: int, member_id: int, request: Request, sort: str = "newest"):
    """One member's score and every sub with its stars and points (screen 23)."""
    from .leaderboard import member_subs
    db = session()
    try:
        viewer, party = _board_party(db, request, party_id)
        if sort not in ("newest", "best"):
            raise HTTPException(status_code=422, detail="sort must be newest or best")
        out = member_subs(db, party, member_id, sort)
        out["is_you"] = viewer.id == member_id
        return out
    finally:
        db.close()


@router.get("/api/leaderboard/alltime")
def leaderboard_alltime(request: Request):
    """All-time (screen 25): members of your parties, every party summed, in hours."""
    from .leaderboard import alltime
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        return alltime(db, viewer)
    finally:
        db.close()


@router.get("/api/parties/{party_id}/members/{user_id}/rig")
def member_rig_sheet(party_id: int, user_id: int, request: Request):
    """Member rig sheet (rig-avatars screen 02 / 10): their active rig (photo, gear, image scale + FOV), calibration
    badges and this party's subs / minutes. Party members only; the rig id is never exposed."""
    from .party_logic import engine_member_stats, party_members

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if party_member(db, party, viewer) is None and viewer.id != party.host_user_id:
            raise HTTPException(status_code=403, detail="Join the party to see its members' rigs.")
        entry = next((m for m in party_members(db, party) if m["id"] == user_id), None)
        if entry is None:
            raise HTTPException(status_code=404, detail="Not a member of this party.")
        return {**entry, "is_you": viewer.id == user_id, "party": engine_member_stats(party.id, user_id)}
    finally:
        db.close()


@router.put("/api/me/location")
def save_location(body: LocationBody, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        viewer.latitude = body.latitude
        viewer.longitude = body.longitude
        from .bortle import bortle_card, on_location_saved

        on_location_saved(viewer)
        db.commit()
        return {"latitude": viewer.latitude, "longitude": viewer.longitude, "bortle": bortle_card(viewer)}
    finally:
        db.close()


class SiteBody(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    elevation_m: float | None = Field(default=None, ge=-500, le=9000)


class SessionBortleBody(BaseModel):
    bortle: int | None = None


@router.patch("/api/parties/{party_id}/site")
def patch_party_site(party_id: int, body: SiteBody, request: Request):
    """Host sets the party's own site. Sky Checker uses this, not a member's home."""
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if viewer.id != party.host_user_id:
            raise HTTPException(status_code=403, detail="Only the host can set the party site.")
        party.site_name = (body.name or "").strip()[:80] or None
        party.latitude = body.latitude
        party.longitude = body.longitude
        party.elevation_m = body.elevation_m
        db.commit()
        db.refresh(party)
        from .party_logic import party_payload
        return {"site": party_payload(db, party, viewer)["site"]}
    finally:
        db.close()


@router.patch("/api/parties/{party_id}/me/bortle")
def patch_session_bortle(party_id: int, body: SessionBortleBody, request: Request):
    """A dark-site class for this party only. Null clears it and the profile class shows again."""
    from .models import PartyMember

    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        member = party_member(db, party, viewer)
        if member is None:
            raise HTTPException(status_code=403, detail="Join the party to set a session Bortle.")
        if body.bortle is not None and not 1 <= int(body.bortle) <= 9:
            raise HTTPException(status_code=422, detail="Bortle is a whole number from 1 to 9.")
        row = db.scalar(select(PartyMember).where(PartyMember.party_id == party.id, PartyMember.user_id == viewer.id,
                                                   PartyMember.left_at.is_(None)))
        if row is None:
            raise HTTPException(status_code=404, detail="Not a member of this party.")
        row.session_bortle = None if body.bortle is None else int(body.bortle)
        db.commit()
        from .bortle import bortle_card
        return {"bortle": bortle_card(viewer, public=True, session_bortle=row.session_bortle)}
    finally:
        db.close()


class PinBody(BaseModel):
    x: float
    y: float
    note: str = Field(default="", max_length=400)
    color: str | None = Field(default=None, max_length=16)
    icon: str | None = Field(default=None, max_length=16)
    pinned: bool = False
    ttl_s: int | None = None


@router.get("/api/parties/{party_id}/pins")
def get_pins(party_id: int, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        member = require_pin_member(db, party, viewer)
        return list_pins(db, party, viewer=viewer, member=member)
    finally:
        db.close()


@router.post("/api/parties/{party_id}/pins")
def post_pin(party_id: int, body: PinBody, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        pin = create_pin(db, party, viewer, body.model_dump())
        hub.publish(party.id, {"type": "pin", "party_id": party.id, "pin": pin})
        return pin
    finally:
        db.close()


@router.delete("/api/parties/{party_id}/pins/{pin_id}")
def remove_pin(party_id: int, pin_id: int, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        result = delete_pin(db, party, viewer, pin_id)
        hub.publish(party.id, {"type": "pin_delete", "party_id": party.id, "id": pin_id})
        return result
    finally:
        db.close()


@router.websocket("/ws/parties/{party_id}")
async def party_socket(websocket: WebSocket, party_id: int):
    await websocket.accept()
    # Live chat pushes are members-only, like the chat endpoints.
    # Auth is the first {type:"auth", token} frame, else the session cookie — never a ?token= query.
    viewer, pending = await _socket_viewer(websocket)
    if viewer is AUTH_REJECTED:
        await _close_quietly(websocket, 4401)
        return
    db = session()
    try:
        party = db.get(Party, party_id)
        allowed = party is not None and party_member(db, party, viewer) is not None
        hello = None
        if allowed:
            hello = {**_members_event(db, party), "last_message_id": _last_message_id(db, party.id),
                     "viewer_id": viewer.id, "hello": True,
                     "pins": list_pins(db, party, viewer=viewer, member=party_member(db, party, viewer))["pins"]}
    finally:
        db.close()
    if not allowed:
        await _close_quietly(websocket, 4403)
        return
    hub.add(party_id, websocket, viewer.id)
    try:
        # Authoritative snapshot on every (re)connect: the client replaces its member list and catches up chat
        # from last_message_id, so nothing missed while the socket was down can stay missing.
        await websocket.send_json(hello)
        while True:
            if pending is not None:
                incoming, pending = pending, None
            else:
                incoming = await websocket.receive_json()
            if not isinstance(incoming, dict) or incoming.get("type") != "chat":
                continue
            token = incoming.get("token")
            db = session()
            try:
                frame_viewer = viewer
                if token:
                    frame_viewer = resolve_user(db, _fake_request(websocket, token, cookie=False), required=False, grace=True)
                party = db.get(Party, party_id)
                if frame_viewer is None or party is None:
                    await websocket.send_json({"type": "error", "detail": "Sign in to talk."})
                    continue
                try:
                    _send_chat(db, party, frame_viewer, str(incoming.get("body") or ""), incoming.get("client_id"))
                except HTTPException as exc:
                    detail = exc.detail if isinstance(exc.detail, str) else "Could not send."
                    await websocket.send_json({"type": "error", "detail": detail})
            finally:
                db.close()
    except WebSocketDisconnect:
        hub.drop(party_id, websocket)
    except Exception:
        hub.drop(party_id, websocket)


async def _close_quietly(websocket: WebSocket, code: int) -> None:
    """The peer may already be gone. One debug line, not a traceback per close."""
    try:
        await websocket.close(code=code)
    except Exception:
        _log.debug("party socket already closed (%s)", code)


def _fake_request(websocket: WebSocket, token: str | None, cookie: bool = True) -> Request:
    return Request(scope={"type": "http", "http_version": "1.1", "method": "GET", "path": "/", "query_string": b"",
                          "headers": _headers(websocket, token, cookie), "scheme": "http",
                          "server": ("localhost", 80), "client": ("127.0.0.1", 0)})


# How long a cookie-authenticated socket waits for an auth frame before settling on the cookie. Every app client
# sends the auth frame right after open; the per-tab `?profile=` web app must win over the browser's shared cookie
# (several people signed in in one browser), so the frame takes precedence over the cookie.
AUTH_FRAME_WAIT_COOKIE_S = 1.0
AUTH_REJECTED = object()  # an auth frame whose token did not resolve: close 4401
AUTH_FRAME_WAIT_S = 5.0


async def _socket_viewer(websocket: WebSocket):
    """Identify the caller: a first auth frame decides (valid token -> that user; anything else -> AUTH_REJECTED);
    only a socket that sends no auth frame at all (legacy cookie pages) is identified by the st_session cookie.

    Returns (viewer, pending_frame): a first frame that is not an auth frame is handed back for normal handling.
    """
    db = session()
    try:
        cookie_viewer = resolve_user(db, _fake_request(websocket, None), required=False, grace=True)
    finally:
        db.close()
    try:
        incoming = await asyncio.wait_for(websocket.receive_json(), timeout=_auth_frame_wait(websocket, cookie_viewer))
    except asyncio.TimeoutError:
        return cookie_viewer, None
    except Exception:
        return cookie_viewer, None
    if not isinstance(incoming, dict) or incoming.get("type") != "auth":
        return cookie_viewer, incoming
    # QA B3: an auth frame was sent, so the caller chose token auth. A missing, empty, invalid or revoked token is
    # REJECTED (4401): never fall back to the st_session cookie, which a browser shares across ?profile= tabs.
    token = incoming.get("token")
    if not isinstance(token, str) or not token:
        return AUTH_REJECTED, None
    db = session()
    try:
        token_viewer = resolve_user(db, _fake_request(websocket, token, cookie=False), required=False, grace=True)
    finally:
        db.close()
    if token_viewer is None:
        return AUTH_REJECTED, None
    # After the server has inflated the frame. A raw RSV1 (deflate) parse never
    # sees this JSON. Header and cookie sockets were already signed at the upgrade.
    try:
        from host.core.http_limits import promote_socket
    except Exception:
        promote_socket = None
    if promote_socket is not None and not promote_socket(websocket.scope, token):
        return AUTH_REJECTED, None
    return token_viewer, None


def _auth_frame_wait(websocket: WebSocket, cookie_viewer) -> float:
    """Pending sockets get the admission window. A cookie may still settle sooner."""
    if cookie_viewer is not None:
        return AUTH_FRAME_WAIT_COOKIE_S
    try:
        from host.core.http_limits import ws_auth_window_s
        for key, _value in websocket.scope.get("headers") or []:
            name = key.decode("latin-1").lower() if isinstance(key, bytes) else str(key).lower()
            if name == "x-sp-conn":
                return ws_auth_window_s()
    except Exception:
        pass
    return AUTH_FRAME_WAIT_S


def _headers(websocket: WebSocket, token: str | None, cookie_ok: bool = True) -> list[tuple[bytes, bytes]]:
    headers = []
    cookie = websocket.cookies.get("st_session") if cookie_ok else None
    if cookie:
        headers.append((b"cookie", f"st_session={cookie}".encode()))
    if token:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    return headers


def register_pages(app, templates) -> None:
    @app.get("/party", response_class=HTMLResponse)
    def party_home(request: Request):
        from .main import _page_user

        return templates.TemplateResponse(request, "party.html", {"user": _page_user(request)})

    @app.get("/party/{party_id}", response_class=HTMLResponse)
    def party_room(party_id: int, request: Request):
        from .main import _page_user

        return templates.TemplateResponse(request, "room.html", {"user": _page_user(request), "party_id": party_id})

    @app.get("/parties", response_class=HTMLResponse)
    def party_history(request: Request):
        from .main import _page_user

        return templates.TemplateResponse(request, "history.html", {"user": _page_user(request)})
