"""Member-only mosaic planning, assignments, and coverage."""

from io import BytesIO
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from PIL import Image, ImageDraw
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update

from .config import ConfigError
from .db import session
from .engine.mosaic import panel_grid
from .models import MosaicAssignment, MosaicPanel, Party, PartyMember, PartyMosaic, Rig, Target, User
from .party_access import IMAGING_ROLES, allows, effective_role, enforce_party_right, is_active_member
from .party_discovery import rig_fov
from .party_routes import _party_or_404, _viewer
from .rigs_routes import active_rigs

router = APIRouter(prefix="/api/parties/{party_id}/mosaic")


class GridBody(BaseModel):
    enabled: bool = True
    rows: int = Field(2, ge=1, le=8)
    columns: int = Field(2, ge=1, le=8)
    overlap_pct: float = Field(15, ge=0, le=80)
    rotation: float = Field(0, ge=-360, le=360)
    rig_id: int | None = None


class AssignmentBody(BaseModel):
    user_ids: list[int] | None = Field(None, max_length=100)


def _lock_party(db, party_id):
    # Serialize claims and grid/ingest changes on both PostgreSQL and SQLite.
    db.execute(update(Party).where(Party.id == party_id).values(id=Party.id))


def _members(db, party):
    members = {party.host_user_id: db.get(User, party.host_user_id).display_name}
    for member, name in db.execute(select(PartyMember, User.display_name).join(
            User, User.id == PartyMember.user_id).where(PartyMember.party_id == party.id)):
        if is_active_member(member) and effective_role(party, member) in IMAGING_ROLES:
            members[member.user_id] = name
    return members


def _panels(db, party_id):
    return [dict(panel_id=p.panel_id, ra=p.ra, dec=p.dec, rotation=p.rotation)
            for p in db.scalars(select(MosaicPanel).where(MosaicPanel.party_id == party_id)
                                .order_by(MosaicPanel.panel_id))]


def _stacks(party_id):
    from .engine_routes import stacks_root
    from .engine.session import SessionError, StackSession

    for manifest in stacks_root().glob("*/manifest.json"):
        try:
            stack = StackSession(manifest.parent)
        except (OSError, ValueError, SessionError):
            continue
        if stack.m.get("party_id") == party_id:
            yield stack


def _state(db, party, viewer):
    members = _members(db, party)
    member = db.scalar(select(PartyMember).where(PartyMember.party_id == party.id, PartyMember.user_id == viewer.id))
    role = effective_role(party, member, viewer.id)
    grid = db.get(PartyMosaic, party.id)
    target = db.get(Target, party.target_id) if party.target_id else None
    rigs = []
    if allows(role, "mosaic"):
        rigs = [{"id": rig.id, "name": rig.name} for rig in db.scalars(
            select(Rig).where(Rig.user_id.in_({viewer.id, party.host_user_id})).order_by(Rig.name)) if rig_fov(rig)]
    result = dict(enabled=grid is not None, can_edit=allows(role, "mosaic") and party.status != "closed",
                  can_download=allows(role, "download"),
                  can_claim=viewer.id in members and party.status != "closed",
                  members=[{"id": uid, "name": name} for uid, name in members.items()],
                  rigs=rigs, target=({"name": party.target_label or target.name, "ra": target.center_ra,
                                      "dec": target.center_dec} if target else None), panels=[], stack_id=None)
    if grid is None:
        return result
    panels = {p["panel_id"]: {**p, "assigned": [], "coverage": {}} for p in _panels(db, party.id)}
    for row in db.scalars(select(MosaicAssignment).where(MosaicAssignment.party_id == party.id)):
        if row.user_id in members:
            panels[row.panel_id]["assigned"].append(row.user_id)
    for stack in _stacks(party.id):
        if not stack.m.get("mosaic"):
            continue
        if (stack.root / "outputs" / "master.fits").is_file():
            result["stack_id"] = stack.root.name
        for sid in stack.accepted_ids():
            sub = stack.m["subs"][sid]
            if sub.get("panel_id") not in panels:
                continue
            header = sub.get("header") or {}
            key = header.get("filter_name") or stack._channel(sub)
            stats = panels[sub["panel_id"]]["coverage"].setdefault(key, {"subs": 0, "seconds": 0})
            stats["subs"] += 1
            stats["seconds"] += header.get("exptime") or 0
    return dict(result, rows=grid.rows, columns=grid.columns, overlap_pct=grid.overlap_pct,
                rotation=grid.rotation, width=grid.width, height=grid.height, rig_id=grid.rig_id,
                rig_name=grid.rig_name, frozen=grid.frozen, panels=list(panels.values()))


@router.get("")
def mosaic_state(party_id: int, request: Request):
    with session() as db:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        enforce_party_right(db, party_id, viewer.id, "view")
        return _state(db, party, viewer)


@router.put("")
def save_grid(party_id: int, body: GridBody, request: Request):
    with session() as db:
        viewer = _viewer(db, request, required=True)
        _lock_party(db, party_id)
        party = _party_or_404(db, party_id)
        enforce_party_right(db, party_id, viewer.id, "mosaic")
        existing = db.get(PartyMosaic, party_id)
        if party.status == "closed":
            raise HTTPException(409, "This party has ended.")
        if (existing and existing.frozen) or any(stack.accepted_ids(include_excluded=True) for stack in _stacks(party_id)):
            raise HTTPException(409, "The grid is locked after imaging begins.")
        if existing:
            for model in (MosaicAssignment, MosaicPanel, PartyMosaic):
                db.execute(delete(model).where(model.party_id == party_id))
        if body.enabled:
            target = db.get(Target, party.target_id) if party.target_id else None
            if party.status == "voting" or target is None:
                raise HTTPException(409, "Choose the party target before planning a mosaic.")
            if body.rig_id is None:
                rig = active_rigs(db, [party.host_user_id]).get(party.host_user_id)
            else:
                rig = db.get(Rig, body.rig_id)
                if rig is None or rig.user_id not in {viewer.id, party.host_user_id}:
                    raise HTTPException(404, "That rig is unavailable.")
            fov = rig_fov(rig)
            if fov is None:
                raise HTTPException(422, "Save a camera and telescope rig with a field of view first.")
            width, height = fov
            step = 1 - body.overlap_pct / 100
            if max(width * (1 + (body.columns - 1) * step),
                   height * (1 + (body.rows - 1) * step)) > 60:
                raise HTTPException(422, "Use a grid smaller than 60 degrees on each side.")
            db.add(PartyMosaic(party_id=party_id, target_id=target.id, rows=body.rows, columns=body.columns,
                               overlap_pct=body.overlap_pct, rotation=body.rotation, width=width, height=height,
                               rig_id=rig.id, rig_name=rig.name))
            db.flush()
            for panel in panel_grid(target.center_ra, target.center_dec, body.rows, body.columns,
                                    width, height, body.overlap_pct, body.rotation):
                db.add(MosaicPanel(party_id=party_id, **panel))
        db.commit()
        return _state(db, party, viewer)


@router.put("/panels/{panel_id}/assignment")
def assign_panel(party_id: int, panel_id: str, body: AssignmentBody, request: Request):
    with session() as db:
        viewer = _viewer(db, request, required=True)
        _lock_party(db, party_id)
        party = _party_or_404(db, party_id)
        enforce_party_right(db, party_id, viewer.id, "upload" if body.user_ids is None else "mosaic")
        if party.status == "closed":
            raise HTTPException(409, "This party has ended.")
        if db.get(MosaicPanel, (party_id, panel_id)) is None:
            raise HTTPException(404, "That panel is unavailable.")
        members = _members(db, party)
        current = select(MosaicAssignment).where(MosaicAssignment.party_id == party_id,
                                                 MosaicAssignment.panel_id == panel_id)
        if body.user_ids is None:
            assigned = {row.user_id for row in db.scalars(current) if row.user_id in members}
            if assigned and viewer.id not in assigned:
                raise HTTPException(409, "Someone has already claimed that panel.")
            users = assigned or {viewer.id}
        else:
            users = set(body.user_ids)
        if not users <= members.keys():
            raise HTTPException(422, "Assign panels to active imaging members.")
        db.execute(delete(MosaicAssignment).where(MosaicAssignment.party_id == party_id,
                                                  MosaicAssignment.panel_id == panel_id))
        db.add_all(MosaicAssignment(party_id=party_id, panel_id=panel_id, user_id=uid) for uid in users)
        db.commit()
        return _state(db, party, viewer)


@router.get("/coverage.png")
def coverage_image(party_id: int, request: Request, night: bool = False):
    state = mosaic_state(party_id, request)
    if not state["enabled"]:
        raise HTTPException(404, "There is no mosaic grid.")
    size = 74
    image = Image.new("RGB", (size * state["columns"], size * state["rows"]), "#170000" if night else "#101c26")
    draw = ImageDraw.Draw(image)
    for panel in state["panels"]:
        x, y = (int(panel["panel_id"][1:])-1)*size, (ord(panel["panel_id"][0])-65)*size
        count = sum(stats["subs"] for stats in panel["coverage"].values())
        accent = "#ff5a50" if night else "#59e1ed"
        draw.rectangle((x+3, y+3, x+size-4, y+size-4), outline=accent, fill=accent if count else None)
        ink = "#141414" if count else accent
        draw.text((x+10, y+14), panel["panel_id"], fill=ink)
        draw.text((x+10, y+37), f"{count} subs", fill=ink)
    output = BytesIO()
    image.save(output, "PNG")
    return Response(output.getvalue(), media_type="image/png", headers={"Cache-Control": "private, no-store"})


def mosaic_enabled(party_id):
    if party_id is None:
        return False
    try:
        with session() as db:
            return db.get(PartyMosaic, party_id) is not None
    except ConfigError:
        # The engine can also run as a standalone stack without an app database.
        return False


def ingest_grid(party_id):
    """Freeze the saved plan as a stack begins ingesting against it."""
    if party_id is None:
        return None
    try:
        db = session()
    except ConfigError:
        return None
    with db:
        if db.get(PartyMosaic, party_id) is None:
            return None
        _lock_party(db, party_id)
        grid = db.get(PartyMosaic, party_id, populate_existing=True)
        if grid is None:
            return None
        if not grid.frozen:
            grid.frozen = True
        snapshot = dict(width=grid.width, height=grid.height, panels=_panels(db, party_id))
        db.commit()
        return snapshot


@router.get("/download/{kind}")
def download_mosaic(party_id: int, kind: str, request: Request):

    with session() as db:
        viewer = _viewer(db, request, required=True)
        _party_or_404(db, party_id)
        enforce_party_right(db, party_id, viewer.id, "download")
        stacks = [stack for stack in _stacks(party_id) if stack.m.get("mosaic")]
        stack = max(stacks, key=lambda stack: len(stack.accepted_ids()), default=None)
        if stack is None or kind not in {"fits", "jpg"}:
            raise HTTPException(404, "There is no mosaic master yet.")
        outputs = stack.root / "outputs"
        path = outputs / ("master.fits" if kind == "fits" else "preview.png")
        if not path.is_file():
            raise HTTPException(404, "There is no mosaic master yet.")
        if kind == "fits":
            return FileResponse(path, media_type="application/fits", filename="mosaic.fits",
                                headers={"Cache-Control": "private, no-store"})
        output = BytesIO()
        with Image.open(path) as image:
            image.convert("RGB").save(output, "JPEG", quality=92)
        return Response(output.getvalue(), media_type="image/jpeg", headers={
            "Content-Disposition": 'attachment; filename="mosaic.jpg"', "Cache-Control": "private, no-store",
        })
