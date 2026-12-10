"""Rigs on the member's Profile: create / edit / delete / duplicate named rigs, pick a default, gear presets.

    GET    /api/rigs/presets?q=&kind=camera|telescope|mount|reducer   searchable gear presets
    POST   /api/rigs/compute                     computed optics for an unsaved form (no storage)
    GET    /api/me/rigs                          my rigs (+ computed optics); default first
    POST   /api/me/rigs                          create (the first rig becomes the default)
    GET    /api/me/rigs/{id}
    PUT    /api/me/rigs/{id}                     replace
    DELETE /api/me/rigs/{id}                     (the next rig becomes default if this was it)
    POST   /api/me/rigs/{id}/duplicate           "Copy of <name>"
    POST   /api/me/rigs/{id}/default             also "Use as my avatar" (the default rig is the active rig)
    POST   /api/me/rigs/{id}/photo               multipart ``file``: the member's own rig photo (rig-avatars SPEC 1.3)
    DELETE /api/me/rigs/{id}/photo
    GET    /api/rig-photos/{user}/{rig}/{hash}_{512|192|96}.jpg   immutable photo bytes

Rigs are private: another member's rig id answers 404. Other members only see the snapshot stored with
a sub (rig name, camera, telescope, binning, image scale, FOV) on the stack and the Sky view.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from sqlalchemy import select
from pydantic import BaseModel, Field

from . import rig_photos as P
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
    spec.setdefault("filter", None)  # rigs saved before the filter field
    return {"id": r.id, **spec, "is_default": r.is_default, "computed": R.computed(spec),
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            "photo": P.urls(r.user_id, r.id, r.photo_hash), "blurhash": r.photo_blurhash}


def public_rig(r: Rig | None) -> dict | None:
    """What other members see of a member's active rig (SPEC 1.5): gear, optics and the photo, never the rig id."""
    if r is None:
        return None
    spec = json.loads(r.spec)
    c = R.computed(spec)
    return {"name": spec["name"], "camera": spec["camera"]["model"], "telescope": spec["telescope"]["model"],
            "mount": (spec.get("mount") or {}).get("model") or "",
            "aperture_mm": spec["telescope"].get("aperture_mm"), "focal_mm": c.get("effective_focal_mm"),
            "filter": (spec.get("filter") or {}).get("model") if spec.get("filter") else None,
            "color": spec["camera"]["color"], "image_scale": c["image_scale_arcsec_px"], "fov_deg": c["fov_deg"],
            "photo": P.urls(r.user_id, r.id, r.photo_hash), "blurhash": r.photo_blurhash}


def active_rigs(db, user_ids) -> dict[int, Rig]:
    """user id -> active (default) rig, one query."""
    ids = sorted({int(u) for u in user_ids})
    if not ids:
        return {}
    rows = db.scalars(select(Rig).where(Rig.user_id.in_(ids), Rig.is_default.is_(True)).order_by(Rig.id)).all()
    out: dict[int, Rig] = {}
    for r in rows:
        out.setdefault(r.user_id, r)
    return out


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
    return {**R.snapshot(r.id, json.loads(r.spec)), "rig_created_at": r.created_at.isoformat()} if r else None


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
    P.delete(r.photo_key)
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
    r = Rig(user_id=uid, name=spec["name"], spec=json.dumps(spec), is_default=False)  # the photo is not copied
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


@router.post("/api/me/rigs/{rig_id}/photo")
def upload_photo(rig_id: int, file: UploadFile = File(...), uid: int = Depends(current_user_id), db=Depends(get_db)):
    """The member's own rig photo becomes this rig's avatar. EXIF/GPS stripped; 512/192/96 thumbnails; blurhash."""
    r = _mine(db, uid, rig_id)
    data = file.file.read(P.MAX_BYTES + 1)
    try:
        P.check_rate(uid)
        processed = P.process(data)
    except P.PhotoError as exc:
        raise HTTPException(exc.code, str(exc))
    old = r.photo_key
    prefix = P.save(uid, r.id, processed)
    r.photo_key, r.photo_hash, r.photo_blurhash, r.photo_updated_at = prefix, processed["hash"], processed["blurhash"], utcnow()
    db.commit()
    if old and old != prefix:
        P.delete(old)
    return _out(r)


@router.delete("/api/me/rigs/{rig_id}/photo")
def delete_photo(rig_id: int, uid: int = Depends(current_user_id), db=Depends(get_db)):
    r = _mine(db, uid, rig_id)
    old = r.photo_key
    r.photo_key = r.photo_hash = r.photo_blurhash = None
    r.photo_updated_at = utcnow()
    db.commit()
    P.delete(old)
    return _out(r)


@router.get("/api/rig-photos/{user_id}/{rig_id}/{name}")
def get_photo(user_id: int, rig_id: int, name: str, db=Depends(get_db)):
    m = P.KEY_RE.match(name)
    if not m:
        raise HTTPException(404, "No such photo")
    r = db.get(Rig, rig_id)
    if r is None or r.user_id != user_id or r.photo_hash != m.group("hash"):
        raise HTTPException(404, "No such photo")  # replaced or deleted photos are gone, not stale
    try:
        data = P.STORE.get(P.object_key(r.photo_key, int(m.group("size"))))
    except Exception:
        raise HTTPException(404, "No such photo")
    return Response(data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=31536000, immutable", "ETag": f'"{m.group("hash")}"'})


@router.get("/api/me/rigs/{rig_id}/calibration")
def rig_calibration(rig_id: int, uid: int = Depends(current_user_id), db=Depends(get_db)):
    from .manual_calibration import rig_root, selections
    rig = _mine(db, uid, rig_id)
    return {"selections": selections(rig_root(uid, rig_id, rig.created_at.isoformat()))}


@router.put("/api/me/rigs/{rig_id}/calibration/{kind}")
def set_rig_calibration(rig_id: int, kind: str, files: list[UploadFile] = File(...),
                        source: str = Form("local"), filter_name: str = Form(""), master: bool = Form(False),
                        uid: int = Depends(current_user_id), db=Depends(get_db)):
    from .manual_calibration import rig_root, save_selection
    rig = _mine(db, uid, rig_id)
    try:
        return save_selection(rig_root(uid, rig_id, rig.created_at.isoformat()), kind, filter_name, source, master, files)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/api/me/rigs/{rig_id}/calibration/{kind}", status_code=204)
def clear_rig_calibration(rig_id: int, kind: str, filter_name: str = "",
                          uid: int = Depends(current_user_id), db=Depends(get_db)):
    from .manual_calibration import rig_root, selection_path
    rig = _mine(db, uid, rig_id)
    try:
        selection_path(rig_root(uid, rig_id, rig.created_at.isoformat()), kind, filter_name).unlink(missing_ok=True)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return Response(status_code=204)


class LightCalibrationMetadata(BaseModel):
    shape: tuple[int, int] | None = None
    xbin: int | None = None
    ybin: int | None = None
    camera: str | None = Field(default=None, max_length=100)
    filter: str | None = Field(default=None, max_length=100)
    bayer: str | None = Field(default=None, max_length=20)
    gain: float | None = None
    offset: float | None = None
    temp: float | None = None
    exptime: float | None = None


class CalibrationCheck(BaseModel):
    filter_name: str = Field(default="", max_length=100)
    lights: list[LightCalibrationMetadata] = Field(max_length=32)


@router.post("/api/me/rigs/{rig_id}/calibration/{kind}/check")
def check_rig_calibration(rig_id: int, kind: str, body: CalibrationCheck,
                          uid: int = Depends(current_user_id), db=Depends(get_db)):
    from astropy.io import fits
    from .manual_calibration import differences, rig_root, selection_path

    rig = _mine(db, uid, rig_id)
    try:
        path = selection_path(rig_root(uid, rig_id, rig.created_at.isoformat()), kind, body.filter_name)
        record = json.loads(fits.getheader(path)["SPSELECT"])
    except FileNotFoundError:
        return {"warnings": []}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    warnings = set()
    for light in body.lights:
        meta = light.model_dump()
        meta["shape"] = list(light.shape) if light.shape else None
        for key in ("camera", "filter", "bayer"):
            meta[key] = (meta[key] or "").strip().upper() or None
        for name, frame in zip(record["files"], record["metadata"]):
            errors, missing = differences("bias" if kind == "darkflat" else kind, frame, meta)
            warnings.update(f"{name} will be skipped for incompatible lights. {detail}." for detail in errors)
            warnings.update(f"{name} could not be checked for all lights. {detail}." for detail in missing)
    return {"warnings": sorted(warnings)}
