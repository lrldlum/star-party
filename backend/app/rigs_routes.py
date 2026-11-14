"""Rigs on the member's Profile: create / edit / delete / duplicate named rigs, pick a default, gear presets.

    GET    /api/rigs/presets?q=&kind=camera|telescope|mount|reducer   searchable gear presets
    POST   /api/rigs/compute                     computed optics for an unsaved form (no storage)
    GET    /api/me/rigs                          my rigs (+ computed optics); default first
    POST   /api/me/rigs                          create (the first rig becomes the default)
    GET    /api/me/rigs/{id}
    PUT    /api/me/rigs/{id}                     replace
    DELETE /api/me/rigs/{id}                     (the next rig becomes default if this was it)
    POST   /api/me/rigs/{id}/duplicate           "Copy of <name>"
    POST   /api/me/rigs/{id}/default

Rigs are private: another member's rig id answers 404. Other members only see the snapshot stored with
a sub (rig name, camera, telescope, binning, image scale, FOV) on the stack and the Sky view.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select

from . import rigs as R
from .models import Rig, utcnow

router = APIRouter(tags=["rigs"])
MAX_RIGS = 20


def get_db():
    from .db import session

    db = session()
    try:
        yield db
    finally:
        db.close()


def current_user_id(request: Request, db=Depends(get_db)) -> int:
    from .security import resolve_user

    return resolve_user(db, request, required=True).id


def _out(r: Rig) -> dict:
    spec = json.loads(r.spec)
    return {"id": r.id, **spec, "is_default": r.is_default, "computed": R.computed(spec),
            "updated_at": r.updated_at.isoformat() if r.updated_at else None}


def _mine(db, uid: int, rig_id: int) -> Rig:
    r = db.get(Rig, rig_id)
    if r is None or r.user_id != uid:
        raise HTTPException(404, "No such rig")  # someone else's rig looks like no rig
    return r


def _valid(body: dict) -> dict:
    try:
        return R.validate(body)
    except R.RigError as exc:
        raise HTTPException(422, str(exc))


def _rigs(db, uid: int) -> list[Rig]:
    return list(db.scalars(select(Rig).where(Rig.user_id == uid).order_by(Rig.id)))


def user_rig_snapshot(db, uid: int, rig_id: int | None) -> dict | None:
    """Snapshot of the member's chosen rig (or their default) for a sub upload / party join; None if no rigs."""
    rows = _rigs(db, uid)
    r = next((x for x in rows if x.id == rig_id), None) if rig_id else next((x for x in rows if x.is_default), None)
    if rig_id and r is None:
        raise HTTPException(404, "No such rig")
    return R.snapshot(r.id, json.loads(r.spec)) if r else None


@router.get("/api/rigs/presets")
def presets(q: str = "", kind: str | None = None):
    if kind and kind not in R.PRESETS:
        raise HTTPException(400, "kind must be camera, telescope, mount or reducer")
    return R.search_presets(q, kind)


@router.post("/api/rigs/compute")
def compute(body: dict):
    spec = _valid(body)
    return {"spec": spec, "computed": R.computed(spec)}


@router.get("/api/me/rigs")
def list_rigs(uid: int = Depends(current_user_id), db=Depends(get_db)):
    rows = sorted(_rigs(db, uid), key=lambda r: (not r.is_default, r.id))
    return {"rigs": [_out(r) for r in rows]}


@router.post("/api/me/rigs", status_code=201)
def create_rig(body: dict, uid: int = Depends(current_user_id), db=Depends(get_db)):
    spec = _valid(body)
    rows = _rigs(db, uid)
    if len(rows) >= MAX_RIGS:
        raise HTTPException(409, f"Up to {MAX_RIGS} rigs")
    r = Rig(user_id=uid, name=spec["name"], spec=json.dumps(spec), is_default=not rows or bool(body.get("is_default")))
    if r.is_default:
        for x in rows:
            x.is_default = False
    db.add(r)
    db.commit()
    return _out(r)


@router.get("/api/me/rigs/{rig_id}")
def get_rig(rig_id: int, uid: int = Depends(current_user_id), db=Depends(get_db)):
    return _out(_mine(db, uid, rig_id))


@router.put("/api/me/rigs/{rig_id}")
def update_rig(rig_id: int, body: dict, uid: int = Depends(current_user_id), db=Depends(get_db)):
    r = _mine(db, uid, rig_id)
    spec = _valid(body)
    r.name, r.spec, r.updated_at = spec["name"], json.dumps(spec), utcnow()
    db.commit()
    return _out(r)


@router.delete("/api/me/rigs/{rig_id}")
def delete_rig(rig_id: int, uid: int = Depends(current_user_id), db=Depends(get_db)):
    r = _mine(db, uid, rig_id)
    was_default = r.is_default
    db.delete(r)
    db.commit()
    rest = _rigs(db, uid)
    if was_default and rest:
        rest[0].is_default = True
        db.commit()
    return {"deleted": rig_id, "default": next((x.id for x in rest if x.is_default), None)}


@router.post("/api/me/rigs/{rig_id}/duplicate", status_code=201)
def duplicate_rig(rig_id: int, uid: int = Depends(current_user_id), db=Depends(get_db)):
    src = _mine(db, uid, rig_id)
    if len(_rigs(db, uid)) >= MAX_RIGS:
        raise HTTPException(409, f"Up to {MAX_RIGS} rigs")
    spec = json.loads(src.spec)
    spec["name"] = f"Copy of {spec['name']}"[:80]
    r = Rig(user_id=uid, name=spec["name"], spec=json.dumps(spec), is_default=False)
    db.add(r)
    db.commit()
    return _out(r)


@router.post("/api/me/rigs/{rig_id}/default")
def make_default(rig_id: int, uid: int = Depends(current_user_id), db=Depends(get_db)):
    r = _mine(db, uid, rig_id)
    for x in _rigs(db, uid):
        x.is_default = x.id == r.id
    db.commit()
    return _out(r)
