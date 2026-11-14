"""HTTP API for the core stacking engine (party stacks).

Every route needs a signed-in user. Members act only for themselves; the stack
host (creator) can re-integrate and change the shared stretch.

    POST   /api/stacks                         create (caller becomes host)
    GET    /api/stacks?party_id=N              stacks for a Star Party (the phone uses it to find where ASIAIR subs go)
    GET    /api/stacks/{id}                    status, members, contributions, outputs
    POST   /api/stacks/{id}/join
    POST   /api/stacks/{id}/leave              {"remove_subs": false}  (default keeps subs)
    POST   /api/stacks/{id}/subs               multipart: file, rig
    POST   /api/stacks/{id}/calibration        multipart: kind=bias|dark|flat|darkflat, files[], rig
    POST   /api/stacks/{id}/integrate          host only
    GET    /api/stacks/{id}/contributions
    GET    /api/stacks/{id}/stretch
    PUT    /api/stacks/{id}/stretch            host only; stored per stack, re-applied on every update
    POST   /api/stacks/{id}/stretch/preview    anyone in the stack; returns a JPEG, nothing stored
    GET    /api/stacks/{id}/outputs/{kind}     fits | tiff16 | png16 | jpeg | preview
    GET    /api/stacks/{id}/masters            per-filter master tabs: color, L, R, G, B, Ha, OIII, SII
    GET    /api/stacks/{id}/masters/{ch}/{kind}  fits | preview (JPEG) of one filter's master
    POST   /api/stacks/{id}/blend              {"target": "R"|"L", "strength": 0..1, "mode": ...}; any member
    GET    /api/stacks/{id}/blend/{target}/{kind}  fits | preview of the latest Ha blend
"""

from __future__ import annotations

import io
import os
import re
import shutil
import tempfile
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from .engine.channels import BLEND_MODES, CHANNELS, OTHER
from .engine.session import ACTIVE, SessionError, StackSession
from .engine.stretch import StretchParams, apply_stretch

router = APIRouter(prefix="/api/stacks", tags=["stacks"])
_locks: dict[str, threading.Lock] = {}
_ID = re.compile(r"^[a-f0-9]{6,32}$")
OUTPUT_FILES = {
    "fits": ("master.fits", "application/fits"),
    "tiff16": ("master_stretched.tif", "image/tiff"),
    "png16": ("master_stretched_16bit.png", "image/png"),
    "jpeg": ("master_share.jpg", "image/jpeg"),
    "preview": ("preview.png", "image/png"),
}
CAL_KINDS = {"bias", "dark", "flat", "darkflat"}


def stacks_root() -> Path:
    root = os.environ.get("STACKS_DIR")
    if root:
        return Path(root)
    from .config import get_settings

    return get_settings().data_dir / "stacks"


def current_member(request: Request) -> dict:
    """Signed-in user as a stack member. Overridden in tests."""
    from .db import session
    from .security import resolve_user

    with session() as db:
        user = resolve_user(db, request, required=True)
        return {"id": str(user.id), "name": user.display_name}


def _lock(stack_id: str) -> threading.Lock:
    return _locks.setdefault(stack_id, threading.Lock())


def _open(stack_id: str) -> StackSession:
    if not _ID.match(stack_id):
        raise HTTPException(404, "no such stack")
    try:
        return StackSession(stacks_root() / stack_id)
    except SessionError as exc:
        raise HTTPException(exc.code, str(exc))


def _member_of(s: StackSession, who: dict) -> dict:
    mem = s.m["members"].get(who["id"])
    if mem is None:
        raise HTTPException(403, "join this stack first")
    return mem


def _host(s: StackSession, who: dict) -> None:
    mem = _member_of(s, who)
    if not mem.get("host"):
        raise HTTPException(403, "only the host can do that")


def _public(status: dict) -> dict:
    return status


class CreateBody(BaseModel):
    name: str = "Star Party stack"
    party_id: int | None = None
    stretch: dict | None = None
    integration: dict | None = None
    live: dict | None = None


class LeaveBody(BaseModel):
    remove_subs: bool = False  # Justin's default: subs stay in the shared stack


@router.post("")
def create_stack(body: CreateBody, who: dict = Depends(current_member)):
    import uuid

    stack_id = uuid.uuid4().hex[:12]
    try:
        s = StackSession.create(stacks_root() / stack_id, name=body.name, session_id=stack_id,
                                integration=body.integration, stretch=body.stretch, live=body.live,
                                party_id=body.party_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    s.join(who["id"], who["name"], host=True)
    return s.status()


@router.get("")
def list_stacks(party_id: int | None = None, who: dict = Depends(current_member)):
    """Stacks for one party (or all), so a phone can find where its ASIAIR subs go."""
    root = stacks_root()
    out = []
    if root.exists():
        for d in sorted(root.iterdir()):
            if not d.is_dir() or not _ID.match(d.name):
                continue
            try:
                st = StackSession(d).status()
            except SessionError:
                continue
            if party_id is None or st.get("party_id") == party_id:
                joined = any(m["id"] == who["id"] and m["status"] == ACTIVE for m in st["members"])
                out.append({"id": st["id"], "name": st["name"], "party_id": st.get("party_id"), "joined": joined,
                            "accepted": st["counts"].get("accepted", 0)})
    return {"stacks": out}


@router.get("/{stack_id}")
def get_stack(stack_id: str, who: dict = Depends(current_member)):
    return _public(_open(stack_id).status())


@router.post("/{stack_id}/join")
def join_stack(stack_id: str, who: dict = Depends(current_member)):
    s = _open(stack_id)
    return s.join(who["id"], who["name"])


@router.post("/{stack_id}/leave")
def leave_stack(stack_id: str, body: LeaveBody | None = None, who: dict = Depends(current_member)):
    body = body or LeaveBody()
    s = _open(stack_id)
    _member_of(s, who)
    with _lock(stack_id):
        try:
            result = s.leave(who["id"], remove_subs=body.remove_subs)
        except SessionError as exc:
            raise HTTPException(exc.code, str(exc))
    return {**result, "status": s.status()}


@router.post("/{stack_id}/subs")
def upload_sub(stack_id: str, file: UploadFile = File(...), rig: str = Form("default"),
               who: dict = Depends(current_member)):
    s = _open(stack_id)
    mem = _member_of(s, who)
    if mem["status"] != ACTIVE:
        raise HTTPException(409, "you left this party; rejoin to add subs")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sub.fits"
        with open(path, "wb") as fh:
            shutil.copyfileobj(file.file, fh)
        with _lock(stack_id):
            try:
                rec = s.add_sub(who["id"], path, rig=rig, filename=file.filename or "sub.fits")
            except SessionError as exc:
                raise HTTPException(exc.code, str(exc))
    return {"sub": rec, "version": s.m["version"]}


@router.post("/{stack_id}/calibration")
def upload_calibration(stack_id: str, kind: str = Form(...), files: list[UploadFile] = File(...),
                       rig: str = Form("default"), who: dict = Depends(current_member)):
    if kind not in CAL_KINDS:
        raise HTTPException(422, f"kind must be one of {sorted(CAL_KINDS)}")
    s = _open(stack_id)
    _member_of(s, who)
    folder = s.root / "calib" / who["id"] / rig / "raw" / kind
    folder.mkdir(parents=True, exist_ok=True)
    for i, f in enumerate(files):
        with open(folder / f"{i:04d}.fits", "wb") as fh:
            shutil.copyfileobj(f.file, fh)
    raw = s.root / "calib" / who["id"] / rig / "raw"
    def listing(k):
        d = raw / k
        return sorted(d.glob("*.fits")) if d.exists() else None
    with _lock(stack_id):
        try:
            info = s.set_calibration(who["id"], rig, bias=listing("bias"), darks=listing("dark"),
                                     flats=listing("flat"), dark_flats=listing("darkflat"))
        except (SessionError, ValueError) as exc:
            raise HTTPException(422, str(exc))
    return info


@router.post("/{stack_id}/integrate")
def integrate_now(stack_id: str, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _host(s, who)
    with _lock(stack_id):
        try:
            return s.integrate()
        except SessionError as exc:
            raise HTTPException(exc.code, str(exc))


@router.get("/{stack_id}/contributions")
def contributions(stack_id: str, who: dict = Depends(current_member)):
    return _open(stack_id).contributions()


@router.get("/{stack_id}/stretch")
def get_stretch(stack_id: str, who: dict = Depends(current_member)):
    s = _open(stack_id)
    return {"stretch": s.m["stretch"], "last_render": s.m.get("last_render")}


@router.put("/{stack_id}/stretch")
def put_stretch(stack_id: str, body: dict, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _host(s, who)
    with _lock(stack_id):
        try:
            return s.set_stretch(**body)
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc))


@router.post("/{stack_id}/stretch/preview")
def preview_stretch(stack_id: str, body: dict, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _member_of(s, who)
    try:
        params = StretchParams.from_dict({**s.m["stretch"], **body})
        image = s.linear_master()
    except SessionError as exc:
        raise HTTPException(exc.code, str(exc))
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc))
    display, _ = apply_stretch(image, params)
    from PIL import Image
    from .engine.outputs import to_uint8

    buf = io.BytesIO()
    img = Image.fromarray(to_uint8(display))
    img.thumbnail((1600, 1600))
    img.save(buf, "JPEG", quality=88)
    return Response(buf.getvalue(), media_type="image/jpeg")


@router.get("/{stack_id}/outputs/{kind}")
def get_output(stack_id: str, kind: str, who: dict = Depends(current_member)):
    if kind not in OUTPUT_FILES:
        raise HTTPException(404, "unknown output")
    s = _open(stack_id)
    name, media = OUTPUT_FILES[kind]
    path = s.root / "outputs" / name
    if not path.exists():
        raise HTTPException(404, "no master yet")
    return FileResponse(path, media_type=media, filename=f"{s.m['name'].replace(' ', '_')}_{name}")


CHANNEL_FILES = {"fits": ("master.fits", "application/fits"), "preview": ("preview.jpg", "image/jpeg")}


class BlendBody(BaseModel):
    target: str = "R"  # R or L
    strength: float = 0.5  # 0..1
    mode: str | None = None  # R: screen | max | add ; L: lighten | add | screen


@router.get("/{stack_id}/masters")
def list_masters(stack_id: str, who: dict = Depends(current_member)):
    s = _open(stack_id)
    return {"primary": s.primary_channel(), "masters": s.masters(), "blend_modes": BLEND_MODES,
            "blends": s.m.get("blends") or {}}


@router.get("/{stack_id}/masters/{channel}/{kind}")
def get_channel_output(stack_id: str, channel: str, kind: str, who: dict = Depends(current_member)):
    if channel not in CHANNELS + (OTHER,) or kind not in CHANNEL_FILES:
        raise HTTPException(404, "unknown master")
    s = _open(stack_id)
    name, media = CHANNEL_FILES[kind]
    path = s.root / "outputs" / "channels" / channel / name
    if not path.exists():
        raise HTTPException(404, f"no subs yet for {channel}")
    return FileResponse(path, media_type=media, filename=f"{s.m['name'].replace(' ', '_')}_{channel}_{name}")


@router.post("/{stack_id}/blend")
def blend_ha(stack_id: str, body: BlendBody, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _member_of(s, who)
    with _lock(stack_id):
        try:
            return s.blend(body.target, body.strength, body.mode)
        except SessionError as exc:
            raise HTTPException(exc.code, str(exc))


@router.get("/{stack_id}/blend/{target}/{kind}")
def get_blend_output(stack_id: str, target: str, kind: str, who: dict = Depends(current_member)):
    if target not in BLEND_MODES or kind not in CHANNEL_FILES:
        raise HTTPException(404, "unknown blend")
    s = _open(stack_id)
    name, media = CHANNEL_FILES[kind]
    path = s.root / "outputs" / "blend" / target / name
    if not path.exists():
        raise HTTPException(404, "no blend yet")
    return FileResponse(path, media_type=media, filename=f"{s.m['name'].replace(' ', '_')}_Ha_to_{target}_{name}")
