"""HTTP API for the core stacking engine (party stacks).

Every route needs a signed-in user. Members act only for themselves; the stack
host (creator) can re-integrate and change the shared stretch.

    POST   /api/stacks                         create (caller becomes host)
    GET    /api/stacks?party_id=N              stacks for a Star Party (the phone uses it to find where ASIAIR subs go)
    GET    /api/stacks/{id}                    status, members, contributions, outputs
    GET    /api/stacks/{id}/first-sub-preview  stretched preview of the first accepted light
    POST   /api/stacks/{id}/join
    POST   /api/stacks/{id}/leave              {"remove_subs": false}  (default keeps subs)
    POST   /api/stacks/{id}/subs               multipart: file, rig
    POST   /api/stacks/{id}/calibration        multipart: kind=bias|dark|flat|darkflat, files[], rig
    POST   /api/stacks/{id}/calibration/autocal  {"rig", "enabled": true|false|null}  synthetic-cal toggle
    POST   /api/stacks/{id}/integrate          host only
    GET    /api/stacks/{id}/contributions
    GET    /api/stacks/{id}/stretch
    PUT    /api/stacks/{id}/stretch            host only; stored per stack, re-applied on every update
    GET    /api/stacks/{id}/quality-gate       pre-stack reject settings (HFR, star count, satellite)
    PUT    /api/stacks/{id}/quality-gate       host only; toggle or retune the pre-stack gate
    POST   /api/stacks/{id}/subs/{sid}/quality-override  host only; stack a gate-rejected frame
    POST   /api/stacks/{id}/stretch/preview    anyone in the stack; returns a JPEG, nothing stored
    GET    /api/stacks/{id}/display-look       the host's live-preview sliders (display only)
    PUT    /api/stacks/{id}/display-look       party host only; co-hosts and members get 403
    POST   /api/stacks/{id}/display-look/reset party host only; restores the Dec 6 defaults
    POST   /api/stacks/{id}/display-look/preview  party host only; JPEG, nothing stored
    GET    /api/stacks/{id}/outputs/{kind}     fits | tiff16 | png16 | jpeg | preview
    GET    /api/stacks/{id}/views/{global|coverage}   Live PNG or full-grid array (?format=npy)
    GET    /api/stacks/{id}/views/personal     caller's rig/filter catalog; add format, rig, filter and channel for an image
    GET    /api/stacks/{id}/masters            per-filter master tabs: color, L, R, G, B, Ha, OIII, SII
    GET    /api/stacks/{id}/masters/dark-sky/{kind}  fits | preview | live of the optional dark-sky-weighted master
    GET    /api/stacks/{id}/masters/{ch}/{kind}  fits | preview (JPEG) of one filter's master
    POST   /api/stacks/{id}/blend              {"source": "Ha"|"OIII"|"SII", "target": "R"|"G"|"B"|"L", "strength": 0..1, "mode": ...}
    GET    /api/stacks/{id}/blend/{source}_{target}/{kind}  fits | preview of the latest blend (R / L = Ha, v1)
    POST   /api/stacks/{id}/combine            {"weights": [r, g, b], "strength": 0..1, "mode": "average"|"lighten"}
    GET    /api/stacks/{id}/combine/{rgb|color}/{kind}  the mono RGB composite / color master + composite
    POST   /api/stacks/{id}/auto               {"target": "M42"?}  Auto blend: recipe + reference match
    GET    /api/stacks/{id}/auto/{kind}        fits | preview of the Auto result
    POST   /api/stacks/{id}/palette            {"name": "HOO"|"Foraxx"|"SHO", "ha_in_green": 0..0.6}
    GET    /api/stacks/{id}/palette/{name}/{kind}  fits | preview of a manual palette
    GET    /api/stacks/{id}/downloads          what each member can download (masters, RGB / SHO composites, products)
    GET    /api/stacks/{id}/download/{item}?format=fits|tiff|png|jpeg   one master / composite / product
    GET    /api/stacks/{id}/download-all?format=fits|tiff|png|jpeg      everything available, one zip
    GET    /api/parties/{party_id}/masters/downloads                    same, by party (the party's stack)
    GET    /api/parties/{party_id}/masters/{item}/download?format=...
    GET    /api/parties/{party_id}/masters/download-all?format=...
    POST   /api/stacks/{id}/solves             {"ra","dec","pa_deg","scale_arcsec_px","width_px","height_px"} my plate solve
    GET    /api/stacks/{id}/sky                every member's FOV frame (solved / estimated / pending) + overlap
    GET    /api/stacks/{id}/annotations        catalog labels projected onto the live stack (offline)
    GET    /api/parties/{party_id}/sky
Downloads and the Sky view: any member of the stack or of its Star Party; anyone else gets 403.
"""

from __future__ import annotations
from .engine.atomic_io import atomic_replace

import hashlib
from datetime import datetime, timezone
import io
import json
import time
import os
import re
import shutil
import tempfile
import logging
import threading
import uuid
from contextlib import contextmanager, nullcontext
import time as _time
from pathlib import Path
from typing import Literal

from starlette.concurrency import run_in_threadpool
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel

from .config import party_accumulator_enabled
from .engine import heavy, preempt
from .engine.channels import BLEND_MODES, CHANNELS, COMBINE_MODES, OTHER
from .engine.fitsio import truncation_problem
from .engine.session import ACTIVE, SessionError, StackSession, preview_source
from .engine.stretch import StretchParams, apply_stretch

router = APIRouter(prefix="/api/stacks", tags=["stacks"])
party_router = APIRouter(prefix="/api/parties", tags=["stacks"])
class _StackLock:
    """Per-stack lock. ``with _lock(id)`` is exclusive (master rebuilds, recalibration, full restack, settings);
    ``with _lock(id).shared()`` is for light ingest and the Live view, which may run side by side: they only add
    files of their own and update the manifest under its file lock. Readers never wait for a waiting writer:
    lights first (background writers also give way between chunks while a light is pending, see preempt)."""

    def __init__(self):
        self._c = threading.Condition()
        self._readers = 0
        self._writer = False

    def __enter__(self):
        with self._c:
            while self._writer or self._readers:
                self._c.wait()
            self._writer = True
        return self

    def __exit__(self, *exc):
        with self._c:
            self._writer = False
            self._c.notify_all()

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        with self._c:
            if not blocking and (self._writer or self._readers):
                return False
            ok = self._c.wait_for(lambda: not (self._writer or self._readers), None if timeout < 0 else timeout)
            if ok:
                self._writer = True
            return ok

    def release(self) -> None:
        self.__exit__()

    def locked(self) -> bool:
        return self._writer

    def try_shared(self, timeout: float) -> bool:
        """Take a shared hold within ``timeout`` s (release with release_shared); False when a writer keeps it."""
        with self._c:
            if not self._c.wait_for(lambda: not self._writer, timeout):
                return False
            self._readers += 1
            return True

    def release_shared(self) -> None:
        with self._c:
            self._readers -= 1
            self._c.notify_all()

    @contextmanager
    def shared(self):
        with self._c:
            while self._writer:
                self._c.wait()
            self._readers += 1
        try:
            yield self
        finally:
            with self._c:
                self._readers -= 1
                self._c.notify_all()


_locks: dict[str, _StackLock] = {}
_locks_guard = threading.Lock()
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
    if not root:
        from .config import get_settings

        root = get_settings().data_dir / "stacks"
    if os.name == "nt" and os.environ.get("HOST_MODE") == "1":
        from host.core.local_paths import local_path

        return local_path(Path(root))
    return Path(root)


def current_member(request: Request) -> dict:
    """Signed-in user as a stack member. Overridden in tests."""
    from .db import session
    from .security import resolve_user

    with session() as db:
        user = resolve_user(db, request, required=True)
        return {"id": str(user.id), "name": user.display_name}


def _lock(stack_id: str) -> _StackLock:
    with _locks_guard:
        return _locks.setdefault(stack_id, _StackLock())


def _open(stack_id: str) -> StackSession:
    if not _ID.match(stack_id):
        raise HTTPException(404, "no such stack")
    try:
        s = StackSession(stacks_root() / stack_id)
    except SessionError as exc:
        raise HTTPException(exc.code, str(exc))
    s.on_preview = _push_preview
    return s


def _push_preview(s: StackSession) -> None:
    """A new live preview JPEG is available: push it to the party room now (the app reloads on the message),
    not after the full-resolution outputs are written."""
    try:
        from .party_hub import hub
        pid = s.m.get("party_id")
        if pid is not None:
            hub.publish(int(pid), {"type": "stack", "party_id": int(pid), "stack_id": s.root.name,
                                   "version": s.m.get("version"), "preview": True, "seq": s.next_event_seq(),
                                   "stack_weights": s.stack_weight_rows()})
    except Exception:
        pass


def _member_of(s: StackSession, who: dict) -> dict:
    mem = s.m["members"].get(who["id"])
    if mem is None:
        raise HTTPException(403, "join this stack first")
    party_id = s.m.get("party_id") or s.m.get("retired_party_id")
    if party_id is not None and _require_active_party(party_id, who.get("id")):
        return mem
    if party_id is not None:
        # Real party stacks stay closed to people who left the party, even if
        # their historical stack membership row is still present.
        try:
            party, _uid = _party_db(party_id, who.get("id"))
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(503, "Party membership could not be checked.") from exc
        if party is not None:
            raise HTTPException(403, "Join the party before you can do that.")
    return mem


def _require_stack_read(s: StackSession, who: dict) -> None:
    """Read a stack only as a stack member or an active member of its Star Party.

    Legacy stacks (no party row) stay limited to people who joined the stack.
    """
    party_id = s.m.get("party_id") or s.m.get("retired_party_id")
    joined = who.get("id") in (s.m.get("members") or {})
    if party_id is not None:
        found = _require_active_party(party_id, who.get("id"))
        if found:
            return
    if joined:
        return
    raise HTTPException(403, "join this stack first")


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

    _require_stack_officer(body.party_id, who.get("id"))
    from .party_logic import party_blocks_new_stack

    blocked = party_blocks_new_stack(body.party_id)
    if blocked:
        raise HTTPException(409, blocked)
    stack_id = uuid.uuid4().hex[:12]
    try:
        live = dict(body.live or {})
        host_mode = None
        if body.party_id is not None and "defer_full_outputs" not in live:
            # A party stack publishes the preview as each sub lands. The full master waits.
            live["defer_full_outputs"] = True
        if body.party_id is not None:
            try:
                from .db import session as db_session
                from .mobile_host import host_mode_of, live_params_for_party
                from .models import Party

                with db_session() as db:
                    party = db.get(Party, int(body.party_id))
                    extra = live_params_for_party(party)
                    host_mode = host_mode_of(party) if party is not None else None
                if extra:
                    # Mobile Host constraints win: preview resolution, binned frames, no full-res live fold.
                    live.update(extra)
            except Exception:
                pass
        s = StackSession.create(stacks_root() / stack_id, name=body.name, session_id=stack_id,
                                integration=body.integration, stretch=body.stretch, live=live,
                                party_id=body.party_id, host_mode=host_mode)
    except SessionError as exc:
        raise HTTPException(exc.code, str(exc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    s.join(who["id"], who["name"], host=True)
    if body.party_id is not None:
        try:
            from .party_logic import target_guard_for

            guard = target_guard_for(body.party_id)
            if guard:
                with s._locked():
                    s.m["target_guard"] = guard
        except Exception:
            pass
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
            if party_id is not None and st.get("party_id") != party_id:
                continue
            if not _stack_listed_for(st.get("party_id"), who.get("id")):
                continue
            joined = any(m["id"] == who["id"] and m["status"] == ACTIVE for m in st["members"])
            out.append({"id": st["id"], "name": st["name"], "party_id": st.get("party_id"), "joined": joined,
                        "accepted": st["counts"].get("accepted", 0)})
    return {"stacks": out}


from . import party_end_cache as _pec  # noqa: E402

PARTY_END_TTL_S = _pec.TTL_S
_party_end_cache = _pec._cache  # same dict (tests clear it)


def _reject_closed_party(party_id) -> None:
    """A closed party keeps its stack and refuses new subs. Legacy stacks have no party id."""
    ended, _closed_at = _party_end(party_id)
    if ended:
        raise HTTPException(status_code=409, detail="This party is closed. It no longer accepts subs.")


def _party_end(party_id) -> tuple[bool, datetime | None]:
    """(ended, closed_at) of a stack's party; (False, None) without a party or a database. Phones poll GET
    /stacks/{id} every few seconds: the answer is cached per party (app/party_end_cache.py) instead of opening a
    database session per poll. Ending or reopening a party forgets the entry (P3-G), so the next poll is fresh."""
    if not party_id:
        return False, None
    hit = _pec.get(party_id, ttl=PARTY_END_TTL_S)
    if hit is not None:
        return hit
    try:
        from .db import session
        from .models import Party
        with session() as db:
            p = db.get(Party, int(party_id))
            out = (p is not None and p.status == "closed"), (p.closed_at if p is not None else None)
    except Exception:
        return False, None
    _pec.put(party_id, out[0], out[1])
    return out


@router.get("/{stack_id}")
def get_stack(stack_id: str, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _require_stack_read(s, who)
    out = s.status()
    ended, closed_at = _party_end(s.m.get("party_id"))
    if ended:
        out["raw"] = s.raw_summary(closed_at, True)
    rendered = int(((s.m.get("last_render") or {}).get("version")) or 0)
    from .engine.progressive import progressive_payload
    out.update(progressive_payload(stack_id, s.root, live_preview_token(stack_id), rendered))
    out["me"] = str(who["id"])  # the caller's member id: the phone shows only their own calibration notes
    latest_light = next((sub for sub in reversed(s.m["subs"].values())
                         if sub["member"] == out["me"] and sub["status"] == "accepted"), None)
    latest_warning = (latest_light or {}).get("calibration_warnings")
    if latest_warning:
        out["calibration_warnings"] = latest_warning
    return _public(out)


class JoinBody(BaseModel):
    rig_id: int | None = None  # which Profile rig this member uses here (default rig when omitted)


def rig_snapshot_for(who: dict, rig_id: int | None) -> dict | None:
    """The member's Profile rig as a snapshot (rigs.snapshot); None without rigs or a database."""
    try:
        from .db import session
        from .rigs_routes import user_rig_snapshot

        with session() as db:
            return user_rig_snapshot(db, int(who["id"]), rig_id)
    except HTTPException:
        raise
    except Exception:
        return None


@router.post("/{stack_id}/join")
def join_stack(stack_id: str, body: JoinBody | None = None, who: dict = Depends(current_member)):
    s = _open(stack_id)
    ended, _closed_at = _party_end(s.m.get("party_id"))
    if ended:
        raise HTTPException(status_code=409, detail="This party is over.")
    _require_active_party(s.m.get("party_id"), who.get("id"))
    try:
        return s.join(who["id"], who["name"], rig=rig_snapshot_for(who, (body or JoinBody()).rig_id))
    except SessionError as exc:
        raise HTTPException(exc.code, str(exc))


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


QUICK_PREVIEW_MAX = 8 * 1024 * 1024


def _reject_not_fits(head: bytes, filename: str | None) -> None:
    """QA ec77050 P3-1: a non-FITS file got 202 and failed later. A FITS file starts with SIMPLE  = in its first card."""
    if not head.startswith(b"SIMPLE  ="):
        raise HTTPException(415, f"{filename or 'file'} is not a FITS file (no FITS header); send the .fit/.fits from the ASIAIR")


def _reject_not_light(head: bytes, filename: str | None) -> None:
    """Lights may be FITS, XISF, or 16-bit TIFF. Calibration uploads stay FITS-only."""
    from .engine.frameio import LIGHT_FORMAT_HELP, frame_kind
    from .engine.seestar import is_stacked_name

    if filename and is_stacked_name(filename):
        raise HTTPException(
            422,
            f"{filename} is a Seestar on-device stack (Stacked_*.fit), not a light frame. Upload the individual Light_*.fit subs.",
        )
    if frame_kind(head) is None:
        raise HTTPException(
            415,
            f"{filename or 'file'} is not a light frame (no FITS, XISF, or TIFF header); {LIGHT_FORMAT_HELP}",
        )


def _reject_truncated(path: Path, filename: str | None):
    """Never parse (or stack) a partial copy: 422 with the real reason instead of a decoder error."""
    from .engine.frameio import bayer_problem, frame_kind, validate_light_file

    with open(path, "rb") as fh:
        head = fh.read(2880 * 36)
    _reject_not_light(head, filename)
    kind = frame_kind(head)
    if kind == "fits":
        # QA e8cd59c P3: an invalid Bayer pattern was accepted silently (and stacked wrong). Refuse it before the 202.
        m = re.search(rb"BAYERPAT= *'([^']*)'", head[:2880 * 36])
        if m and m.group(1).strip().upper() not in (b"", b"RGGB", b"BGGR", b"GRBG", b"GBRG"):
            raise HTTPException(422, f"{filename or 'file'}: unknown Bayer pattern {m.group(1).decode('latin-1').strip()!r} (RGGB, BGGR, GRBG or GBRG)")
        why = truncation_problem(head, path.stat().st_size, filename or "sub")
        if why:
            raise HTTPException(422, why)
        stackcnt = re.search(rb"STACKCNT= *([0-9]+)", head[:2880 * 36])
        if stackcnt and int(stackcnt.group(1)) > 1:
            raise HTTPException(
                422,
                f"{filename or 'file'} is a stacked frame (STACKCNT {stackcnt.group(1).decode()}), not a light sub.",
            )
        return
    try:
        _image, header, _info = validate_light_file(path, filename)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    why = bayer_problem(header, filename)
    if why:
        raise HTTPException(422, why)


@router.post("/{stack_id}/quick_preview")
async def quick_preview(stack_id: str, request: Request, late: bool = False, filename: str | None = None,
                        who: dict = Depends(current_member)):
    """QA ec77050 P2-1: a reduced first preview from the phone while the first full light is still crossing a slow
    ASIAIR link. The body is a small FITS (raw bytes, application/fits; a few hundred KB to a few MB). Shown until the
    first real Live view; never stacked."""
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > QUICK_PREVIEW_MAX:
            raise HTTPException(413, "a quick preview is a reduced frame (at most 8 MiB)")
    if late:
        return await run_in_threadpool(_late_quick_look, stack_id, body, who, (filename or "")[:200] or None)
    return await run_in_threadpool(_quick_preview, stack_id, body, who)


def _late_quick_look(stack_id: str, body: bytes, who: dict, filename: str | None) -> dict:
    """QA 263bb4b P2-1: the reduced frame of a light found while calibration is copied on a slow link: folded into the
    Live view provisionally (see StackSession.late_quick_look). Before any light is stacked it is a normal first look."""
    s = _open(stack_id)
    if _member_of(s, who)["status"] != ACTIVE:
        raise HTTPException(409, "you left this party; rejoin to add subs")
    _reject_not_fits(body[:2880], "quick preview")
    if not s.accepted_ids():
        return _quick_preview(stack_id, body, who)
    lock = _lock(stack_id)
    if not lock.try_shared(20.0):  # a master rebuild / recalibration holds the stack: the real light is what counts
        return {"used": False, "reason": "busy"}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "late.fits"
            path.write_bytes(body)
            try:
                info = _open(stack_id).late_quick_look(path, who["id"], filename)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                raise HTTPException(422, f"quick look unreadable: {exc}")
    finally:
        lock.release_shared()
    return {"used": bool(info and info.get("used")), "late_quick_look": info}


def _quick_preview(stack_id: str, body: bytes, who: dict) -> dict:
    s = _open(stack_id)
    if _member_of(s, who)["status"] != ACTIVE:
        raise HTTPException(409, "you left this party; rejoin to add subs")
    _reject_not_fits(body[:2880], "quick preview")
    lock = _lock(stack_id)
    if not lock.acquire(blocking=False):  # a light is being ingested: its real Live view is seconds away
        return {"used": False, "reason": "busy"}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "quick.fits"
            path.write_bytes(body)
            try:
                info = _open(stack_id).quick_preview(path, who["id"])
            except (OSError, ValueError, TypeError, KeyError) as exc:
                raise HTTPException(422, f"quick preview unreadable: {exc}")
    finally:
        lock.release()
    return {"used": info is not None, "quick_preview": info}


def _host_guards(filename: str | None, size: int | None, member: str | None, head: bytes | None = None,
                 *, count_rate: bool = True) -> None:
    if os.environ.get("HOST_MODE") != "1":
        return
    from host.core.limits import enforce_host_upload
    enforce_host_upload(filename, size, member, head, count_rate=count_rate)


def _host_stack_slot():
    from contextlib import nullcontext
    if os.environ.get("HOST_MODE") != "1":
        return nullcontext()
    try:
        from host.core.limits import concurrent_stack_slot
        slots = int(os.environ.get("HOST_MAX_CONCURRENT_STACKS") or "1")
    except Exception:
        return nullcontext()
    return concurrent_stack_slot(slots)


def _host_budget():
    if os.environ.get("HOST_MODE") != "1":
        return None
    from host.core.limits import host_upload_budget
    return host_upload_budget()


def _reject_declared_length(request: Request) -> None:
    budget = _host_budget()
    if budget is None or request is None:
        return
    from host.core.limits import content_length_over_cap, too_large
    cap, mb = budget
    if content_length_over_cap(request.headers.get("content-length"), cap):
        raise too_large(mb)


def _copy_capped(src, dest, cap: int | None, mb: int | None) -> int:
    """Copy until cap+1. Delete dest and answer 413 instead of keeping the partial file."""
    from host.core.limits import too_large
    written = 0
    try:
        with open(dest, "wb") as fh:
            while True:
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                if cap is not None and written + len(chunk) > cap:
                    raise too_large(mb or 400)
                fh.write(chunk)
                written += len(chunk)
    except Exception:
        Path(dest).unlink(missing_ok=True)
        raise
    if os.environ.get("HOST_MODE") == "1" and written:
        from host.core.disk import note_host_write
        note_host_write(written)
    return written


@router.post("/{stack_id}/subs")
def upload_sub(stack_id: str, file: UploadFile = File(...), rig: str = Form("default"),
               rig_id: int | None = Form(None), frame_type: str = Form("light"),
               upload_id: str | None = Form(None), job_id: str | None = Form(None),
               who: dict = Depends(current_member), request: Request = None):
    _reject_declared_length(request)
    _host_guards(file.filename, None, str(who["id"]))
    _reject_cancelled(stack_id, str(who["id"]), job_id)
    ftype = (frame_type or "light").strip().lower()
    rig = _require_rig(rig)
    s = _open(stack_id)
    _reject_closed_party(s.m.get("party_id"))
    if ftype in CAL_KINDS:
        # Calibration frames from the phone's ASIAIR pull: stored by type now (fast); the rig's masters are
        # rebuilt once, CAL_DEBOUNCE_S after the last frame (or right before the next light), not per file.
        _enforce_party_right(s.m.get("party_id"), who.get("id"), "upload")
        info = upload_calibration(stack_id, ftype, [file], rig, who, defer=True, rig_id=rig_id)
        return {"sub": {"id": f"cal-{ftype}-{info['frames'][ftype]}", "status": "calibration", "frame_type": ftype,
                        "filename": file.filename}, "calibration": info}
    if ftype != "light":
        raise HTTPException(422, f"frame_type must be light or one of {sorted(CAL_KINDS)}")
    s = _open(stack_id)
    mem = _member_of(s, who)
    if mem["status"] != ACTIVE:
        raise HTTPException(409, "you left this party; rejoin to add subs")
    _enforce_party_right(s.m.get("party_id"), who.get("id"), "upload")
    if ASYNC_INGEST:
        return _ingest_async(stack_id, file, rig, rig_id, who, upload_id)
    return _ingest_sync(stack_id, file, rig, rig_id, who, upload_id)


def _claim_pending(stack_id: str, key: str) -> dict | None:
    """Reserve this sha in the in-flight registry the guest path already uses.

    Returns the existing record when the sha is already stored or already claimed, and does not
    replace that claim. The caller must not clear a claim it does not own.

    The manifest is read before the lock. The claim itself stays inside the lock, and
    ``_store_sub`` checks the sha again, so two callers still cannot both store it.
    """
    try:
        stored = _open(stack_id)
    except Exception:
        stored = None
    already = None
    if stored is not None:
        for sub in stored.m["subs"].values():
            if sub.get("sha256") == key and not sub.get("ingest_error"):
                already = {**sub, "duplicate": True}
                break
    with _ingest_lock:
        bucket = _inflight.setdefault(stack_id, {})
        existing = bucket.get(key)
        if existing:
            return {**existing, "duplicate": True}
        if already is not None:
            return already
        bucket[key] = {"id": key, "status": "sync", "sha256": key}
        return None


def _clear_pending(stack_id: str, key: str) -> None:
    with _ingest_lock:
        _inflight.get(stack_id, {}).pop(key, None)


def _ingest_sync(stack_id: str, file: UploadFile, rig: str, rig_id: int | None, who: dict,
                 upload_id: str | None, content_sha: str | None = None, frame_type: str | None = None):
    """The synchronous light path. Host pulls call this directly so ASYNC_INGEST stays as it is.

    The sha is claimed before the slow register, same as a guest upload. The mark is cleared when
    this call returns, including when the frame is rejected or the live view never starts, so a
    restack cannot wait on it forever. A full restack still yields while the mark is set.
    """
    pending_key = (upload_id or "")[:UPLOAD_ID_MAX] or uuid.uuid4().hex
    duplicate = _claim_pending(stack_id, pending_key)
    if duplicate is not None:
        try:
            version = _open(stack_id).m["version"]
        except Exception:
            version = None
        return {"sub": duplicate, "version": version}
    try:
        return _ingest_sync_body(
            stack_id, file, rig, rig_id, who, upload_id, pending_key, content_sha, frame_type,
        )
    finally:
        # Always, including errors, rejected frames, and a live view that never runs.
        # Leaving the mark set makes the full restack wait forever. A duplicate claim
        # belongs to the other caller and is not cleared here.
        _clear_pending(stack_id, pending_key)


def _ingest_sync_body(stack_id: str, file: UploadFile, rig: str, rig_id: int | None, who: dict,
                      upload_id: str | None, pending_key: str, content_sha: str | None = None,
                      frame_type: str | None = None) -> dict:
    s = _open(stack_id)
    _reject_closed_party(s.m.get("party_id"))
    key = s.rig_key(who["id"], rig, (rig_snapshot_for(who, rig_id) or {}).get("rig_id") if rig_id else None)
    if flush_calibration(stack_id, who["id"], key):  # frames still waiting for a master rebuild calibrate this light
        s = _open(stack_id)  # re-read the manifest the rebuild just updated
    staging = s.root if os.name == "nt" and os.environ.get("HOST_MODE") == "1" else None
    with tempfile.TemporaryDirectory(dir=staging) as tmp:
        path = Path(tmp) / "sub.fits"
        budget = _host_budget()
        if budget is None:
            with open(path, "wb") as fh:
                shutil.copyfileobj(file.file, fh)
        else:
            _copy_capped(file.file, path, budget[0], budget[1])
        with open(path, "rb") as fh:
            _host_guards(file.filename, path.stat().st_size, str(who["id"]), fh.read(80), count_rate=False)
        _reject_truncated(path, file.filename)
        background = BACKGROUND_INTEGRATE and s.m["live"].get("write_outputs", True)
        # Shared, like the async ingest path, so two host lights can register at once.
        with _lock(stack_id).shared():
            s = _open(stack_id)  # inside the lock: a retry's sha256 duplicate check sees the first copy
            try:
                profile = rig_snapshot_for(who, rig_id) if rig_id else None
                rec = s.add_sub(who["id"], path, rig=s.rig_key(who["id"], rig, (profile or {}).get("rig_id")),
                                filename=file.filename or "sub.fits", rig_profile=profile or who.get("rig_profile"),
                                integrate_now=None if not background else False, upload_id=upload_id,
                                content_sha=content_sha, frame_type=frame_type)
            except SessionError as exc:
                raise HTTPException(exc.code, str(exc))
    if background and rec.get("status") == "accepted" and not rec.get("duplicate"):
        try:
            _schedule_live(stack_id, rec["id"], pending_key)
        finally:
            # The full master waits when this party only publishes the preview per sub.
            if not _open(stack_id)._defer_full_products():
                _schedule_integrate(stack_id, rec["id"])
    if rec.get("status") not in {"failed", "rejected"} and not rec.get("duplicate"):
        from host.core.ingest import note_guest_frame
        note_guest_frame(who)
    return {"sub": rec, "version": s.m["version"]}



# ---------------------------------------------------------------- streamed upload (upload while the phone reads)
# The phone reads a 52 MB light from the ASIAIR at 0.5-5 MB/s. Instead of waiting for the whole file and then
# uploading it, it appends each piece it has read: POST .../subs/stream (start or resume: returns the offset the
# server has), PUT .../subs/stream/{token} with Upload-Offset (raw bytes), POST .../complete (then exactly like
# POST /subs: truncation check, idempotent by content, 202 + background stacking). Pieces live in
# incoming/stream-<token>.stream (not *.part, which startup clears).
class StreamStart(BaseModel):
    upload_id: str
    filename: str
    size: int
    rig: str = "default"
    rig_id: int | None = None
    frame_type: str = "light"
    restart: bool = False  # drop bytes an earlier attempt left (the phone reads the file from the start again)
    job_id: str | None = None  # the phone's copy job: once that job is cancelled or replaced, its streams get 409


# QA e8cd59c P1-A: Cancel/Replace on the phone must stop lights that are already streaming. The phone tells the server
# (POST .../jobs/{job_id}/cancel); from then on every start/PUT/complete/POST /subs carrying that job id gets 409 and
# the job's half-sent streams are dropped. Kept per stack and member in <stack>/cancelled_jobs.json (last 200).
_cancel_lock = threading.Lock()
UPLOAD_ID_MAX = 128


def _cancelled_path(stack_id: str) -> Path:
    return stacks_root() / stack_id / "cancelled_jobs.json"


def _job_cancelled(stack_id: str, member: str, job_id: str | None) -> bool:
    if not job_id:
        return False
    p = _cancelled_path(stack_id)
    try:
        return f"{member}:{job_id}" in json.loads(p.read_text())
    except (OSError, ValueError):
        return False


def _reject_cancelled(stack_id: str, member: str, job_id: str | None) -> None:
    if _job_cancelled(stack_id, member, job_id):
        raise HTTPException(409, "this copy job was cancelled or replaced on the phone; its files are not added")


STREAM_MAX_BYTES = 400 * 1024 * 1024


def _stream_paths(stack_id: str, who: dict, token: str) -> tuple[Path, Path]:
    if not re.match(r"^[a-f0-9]{24}$", token or ""):
        raise HTTPException(404, "no such upload")
    inc = _incoming(stack_id)
    return inc / f"stream-{token}.stream", inc / f"stream-{token}.meta"


def _drop_stream(data: Path, meta_path: Path) -> None:
    data.unlink(missing_ok=True)
    meta_path.unlink(missing_ok=True)


@router.post("/{stack_id}/subs/stream")
def stream_start(stack_id: str, body: StreamStart, who: dict = Depends(current_member)):
    _host_guards(body.filename, body.size, str(who["id"]))
    s = _open(stack_id)
    mem = _member_of(s, who)
    if mem["status"] != ACTIVE:
        raise HTTPException(409, "you left this party; rejoin to add subs")
    _enforce_party_right(s.m.get("party_id"), who.get("id"), "upload")
    ftype = (body.frame_type or "light").strip().lower()
    if ftype != "light" and ftype not in CAL_KINDS:
        raise HTTPException(422, f"frame_type must be light or one of {sorted(CAL_KINDS)}")
    if not (0 < body.size <= STREAM_MAX_BYTES):
        raise HTTPException(422, "size must be between 1 byte and 400 MB")
    body.rig = _require_rig(body.rig)
    _reject_cancelled(stack_id, str(who["id"]), body.job_id)
    token = hashlib.sha256(f"{who['id']}:{body.upload_id}".encode()).hexdigest()[:24]
    data, meta = _stream_paths(stack_id, who, token)
    old = json.loads(meta.read_text()) if meta.exists() else None
    if old and (body.restart or old.get("size") != body.size or old.get("filename") != body.filename):
        data.unlink(missing_ok=True)  # a different file under the same upload_id: start over
        old = None
    if not old:
        meta.write_text(json.dumps({"member": str(who["id"]), "upload_id": body.upload_id[:UPLOAD_ID_MAX], "filename": body.filename[-240:],
                                    "size": body.size, "rig": body.rig, "rig_id": body.rig_id, "frame_type": ftype,
                                    "job_id": (body.job_id or "")[:80] or None}))
    if not data.exists():
        data.touch()
    return {"token": token, "offset": data.stat().st_size, "size": body.size}


@router.put("/{stack_id}/subs/stream/{token}")
async def stream_append(stack_id: str, token: str, request: Request, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _enforce_party_right(s.m.get("party_id"), who.get("id"), "upload")
    data, meta = _stream_paths(stack_id, who, token)
    if not meta.exists() or json.loads(meta.read_text()).get("member") != str(who["id"]):
        raise HTTPException(404, "no such upload")
    _reject_cancelled(stack_id, str(who["id"]), json.loads(meta.read_text()).get("job_id"))
    size = int(json.loads(meta.read_text())["size"])
    try:
        offset = int(request.headers.get("upload-offset", ""))
    except ValueError:
        raise HTTPException(400, "send the Upload-Offset header")
    chunk_cap = 8 * 1024 * 1024
    declared = request.headers.get("content-length")
    if declared is not None and declared.strip():
        try:
            announced = int(declared)
        except ValueError:
            announced = None
        if announced is not None and announced > chunk_cap:
            raise HTTPException(413, "That chunk is too large. The limit is 8 MiB.")
        if announced is not None and announced > max(0, size - offset):
            raise HTTPException(422, f"more bytes than the announced size ({size})")
    else:
        announced = None
    parts = []
    total = 0
    async for piece in request.stream():
        total += len(piece)
        if total > chunk_cap:
            raise HTTPException(413, "That chunk is too large. The limit is 8 MiB.")
        if offset + total > size:
            raise HTTPException(422, f"more bytes than the announced size ({size})")
        parts.append(piece)
    body = b"".join(parts)
    # A declared length that is not the bytes we actually received is a 400 every time.
    # Leaving it to the server made this answer depend on which HTTP stack read the body.
    if announced is not None and announced != len(body):
        raise HTTPException(400, "Content-Length does not match the body.")
    if declared is not None and str(declared).strip() and announced is None:
        raise HTTPException(400, "Content-Length is not a whole number of bytes.")
    have = data.stat().st_size if data.exists() else 0
    if offset != have:
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": f"offset mismatch: the server has {have} bytes", "offset": have}, status_code=409)
    if offset == 0 and os.environ.get("HOST_MODE") == "1":
        from host.core.limits import enforce_fits_header
        try:
            enforce_fits_header(body[:80])
        except HTTPException:
            # The start files are still empty: this chunk was refused before it was written.
            _drop_stream(data, meta)
            raise
    if have + len(body) > size:
        raise HTTPException(422, f"more bytes than the announced size ({size})")
    with open(data, "ab") as fh:
        fh.write(body)
    if os.environ.get("HOST_MODE") == "1" and body:
        from host.core.disk import note_host_write
        note_host_write(len(body))
    return {"offset": have + len(body), "size": size}


@router.post("/{stack_id}/subs/stream/{token}/complete")
def stream_complete(stack_id: str, token: str, who: dict = Depends(current_member)):
    data, meta_path = _stream_paths(stack_id, who, token)
    if not meta_path.exists():
        raise HTTPException(404, "no such upload")
    meta = json.loads(meta_path.read_text())
    if meta.get("member") != str(who["id"]):
        raise HTTPException(404, "no such upload")
    if _job_cancelled(stack_id, str(who["id"]), meta.get("job_id")):
        _drop_stream(data, meta_path)
        raise HTTPException(409, "this copy job was cancelled or replaced on the phone; its files are not added")
    have = data.stat().st_size if data.exists() else 0
    if have != int(meta["size"]):
        # Nothing arrived: the start files are empty. A partial stream stays so the rest can be sent.
        if have == 0:
            _drop_stream(data, meta_path)
        raise HTTPException(409, f"{meta['filename']}: {have} of {meta['size']} bytes arrived; send the rest first")
    try:
        with open(data, "rb") as fh:
            return upload_sub(stack_id, file=UploadFile(file=fh, filename=meta["filename"]), rig=meta.get("rig") or "default",
                             rig_id=meta.get("rig_id"), frame_type=meta.get("frame_type") or "light",
                             upload_id=meta.get("upload_id"), job_id=None, who=who)
    finally:
        # A 422 from the light (a bad rig, a non-FITS file) must not leave the stream behind.
        _drop_stream(data, meta_path)

class JobCancel(BaseModel):
    reason: str = "cancelled"


@router.post("/{stack_id}/jobs/{job_id}/cancel")
def cancel_job(stack_id: str, job_id: str, body: JobCancel | None = None, who: dict = Depends(current_member)):
    """The phone cancelled or replaced a copy job: refuse anything more from it and drop its half-sent streams."""
    if not re.match(r"^[A-Za-z0-9._:-]{1,80}$", job_id or ""):
        raise HTTPException(422, "bad job id")
    s = _open(stack_id)
    _member_of(s, who)
    member = str(who["id"])
    with _cancel_lock:
        p = _cancelled_path(stack_id)
        try:
            jobs = json.loads(p.read_text())
        except (OSError, ValueError):
            jobs = {}
        jobs[f"{member}:{job_id}"] = {"at": _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime()), "reason": (body.reason if body else "cancelled")[:40]}
        jobs = dict(list(jobs.items())[-200:])
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(jobs))
        atomic_replace(tmp, p)
    dropped = 0
    for m in _incoming(stack_id).glob("stream-*.meta"):
        try:
            meta = json.loads(m.read_text())
        except (OSError, ValueError):
            continue
        if meta.get("member") == member and meta.get("job_id") == job_id:
            m.with_suffix(".stream").unlink(missing_ok=True)
            m.unlink(missing_ok=True)
            dropped += 1
    return {"cancelled": job_id, "streams_dropped": dropped}


# ---------------------------------------------------------------- async ingest
# The upload request only stores the bytes (streamed to disk while hashing) and answers 202. Calibrating,
# registering and stacking a 26 MP light took 85-200 s, longer than Cloudflare's 100 s origin limit and the
# phone's timeout; retries then re-sent 52 MB and counted the light twice. Now:
#   * idempotent: same content (sha256) from anyone already in the stack, or already in flight, is answered with the
#     same record and never processed twice (checked inside the stack lock); the client's upload_id is recorded;
#   * durable: each pending light is a file + JSON sidecar under <stack>/incoming/, re-queued at startup;
#   * one worker thread per stack processes lights in arrival order, then the coalescing integrate stacks them.
ASYNC_INGEST = os.environ.get("ASYNC_INGEST", "1") == "1"
_inflight: dict[str, dict[str, dict]] = {}  # stack_id -> sha256 -> pending record
_ingest_q: dict[str, list[str]] = {}  # stack_id -> sha256s waiting
_ingest_running: set[str] = set()
_ingest_lock = threading.Lock()


def _incoming(stack_id: str) -> Path:
    d = stacks_root() / stack_id / "incoming"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ingest_async(stack_id: str, file: UploadFile, rig: str, rig_id: int | None, who: dict, upload_id: str | None):
    from fastapi.responses import JSONResponse

    inc = _incoming(stack_id)
    h = hashlib.sha256()
    fd, tmp_name = tempfile.mkstemp(dir=inc, suffix=".part")
    try:
        budget = _host_budget()
        cap = budget[0] if budget else None
        mb = budget[1] if budget else None
        written = 0
        with os.fdopen(fd, "wb") as fh:
            while chunk := file.file.read(1024 * 1024):
                if cap is not None and written + len(chunk) > cap:
                    from host.core.limits import too_large
                    raise too_large(mb or 400)
                h.update(chunk)
                fh.write(chunk)
                written += len(chunk)
        if written and os.environ.get("HOST_MODE") == "1":
            from host.core.disk import note_host_write
            note_host_write(written)
        digest = h.hexdigest()
        with open(tmp_name, "rb") as head_fh:
            _host_guards(file.filename, os.path.getsize(tmp_name), str(who["id"]), head_fh.read(80), count_rate=False)
        _reject_truncated(Path(tmp_name), file.filename)
        # Not under the stack lock: that is held for minutes while masters are rebuilt / lights recalibrated, and a
        # light arriving then waited that long for its 202 (phone timeouts, retries). _ingest_lock is enough: the
        # worker saves the manifest (under the stack lock) BEFORE it drops the digest from _inflight (under
        # _ingest_lock), so with _ingest_lock held either _inflight or the manifest read here has it. add_sub's own
        # sha256 check stays as the last guard.
        with _ingest_lock:
            s = _open(stack_id)
            for sub in list(s.m["subs"].values()):
                if sub.get("sha256") == digest and sub.get("ingest_error"):
                    _forget_failed(s, sub)  # processing crashed last time: this retry is processed afresh
                    s = _open(stack_id)
                    break
            for sub in s.m["subs"].values():
                if sub.get("sha256") == digest:
                    return {"sub": {**sub, "duplicate": True}, "version": s.m["version"]}
            pending = _inflight.setdefault(stack_id, {}).get(digest)
            if pending:
                return JSONResponse({"sub": {**pending, "duplicate": True}, "version": s.m["version"], "processing": True}, status_code=202)
            pending = {"id": "p" + digest[:11], "status": "processing", "sha256": digest, "member": str(who["id"]),
                       "filename": file.filename or "sub.fits", "received_at": datetime.now(timezone.utc).isoformat(),
                       "upload_id": (upload_id or "")[:UPLOAD_ID_MAX] or None}
            meta = {**pending, "rig": rig, "rig_id": rig_id, "who": {"id": str(who["id"]), "name": who.get("name")}}
            atomic_replace(tmp_name, inc / f"{digest}.fits")
            tmp_name = None
            (inc / f"{digest}.json").write_text(json.dumps(meta))
            _inflight[stack_id][digest] = pending
            version = s.m["version"]
        _enqueue_ingest(stack_id, digest)
        from host.core.ingest import note_guest_frame
        note_guest_frame(who)
        return JSONResponse({"sub": pending, "version": version, "processing": True}, status_code=202)
    finally:
        if tmp_name and os.path.exists(tmp_name):
            os.unlink(tmp_name)


INGEST_WORKERS = max(1, int(os.environ.get("INGEST_WORKERS", "2")))
_ingest_busy: dict[str, int] = {}  # stack_id -> lights being calibrated/registered right now
_ingest_workers: dict[str, int] = {}  # stack_id -> worker threads alive
_has_reference: set[str] = set()


def _enqueue_ingest(stack_id: str, digest: str) -> None:
    with _ingest_lock:
        q = _ingest_q.setdefault(stack_id, [])
        if digest not in q:
            q.append(digest)
        if _ingest_workers.get(stack_id, 0) >= INGEST_WORKERS:
            return
        _ingest_workers[stack_id] = _ingest_workers.get(stack_id, 0) + 1
        _ingest_running.add(stack_id)
    threading.Thread(target=_ingest_worker, args=(stack_id,), daemon=True, name=f"ingest-{stack_id}").start()


def _stack_has_reference(stack_id: str) -> bool:
    if stack_id in _has_reference:
        return True
    try:
        if _open(stack_id).m.get("reference") is not None:
            _has_reference.add(stack_id)
            return True
    except Exception:
        pass
    return False


def _ingest_one(stack_id: str, digest: str) -> dict | None:
    """Ingest = calibrate + register one light (the slow part, ~12 s at 26 MP). Up to INGEST_WORKERS lights of a stack
    run side by side (shared stack lock; the first light, which sets the reference, alone). The Live view is NOT made
    here: the light is handed to the stack's Live thread, which folds it into running sums and pushes one new
    version per accepted light (QA ec77050 P1-1/P1-3). The light stays "pending" (lights first) until then."""
    inc = stacks_root() / stack_id / "incoming"
    path, side = inc / f"{digest}.fits", inc / f"{digest}.json"
    if not path.exists() or not side.exists():
        return None
    meta = json.loads(side.read_text())
    who, rig, rig_id = meta["who"], meta.get("rig") or "default", meta.get("rig_id")
    # Lights first: a light never waits for a pending master rebuild. It is calibrated with the masters that exist
    # now; the rebuild runs when no light is waiting and recalibrate() redoes it. Background work holding the stack
    # lock gives it back within one chunk (preempt.check), since this light is in _inflight until its Live view.
    with _lock(stack_id).shared():
        s = _open(stack_id)
        background = BACKGROUND_INTEGRATE and s.m["live"].get("write_outputs", True)
        try:
            profile = rig_snapshot_for(who, rig_id) if rig_id else None
        except Exception:
            profile = None
        rec = s.add_sub(who["id"], path, rig=s.rig_key(who["id"], rig, (profile or {}).get("rig_id")),
                        filename=meta.get("filename") or "sub.fits", rig_profile=profile,
                        integrate_now=None if not background else False, upload_id=meta.get("upload_id"))
    _notify_party(stack_id, "sub", status=rec.get("status"))
    if background and rec.get("status") == "accepted" and not rec.get("duplicate"):
        _schedule_live(stack_id, rec["id"], digest)
        return {**rec, "_live": True}
    _last_light_at[stack_id] = _time.monotonic()
    return rec


def _forget_failed(s: StackSession, sub: dict) -> None:
    with s._locked():
        s.m["subs"].pop(sub["id"], None)
    for f in (s.root / "failed").glob(f"{sub.get('sha256')}.*"):
        f.unlink(missing_ok=True)


def _capacity_error(exc: BaseException) -> bool:
    """EMFILE, ENFILE, ENOSPC, or a database that cannot be opened right now.

    These are temporary. A frame that already got 202 must stay on disk and be
    tried again. Deleting it, or failing to write the failure record and then
    deleting it, is how an accepted light was lost (QA 6375a09 P1).
    """
    import errno

    if isinstance(exc, OSError) and getattr(exc, "errno", None) in {errno.EMFILE, errno.ENFILE, errno.ENOSPC}:
        return True
    from .engine.atomic_io import is_transient_os_error
    if is_transient_os_error(exc):  # Windows sharing violation (WinError 5/32) on manifest.json etc.: retry, keep the raw
        return True
    text = str(exc).lower()
    return (
        "too many open files" in text
        or "no space left" in text
        or "unable to open database file" in text
        or "database is locked" in text
        or "database is busy" in text
    )


_ingest_retry_n: dict[tuple[str, str], int] = {}


def _defer_ingest(stack_id: str, digest: str) -> None:
    """Put the light back on the queue after a bounded delay. The incoming files stay."""
    n = _ingest_retry_n.get((stack_id, digest), 0) + 1
    _ingest_retry_n[(stack_id, digest)] = n
    delay = min(30.0, 0.25 * (2 ** min(n, 7)))

    def later() -> None:
        _enqueue_ingest(stack_id, digest)

    threading.Timer(delay, later).start()


def _ingest_failed(stack_id: str, digest: str, exc: Exception) -> None:
    """Processing crashed after the 202 (QA ec77050 P2-2: the files were deleted and the light silently lost). Keep
    the files under failed/, and record the light as failed with the reason, so the app shows it and a retry of the
    same file (sha256) is processed again."""
    root = stacks_root() / stack_id
    inc, failed = root / "incoming", root / "failed"
    failed.mkdir(exist_ok=True)
    meta = {}
    try:
        meta = json.loads((inc / f"{digest}.json").read_text())
    except Exception:
        pass
    for ext in ("fits", "json"):
        try:
            atomic_replace(inc / f"{digest}.{ext}", failed / f"{digest}.{ext}")
        except FileNotFoundError:
            pass
    try:
        s = _open(stack_id)
        with s._locked():
            if not any(x.get("sha256") == digest for x in s.m["subs"].values()):
                sid = "f" + digest[:11]
                s.m["subs"][sid] = {
                    "id": sid, "member": str((meta.get("who") or {}).get("id") or meta.get("member") or ""),
                    "rig": meta.get("rig") or "default", "filename": meta.get("filename") or "sub.fits",
                    "sha256": digest, "upload_id": meta.get("upload_id"), "received_at": meta.get("received_at"),
                    "status": "failed", "reason": f"processing error: {str(exc)[:300]} (send it again to retry)",
                    "ingest_error": True, "header": None, "quality": None, "weight": 0.0, "calibrated": [], "channel": None}
                s._event("sub", member=s.m["subs"][sid]["member"], sub=sid, status="failed", reason="processing error")
        _notify_party(stack_id, "sub", status="failed")
    except Exception as exc2:
        log.warning("could not record failed ingest %s/%s: %s", stack_id, digest[:12], exc2)


def _ingest_worker(stack_id: str) -> None:
    while True:
        with _ingest_lock:
            q = _ingest_q.get(stack_id) or []
            first_running = _ingest_busy.get(stack_id, 0) > 0 and not _stack_has_reference(stack_id)
            if not q or first_running:  # done, or the reference light runs alone (its worker carries on the queue)
                _ingest_workers[stack_id] = _ingest_workers.get(stack_id, 1) - 1
                if _ingest_workers[stack_id] <= 0:
                    _ingest_workers.pop(stack_id, None)
                    _ingest_running.discard(stack_id)
                return
            digest = q.pop(0)
            _ingest_busy[stack_id] = _ingest_busy.get(stack_id, 0) + 1
        handed = False
        keep = False  # temporary failure: the bytes that already got a 202 stay in incoming/
        try:
            rec = _ingest_one(stack_id, digest)
            handed = bool(rec and rec.get("_live"))
            if rec and rec.get("status") == "accepted":
                _has_reference.add(stack_id)
                _ingest_retry_n.pop((stack_id, digest), None)
        except SessionError as exc:  # left the stack meanwhile: a content reason, not a resource one
            log.warning("ingest dropped %s/%s: %s", stack_id, digest[:12], exc)
        except Exception as exc:
            if _capacity_error(exc):
                # Do not move or delete. The next pass, or resume_incoming after a crash, stacks it.
                keep = True
                _defer_ingest(stack_id, digest)
                if _ingest_retry_n.get((stack_id, digest), 0) in {1, 8}:
                    log.warning("ingest deferred %s/%s: %s", stack_id, digest[:12], exc)
            else:
                log.warning("ingest failed for %s/%s: %s", stack_id, digest[:12], exc)
                _ingest_failed(stack_id, digest, exc)
                inc = stacks_root() / stack_id / "incoming"
                if (inc / f"{digest}.fits").exists():
                    # The failure record could not be written (often the same EMFILE). Keep the bytes.
                    keep = True
                    _defer_ingest(stack_id, digest)
        finally:
            if not keep:
                inc = stacks_root() / stack_id / "incoming"
                for f in (inc / f"{digest}.fits", inc / f"{digest}.json"):
                    try:
                        f.unlink()
                    except FileNotFoundError:
                        pass
            with _ingest_lock:
                _ingest_busy[stack_id] = max(0, _ingest_busy.get(stack_id, 1) - 1)
                if not handed and not keep:
                    _inflight.get(stack_id, {}).pop(digest, None)
                more = bool(_ingest_q.get(stack_id)) and _ingest_workers.get(stack_id, 0) < INGEST_WORKERS
                if more:  # e.g. the reference light is in: a second worker may join now
                    _ingest_workers[stack_id] = _ingest_workers.get(stack_id, 0) + 1
            if more:
                threading.Thread(target=_ingest_worker, args=(stack_id,), daemon=True, name=f"ingest-{stack_id}").start()


# ---------------------------------------------------------------- Live view thread (one per stack)
_live_q: dict[str, list[tuple[str, str]]] = {}
_live_running: set[str] = set()
_live_lock = threading.Lock()


def _schedule_live(stack_id: str, sid: str, digest: str) -> None:
    with _live_lock:
        _live_q.setdefault(stack_id, []).append((sid, digest))
        if stack_id in _live_running:
            return
        _live_running.add(stack_id)
    threading.Thread(target=_live_worker, args=(stack_id,), daemon=True, name=f"live-{stack_id}").start()


def _preview_interval_s() -> float:
    """How often to rewrite preview.png. 0 means every accepted light. The last queued light always publishes."""
    try:
        return max(0.0, float(os.environ.get("LIVE_PREVIEW_INTERVAL_S", "0")))
    except ValueError:
        return 0.0


_last_preview_at: dict[str, float] = {}


def _live_worker(stack_id: str) -> None:
    """Fold each accepted light into the Live view (running sums at preview size, constant cost) and push one new
    version per light, in the order lights finish ingest. Then the full-resolution restack is scheduled for later.

    Rewriting the PNG can be throttled with LIVE_PREVIEW_INTERVAL_S. The running stack is updated either way,
    and the last light in the queue always rewrites preview.png and live_stf.npz.
    """
    while True:
        with _live_lock:
            q = _live_q.get(stack_id) or []
            if not q:
                _live_running.discard(stack_id)
                return
            sid, digest = q.pop(0)
            more = bool(q)
        try:
            now = _time.monotonic()
            interval = _preview_interval_s()
            due = interval <= 0 or (now - _last_preview_at.get(stack_id, 0.0)) >= interval
            publish = (not more) or due
            with _lock(stack_id).shared():
                _open(stack_id).live_preview(publish=publish)
            if publish:
                _last_preview_at[stack_id] = now
        except Exception as exc:
            log.warning("live preview failed for %s: %s", stack_id, exc)
        finally:
            # Skipped, failed, or finished: this light must not stay in progress.
            _last_light_at[stack_id] = _time.monotonic()
            _clear_pending(stack_id, digest)
        if not _open(stack_id)._defer_full_products():
            _schedule_integrate(stack_id, sid)  # full-resolution master later, when no light is waiting


def refresh_live_looks(limit: int | None = None) -> int:
    """QA e8cd59c P2-F: once at startup, in the background: stacks whose Live JPEG came from an older Live stretch get it
    re-rendered (one at a time, nice, under the stack lock), so existing parties show the current look without
    waiting for a new sub. Returns how many were refreshed."""
    n = 0
    root = stacks_root()
    if not root.exists():
        return 0
    for d in sorted(root.iterdir(), key=lambda p: -p.stat().st_mtime):
        if limit is not None and n >= limit:
            break
        if not _ID.match(d.name) or not (d / "manifest.json").exists():
            continue
        try:
            s = _open(d.name)
            if not s.live_look_outdated():
                continue
            with _lock(d.name):
                if _open(d.name).refresh_live_look():
                    n += 1
        except Exception as exc:  # never block startup on one bad stack
            log.warning("live look refresh failed for %s: %s", d.name, exc)
    return n


def start_live_look_refresh() -> None:
    t = threading.Thread(target=lambda: (os.nice(5) if hasattr(os, "nice") else None, refresh_live_looks()),
                         name="live-look-refresh", daemon=True)
    t.start()


def processing_count(stack_id: str) -> int:
    """Lights received but not yet a sub (a light already stored as a sub that waits for its Live view counts once)."""
    with _ingest_lock:
        pending = set(_inflight.get(stack_id, {}))
    if not pending:
        return 0
    try:
        stored = {x.get("sha256") for x in _open(stack_id).m["subs"].values()}
    except Exception:
        stored = set()
    return len(pending - stored)


def resume_incoming() -> int:
    """At startup: re-queue lights that were stored but not processed before a restart."""
    root = stacks_root()
    n = 0
    if not root.exists():
        return 0
    for side in root.glob("*/incoming/*.json"):
        stack_id, digest = side.parent.parent.name, side.stem
        try:
            meta = json.loads(side.read_text())
        except ValueError:
            continue
        if not (side.parent / f"{digest}.fits").exists():
            side.unlink(missing_ok=True)
            continue
        with _ingest_lock:
            _inflight.setdefault(stack_id, {})[digest] = {k: meta.get(k) for k in ("id", "status", "sha256", "member", "filename", "received_at", "upload_id")}
        _enqueue_ingest(stack_id, digest)
        n += 1
    for part in root.glob("*/incoming/*.part"):
        part.unlink(missing_ok=True)
    return n


def resume_calibration(max_age_h: float = 6.0) -> int:
    """At startup: master rebuilds / recalibrations are in-memory timers, so a restart between the last calibration
    frame and the rebuild left the stack uncalibrated until the next light. Re-schedule work that was cut off:
    frames received after the masters were built (rebuild, then recalibrate), or lights stale against the current
    masters (recalibrate). Only recent work (last frame within max_age_h)."""
    root = stacks_root()
    if not root.exists():
        return 0
    now = datetime.now(timezone.utc)

    def ts(v):
        from app.utc_time import parse_utc

        return parse_utc(v)
    n = 0
    for index_path in root.glob("*/calib/*/*/raw/frames.json"):
        rig_dir = index_path.parent.parent
        rig, member_id, stack_id = rig_dir.name, rig_dir.parent.name, rig_dir.parent.parent.parent.name
        try:
            frames = json.loads(index_path.read_text())
            last = max((t for t in (ts(e.get("received_at")) for e in frames) if t), default=None)
            if not last or (now - last).total_seconds() > max_age_h * 3600:
                continue
            s = _open(stack_id)
            info = (s.m.get("calibration") or {}).get(member_id, {}).get(rig) or {}
            built = ts(info.get("updated_at")) if info else None
            if not built or built < last:
                _schedule_calibration(stack_id, member_id, rig)  # rebuild (debounced), then recalibrate
                n += 1
            elif s.calibration_state().get("stale"):
                _schedule_recalibrate(stack_id, member_id, rig)
                n += 1
        except Exception as exc:
            log.warning("resume_calibration skipped %s: %s", index_path, exc)
    return n


def wait_ingest(timeout: float = 120.0) -> None:
    """Tests: block until every stored light has been processed."""
    import time as _t
    end = _t.time() + timeout
    while _t.time() < end:
        with _ingest_lock:
            if not _ingest_running and not any(_inflight.values()) and not _live_running:
                return
        _t.sleep(0.05)


log = logging.getLogger("stacktogether.engine")
BACKGROUND_INTEGRATE = os.environ.get("BACKGROUND_INTEGRATE", "1") == "1"
_integrate_state: dict[str, dict] = {}
_integrate_state_lock = threading.Lock()


# ---------------------------------------------------------------- lights first
# A light that has arrived (202) and is not yet in the Live view is "pending". Background work (master rebuilds,
# late recalibration, the full-resolution rejection integration and its outputs) waits while one is pending, and
# when it already holds the stack lock it stops at the next chunk (preempt.Preempted) and is retried later.
REFINE_DELAY_S = float(os.environ.get("REFINE_DELAY_S", "20"))  # quiet time after a light before the full restack
_last_light_at: dict[str, float] = {}
_refine_kick = threading.Event()  # tests: skip the quiet delay


def _light_pending(stack_id: str) -> bool:
    with _ingest_lock:
        return bool(_inflight.get(stack_id))


def _wait_no_lights(stack_id: str, timeout: float = 3600.0) -> None:
    end = _time.monotonic() + timeout
    while _light_pending(stack_id) and _time.monotonic() < end and not stopping(stack_id):
        _time.sleep(0.2)


# ---- stopping a stack's background work (QA mem-fixes P3-6): an admin delete marks the stack stopping, which
# preempts its running job between strips (the same preempt.check() points a waiting light uses), makes the workers
# exit instead of retrying, cancels its debounced master rebuild and refuses new background jobs for it. The delete
# then gets the stack lock within one strip instead of waiting out a whole recalibration (~170 s at QA).
_stopping: dict[str, float] = {}
_stopping_lock = threading.Lock()


def stopping(stack_id: str) -> bool:
    return stack_id in _stopping


def stop_stack(stack_id: str) -> dict:
    """Stop and drop this stack's background jobs (master rebuild, recalibration, integration, enhance).
    Returns what was cancelled. The stack stays 'stopping' for the life of the process (its directory is deleted)."""
    with _stopping_lock:
        _stopping[stack_id] = _time.time()
    out = {"rebuilds_cancelled": 0, "recal_dropped": 0, "integrate_dropped": 0}
    with _cal_pending_lock:
        for key in [k for k in _cal_pending if k[0] == stack_id]:
            _cal_pending.pop(key).cancel()
            out["rebuilds_cancelled"] += 1
    with _recal_lock:
        for key, st in _recal_state.items():
            if key[0] == stack_id and st["pending"]:
                st["pending"] = False
                out["recal_dropped"] += 1
    with _integrate_state_lock:
        st = _integrate_state.get(stack_id)
        if st and st["pending"]:
            st["pending"] = None
            out["integrate_dropped"] += 1
    for key in [k for k in list(heavy._first_wait) if isinstance(k, tuple) and len(k) > 1 and k[1] == stack_id]:
        heavy.job_done(key)  # its deferral clock goes with it
    log.info("stack %s stopping: %s", stack_id, out)
    return out


def resume_stack(stack_id: str) -> None:
    """Undo stop_stack (tests; a delete that was refused after stopping)."""
    with _stopping_lock:
        _stopping.pop(stack_id, None)


def _should_yield(stack_id: str) -> bool:
    return stack_id in _stopping or _light_pending(stack_id)


def _background(stack_id: str):
    return preempt.preemptible(lambda: _should_yield(stack_id))


def _wait_quiet(stack_id: str) -> None:
    """No light pending, and none landed for REFINE_DELAY_S (lights at a party come every exposure)."""
    while True:
        _wait_no_lights(stack_id)
        if stopping(stack_id):
            return
        left = REFINE_DELAY_S - (_time.monotonic() - _last_light_at.get(stack_id, 0.0))
        if left <= 0 or _refine_kick.is_set():
            if not _light_pending(stack_id):
                return
            continue
        _refine_kick.wait(min(left, 1.0))


def _merge_integration_jobs(pending: str | None, sid: str) -> str:
    if party_accumulator_enabled() and pending and pending != sid:
        return "*"  # the lights may belong to different filters
    return pending or sid


def _integrate_worker(stack_id: str) -> None:
    while True:
        with _integrate_state_lock:
            st = _integrate_state[stack_id]
            if not st["pending"]:
                st["running"] = False
                return
            sid = st["pending"]
            if stopping(stack_id):
                st["pending"], st["running"] = None, False
                return
        _wait_quiet(stack_id)
        with _integrate_state_lock:
            sid, st["pending"] = st["pending"] or sid, None
        try:
            with _host_stack_slot(), _background(stack_id):
                with heavy.slot(f"integrate {stack_id}", key=("integrate", stack_id)), _lock(stack_id):
                    preempt.check()
                    s = _open(stack_id)
                    if s._defer_full_products():
                        # Preview and the running accumulator already landed with the sub.
                        # master.fits, the 16-bit PNG and the TIFF wait for the end of the
                        # night or POST /integrate.
                        s = None
                    elif sid == "*":  # every channel (group exclude / include)
                        if s.accepted_ids() or party_accumulator_enabled():
                            s.integrate()
                    else:
                        sub = s.m["subs"].get(sid)
                        if sub and sub["status"] == "accepted":
                            # Ordinary lights fold into the running accumulator. A full
                            # restack is reserved for calibration rebuilds, rebases,
                            # membership changes, and an explicit POST /integrate.
                            if party_accumulator_enabled():
                                s.integrate(channel=s._channel(sub))
                            else:
                                s.live_update(sid)
            if s is not None:
                _notify_party(stack_id, "stack")
            with _integrate_state_lock:
                st["fails"] = 0
        except preempt.Preempted:
            with _integrate_state_lock:  # a light came in: this pass is not finished, so run it again
                if stopping(stack_id):
                    st["pending"], st["running"] = None, False
                    return
                st["pending"] = _merge_integration_jobs(st["pending"], sid or "*")
        except Exception as exc:  # keep the worker alive and run the restack again
            log.warning("background integrate failed for %s: %s", stack_id, exc)
            with _integrate_state_lock:
                fails = int(st.get("fails") or 0) + 1
                st["fails"] = fails
                if stopping(stack_id) or fails >= 3:
                    st["pending"] = None
                else:
                    st["pending"] = _merge_integration_jobs(st["pending"], sid or "*")


def _schedule_integrate(stack_id: str, sid: str) -> None:
    """Coalescing background stacker: one thread per stack; subs that arrive mid-run fold into the next pass
    (every pass restacks or rebuilds the running mean from all accepted subs)."""
    with _integrate_state_lock:
        st = _integrate_state.setdefault(stack_id, {"pending": None, "running": False})
        if stopping(stack_id):
            return
        st["fails"] = 0  # a newly accepted light gets a fresh retry budget
        if party_accumulator_enabled():
            st["pending"] = _merge_integration_jobs(st["pending"], sid)
        else:
            st["pending"] = "*" if st["pending"] == "*" else sid
        if st["running"]:
            return
        st["running"] = True
    threading.Thread(target=_integrate_worker, args=(stack_id,), daemon=True, name=f"integrate-{stack_id}").start()


def wait_integrations(timeout: float = 60.0) -> None:
    """Tests: block until background stacking is idle."""
    import time as _t
    end = _t.time() + timeout
    _refine_kick.set()
    try:
        while _t.time() < end:
            with _integrate_state_lock:
                if not any(st["running"] or st["pending"] for st in _integrate_state.values()):
                    return
            _t.sleep(0.05)
    finally:
        _refine_kick.clear()
# The phone sends calibration one frame at a time (~7-26 s apart at 5-2 MB/s). Rebuild the masters once the frames
# stop coming, not after every frame (each rebuild re-reads every frame and then recalibrates the early lights).
# A light that arrives meanwhile flushes the pending rebuild first, so it is still calibrated on arrival.
CAL_DEBOUNCE_S = float(os.environ.get("CAL_DEBOUNCE_S", "45"))
_cal_pending: dict[tuple, threading.Timer] = {}
_cal_pending_lock = threading.Lock()


def _fits_dims(data: bytes) -> tuple[int, int] | None:
    """(NAXIS1, NAXIS2) from a FITS primary header, or None when it cannot be read."""
    if not data.startswith(b"SIMPLE"):
        return None
    dims = {}
    for i in range(0, min(len(data), 2880 * 36), 80):
        card = data[i:i + 80]
        key = card[:8].strip()
        if key == b"END":
            break
        if key in (b"NAXIS1", b"NAXIS2"):
            try:
                dims[key] = int(card[10:30].split(b"/")[0].strip())
            except ValueError:
                return None
    if b"NAXIS1" in dims and b"NAXIS2" in dims:
        return dims[b"NAXIS1"], dims[b"NAXIS2"]
    return None


def _fits_file_dims(path: Path) -> tuple[int, int] | None:
    try:
        with open(path, "rb") as fh:
            return _fits_dims(fh.read(2880 * 4))
    except OSError:
        return None


def _light_dims(s, member_id: str, rig: str) -> tuple[int, int] | None:
    """Majority FITS size of this member/rig's accepted lights, if any."""
    from collections import Counter
    counts: Counter = Counter()
    try:
        subs = list((s.m.get("subs") or {}).values())
    except Exception:
        return None
    for rec in subs:
        if str(rec.get("member")) != str(member_id) or rec.get("status") != "accepted":
            continue
        if str(rec.get("rig") or "default") != str(rig):
            continue
        dims = _fits_file_dims(s._raw_path(rec["id"]))
        if dims:
            counts[dims] += 1
    return counts.most_common(1)[0][0] if counts else None


def _expected_calibration_dims(raw: Path, kind: str, lights: tuple[int, int] | None = None) -> tuple[int, int] | None:
    """Size this rig's calibration frames should have: its lights' size, else a clear majority of stored frames."""
    from collections import Counter
    if lights:
        return lights
    for kinds in ([kind], ["bias", "dark", "flat", "darkflat"]):
        counts: Counter = Counter()
        for k in kinds:
            d = raw / k
            if d.is_dir():
                for f in d.glob("*.fits"):
                    dims = _fits_file_dims(f)
                    if dims:
                        counts[dims] += 1
        if counts:
            ranked = counts.most_common()
            if ranked[0][1] >= 2 and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]):
                return ranked[0][0]
            return None  # too few / tied: accept, the rebuild quarantines a minority frame
    return None


def _quarantine_odd_calibration_frames(raw: Path, lights: tuple[int, int] | None = None) -> list[str]:
    """Move minority-size frames of each kind aside so one bad frame cannot wedge every later rebuild."""
    from collections import Counter
    moved = []
    for k in ("bias", "dark", "flat", "darkflat"):
        d = raw / k
        if not d.is_dir():
            continue
        files = sorted(d.glob("*.fits"))
        sizes = {f: _fits_file_dims(f) for f in files}
        counts = Counter(v for v in sizes.values() if v)
        if len(counts) < 2:
            continue
        ranked = counts.most_common()
        if lights and lights in counts:
            majority = lights
        elif len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
            continue  # tie: leave it to the normal error path
        else:
            majority = ranked[0][0]
        bad_dir = raw / "quarantine" / k
        for f, v in sizes.items():
            if v and v != majority:
                bad_dir.mkdir(parents=True, exist_ok=True)
                atomic_replace(f, bad_dir / f.name)
                moved.append(f"{k}/{f.name}")
    if moved:
        log.warning("quarantined mismatched calibration frames in %s: %s", raw.parent.name, moved)
        _drop_index_entries(raw, set(moved))
    return moved


def _drop_index_entries(raw: Path, files: set[str]) -> None:
    """Remove quarantined frames from raw/frames.json so they never show up as a phantom camera."""
    index_path = raw / "frames.json"
    try:
        entries = json.loads(index_path.read_text()) if index_path.exists() else []
    except (OSError, ValueError):
        return
    if not isinstance(entries, list):
        return
    kept = [e for e in entries if not (isinstance(e, dict) and str(e.get("file") or "") in files)]
    if len(kept) != len(entries):
        tmp = raw / ".frames.json.part"
        tmp.write_text(json.dumps(kept))
        atomic_replace(tmp, index_path)


def _rebuild_calibration(stack_id: str, member_id: str, rig: str) -> dict:
    s = _open(stack_id)
    raw = s._calib_dir(str(member_id), rig) / "raw"

    def listing(k):
        d = raw / k
        found = sorted(d.glob("*.fits")) if d.exists() else []
        return found or None
    parts = raw.parts
    _quarantine_odd_calibration_frames(raw, _light_dims(s, parts[-3], parts[-2]))
    info = s.set_calibration(member_id, rig, bias=listing("bias"), darks=listing("dark"),
                             flats=listing("flat"), dark_flats=listing("darkflat"))
    try:
        s.clear_calibration_error(str(member_id), rig)
    except Exception:  # clearing a stale failure note must not fail a good rebuild
        log.exception("could not clear calibration error for %s/%s", stack_id, rig)
    return info


def _size_text_wh(text: str) -> str:
    """numpy shapes print (height, width); show them as WxH like the upload 422 does."""
    return re.sub(r"\((\d+),\s*(\d+)(?:,\s*\d+)?\)", lambda m: f"{m.group(2)}×{m.group(1)}", text)


def _calibration_failure_text(stack_id: str, member_id: str, rig: str, exc: BaseException) -> str:
    """Human banner text: no repeated 'failed', no exception class, sizes as W×H, with member/camera when known."""
    detail = str(exc).strip() or type(exc).__name__
    detail = re.sub(r"^(?:\w+Error:\s*)+", "", detail)

    def swap(m):
        return f"{m.group(2)}×{m.group(1)}"
    # numpy shapes print as (height, width)
    detail = re.sub(r"\((\d+),\s*(\d+)(?:,\s*\d+)?\)", swap, detail)
    detail = detail[:1].upper() + detail[1:]
    who = ""
    try:
        s = _open(stack_id)
        mem = (s.m.get("members") or {}).get(str(member_id)) or {}
        name = mem.get("display_name") or mem.get("name")
        camera = ((mem.get("rig") or {}).get("camera") or {})
        camera = camera.get("model") if isinstance(camera, dict) else camera
        if not camera:
            for sub in (s.m.get("subs") or {}).values():
                if str(sub.get("member")) == str(member_id):
                    camera = (sub.get("header") or {}).get("instrument") or camera
        who = " · ".join(str(x) for x in (name, camera) if x)
    except Exception:
        who = ""
    prefix = f"Calibration problem ({who})" if who else "Calibration problem"
    return f"{prefix}: {detail}"


def _note_calibration_failure(stack_id: str, member_id: str, rig: str, exc: BaseException) -> str:
    """Log the full traceback (lands in host.log) and record the failure on the stack."""
    log.exception("calibration master build failed for %s/%s/%s: %s", stack_id, member_id, rig, exc)
    message = _calibration_failure_text(stack_id, str(member_id), rig, exc)
    try:
        _open(stack_id).record_calibration_error(str(member_id), rig, message)
    except Exception:
        log.exception("could not record calibration failure for %s/%s", stack_id, rig)
    return message


def _notify_party(stack_id: str, kind: str = "stack", **extra) -> None:
    """Live progress push: tell the party room's websockets the stack changed (the app reloads on any message)."""
    try:
        from .party_hub import hub
        s = _open(stack_id)
        pid = s.m.get("party_id")
        if pid is None:
            return
        extra = dict(extra)
        extra.setdefault("stack_weights", s.stack_weight_rows())
        extra.setdefault("contributions", [
            {k: c.get(k) for k in ("member", "name", "stack_weight", "stack_weight_pct", "weight_pct", "weight_breakdown")}
            for c in s.contributions()
        ])
        hub.publish(int(pid), {"type": kind, "party_id": int(pid), "stack_id": stack_id,
                               "version": s.m.get("version"), **extra, "seq": s.next_event_seq()})
    except Exception:
        pass


_recal_state: dict[tuple, dict] = {}
_recal_lock = threading.Lock()


def _recalibrate_worker(key: tuple) -> None:
    import time as _time
    stack_id, member_id, rig = key
    while True:
        with _recal_lock:
            st = _recal_state[key]
            if not st["pending"] or stopping(stack_id):
                st["pending"] = st["running"] = False
                return
            st["pending"] = False
        try:
            if not RECALIBRATE_SYNC:
                wait_ingest_stack(stack_id)
                # more frames still coming (a rebuild is pending): wait and recalibrate once, on the final masters
                while not stopping(stack_id):
                    with _cal_pending_lock:
                        if key not in _cal_pending:
                            break
                    _time.sleep(1.0)
            try:
                with _background(stack_id):
                    _wait_no_lights(stack_id)
                    with heavy.slot(f"recalibrate {stack_id}", key=("recalibrate",) + tuple(key)), _lock(stack_id):
                        preempt.check()
                        res = _open(stack_id).recalibrate(member_id, rig)
            except preempt.Preempted:
                with _recal_lock:  # a light came in: finish recalibrating after it (not if the stack is stopping)
                    _recal_state[key]["pending"] = not stopping(stack_id)
                continue
            if res.get("recalibrated"):
                log.info("recalibrated %d light(s) in %s with %s", len(res["recalibrated"]), stack_id, res["calibrated_with"])
                _notify_party(stack_id, "stack", recalibrated=len(res["recalibrated"]))
        except Exception as exc:
            _note_calibration_failure(stack_id, str(member_id), rig, exc)


def _schedule_recalibrate(stack_id: str, member_id: str, rig: str) -> None:
    """After a master rebuild: re-apply calibration to lights that were stacked before the masters existed."""
    if not RECALIBRATE or stopping(stack_id):
        return
    try:  # "From now on" (apply_to=future): the new masters calibrate new lights only
        if ((_open(stack_id).m.get("calibration_apply") or {}).get(str(member_id)) or {}).get(rig) == "future":
            return
    except HTTPException:
        return
    key = (stack_id, str(member_id), rig)
    with _recal_lock:
        st = _recal_state.setdefault(key, {"pending": False, "running": False})
        st["pending"] = True
        if st["running"]:
            return
        st["running"] = True
    if RECALIBRATE_SYNC:
        _recalibrate_worker(key)
    else:
        threading.Thread(target=_recalibrate_worker, args=(key,), daemon=True, name=f"recal-{stack_id}").start()


def wait_ingest_stack(stack_id: str, timeout: float = 600.0) -> None:
    """Let lights already stored for this stack be processed first (they are recalibrated in the same pass)."""
    import time as _t
    end = _t.time() + timeout
    while _t.time() < end and not stopping(stack_id):
        with _ingest_lock:
            if stack_id not in _ingest_running and not _inflight.get(stack_id) and stack_id not in _live_running:
                return
        _t.sleep(0.2)


def wait_recalibrations(timeout: float = 120.0) -> None:
    """Tests: block until late recalibration is idle."""
    import time as _t
    end = _t.time() + timeout
    while _t.time() < end:
        with _recal_lock:
            if not any(st["running"] or st["pending"] for st in _recal_state.values()):
                return
        _t.sleep(0.05)


RECALIBRATE = os.environ.get("RECALIBRATE", "1") == "1"
RECALIBRATE_SYNC = os.environ.get("RECALIBRATE_SYNC", "0") == "1"


def _fire_calibration(key: tuple) -> None:
    with _cal_pending_lock:
        if _cal_pending.pop(key, None) is None:
            return  # already flushed by a light
    stack_id, member_id, rig = key
    while True:
        if stopping(stack_id):
            return
        try:
            with _background(stack_id):  # lights first: wait for them, and stop between strips if one arrives
                _wait_no_lights(stack_id)
                with heavy.slot(f"master rebuild {stack_id}", key=("rebuild",) + tuple(key)), _lock(stack_id):
                    preempt.check()
                    _rebuild_calibration(stack_id, member_id, rig)
            break
        except preempt.Preempted:
            continue
        except Exception as exc:  # a bad frame must not kill the timer thread; the next frame or light retries
            _note_calibration_failure(stack_id, member_id, rig, exc)
            return
    _schedule_recalibrate(stack_id, member_id, rig)


def _schedule_calibration(stack_id: str, member_id: str, rig: str) -> None:
    key = (stack_id, str(member_id), rig)
    if stopping(stack_id):
        return
    with _cal_pending_lock:
        old = _cal_pending.pop(key, None)
        if old:
            old.cancel()
        t = threading.Timer(CAL_DEBOUNCE_S, _fire_calibration, args=(key,))
        t.daemon = True
        _cal_pending[key] = t
        t.start()


def flush_calibration(stack_id: str, member_id: str, rig: str) -> bool:
    """Run a pending (debounced) master rebuild now, so the light about to be added is calibrated."""
    key = (stack_id, str(member_id), rig)
    with _cal_pending_lock:
        t = _cal_pending.pop(key, None)
    if t is None:
        return False
    t.cancel()
    try:
        with _lock(stack_id):
            _rebuild_calibration(stack_id, str(member_id), rig)
    except Exception as exc:  # includes unexpected errors (e.g. a platform bug): log and surface, never silent
        _note_calibration_failure(stack_id, str(member_id), rig, exc)
        return True
    _schedule_recalibrate(stack_id, str(member_id), rig)
    return True


_cal_index_locks: dict[tuple, threading.Lock] = {}
_cal_index_guard = threading.Lock()


def _cal_index_lock(stack_id: str, member_id: str, rig: str) -> threading.Lock:
    with _cal_index_guard:
        return _cal_index_locks.setdefault((stack_id, str(member_id), rig), threading.Lock())


# ``.`` and ``..`` match the character class and collapse to a parent directory. They are not rig names.
_RIG_RE = re.compile(r"^(?!\.{1,2}$)[A-Za-z0-9_.-]{1,40}$")


def _require_rig(rig: str | None) -> str:
    """A rig name safe as one path segment. A blank name is the default rig, on every route."""
    text = (rig or "").strip() or "default"
    if not _RIG_RE.fullmatch(text):
        raise HTTPException(422, "rig must be letters, digits, dot, dash or underscore")
    return text


@router.post("/{stack_id}/calibration")
def upload_calibration(stack_id: str, kind: str = Form(...), files: list[UploadFile] = File(...),
                       rig: str = Form("default"), who: dict = Depends(current_member), defer: bool = False,
                       rig_id: int | None = Form(None), apply_to: str | None = Form(None)):
    """Add calibration frames of one type (bias/dark/flat/darkflat) and rebuild that rig's masters.

    Frames accumulate across requests (the phone sends one file per request), each stored with its
    frame type and original filename in calib/<member>/<rig>/raw/frames.json.
    """
    kind = (kind or "").strip().lower()
    if kind not in CAL_KINDS:
        raise HTTPException(422, f"kind must be one of {sorted(CAL_KINDS)}")
    rig = _require_rig(rig)
    s = _open(stack_id)
    _member_of(s, who)
    _enforce_party_right(s.m.get("party_id"), who.get("id"), "upload")
    if rig_id:  # the member's database rig (404 if it isn't theirs): the same key its lights get (plan F2)
        rig = s.rig_key(who["id"], rig, (rig_snapshot_for(who, rig_id) or {}).get("rig_id"))
    if s.frames_cleared():  # raw retention: the old frames are gone, a rebuild would drop them from the master
        raise HTTPException(409, s.FRAMES_CLEARED_MESSAGE)
    if not isinstance(apply_to, str):  # called in-process from the /subs route (no form field)
        apply_to = None
    if apply_to is not None:  # SPEC 2.1: "existing" re-calibrates my subs here, "future" only applies from now on
        if apply_to not in ("existing", "future"):
            raise HTTPException(422, "apply_to must be existing or future")
        with s._locked():
            s.m.setdefault("calibration_apply", {}).setdefault(who["id"], {})[rig] = apply_to
    try:
        raw = s._calib_dir(str(who["id"]), rig) / "raw"
    except SessionError as exc:
        raise HTTPException(exc.code, str(exc))
    folder = raw / kind
    # Only this member/rig's calibration index is touched here, so do not wait for the stack lock (held for tens of
    # seconds while masters are rebuilt, lights are recalibrated or the stack integrates): frames are written
    # atomically (a master rebuild never reads a half-written file) under a small per-member index lock.
    with _cal_index_lock(stack_id, who["id"], rig):
        folder.mkdir(parents=True, exist_ok=True)
        index_path = raw / "frames.json"
        try:
            index = json.loads(index_path.read_text()) if index_path.exists() else []
        except ValueError:
            index = []
        known = {(e["kind"], e.get("sha256")) for e in index}
        added = 0
        for f in files:
            data = f.file.read()
            _reject_not_fits(data[:2880], f.filename)
            why = truncation_problem(data[:2880 * 36], len(data), f.filename or "calibration frame")
            if why:
                raise HTTPException(422, why)
            dims = _fits_dims(data[:2880 * 4])
            expected = _expected_calibration_dims(raw, kind, _light_dims(s, str(who["id"]), rig))
            if dims and expected and dims != expected:
                raise HTTPException(422, f"{f.filename or 'calibration frame'} is {dims[0]}x{dims[1]}, but this rig's "
                                         f"calibration frames are {expected[0]}x{expected[1]}. It was not saved.")
            digest = hashlib.sha256(data).hexdigest()
            if (kind, digest) in known:
                continue  # same frame sent twice (retry): keep one copy
            n = len(list(folder.glob("*.fits")))
            stored = folder / f"{n:04d}.fits"
            part = folder / f".{n:04d}.part"
            part.write_bytes(data)
            atomic_replace(part, stored)
            index.append({"kind": kind, "file": f"{kind}/{stored.name}", "filename": f.filename or stored.name,
                          "sha256": digest, "size": len(data), "received_at": datetime.now(timezone.utc).isoformat()})
            known.add((kind, digest))
            added += 1
        tmp_index = raw / ".frames.json.part"
        tmp_index.write_text(json.dumps(index))
        atomic_replace(tmp_index, index_path)
    if not defer:
        with _lock(stack_id):
            try:
                info = _rebuild_calibration(stack_id, who["id"], rig)
            except (SessionError, ValueError) as exc:
                _note_calibration_failure(stack_id, str(who["id"]), rig, exc)
                raise HTTPException(422, _size_text_wh(str(exc)))
            except Exception as exc:
                message = _note_calibration_failure(stack_id, str(who["id"]), rig, exc)
                raise HTTPException(500, message)
    if not defer:
        _schedule_recalibrate(stack_id, who["id"], rig)
    if defer:
        _schedule_calibration(stack_id, who["id"], rig)
        info = {"pending": True}
    counts = {k: sum(1 for e in index if e["kind"] == k) for k in sorted(CAL_KINDS)}
    return {**info, "kind": kind, "rig": rig, "added": added, "frames": counts}


class AutocalBody(BaseModel):
    rig: str = "default"
    rig_id: int | None = None
    enabled: bool | None = None  # null = auto (on when this rig has no real calibration)


@router.post("/{stack_id}/calibration/autocal")
def set_autocal(stack_id: str, body: AutocalBody, who: dict = Depends(current_member)):
    """Turn synthetic calibration on, off, or back to auto for the caller's own rig.

    Auto (enabled null) is on when this member/rig has no real bias, dark, flat, or flat dark.
    Real masters and library reuse still win when the toggle is forced on. The choice is stored
    on the stack manifest and reported in calibration_state.autocal and the party payload."""
    body.rig = _require_rig(body.rig)
    s = _open(stack_id)
    _member_of(s, who)
    if body.rig_id:
        body.rig = s.rig_key(who["id"], body.rig, (rig_snapshot_for(who, body.rig_id) or {}).get("rig_id"))
    try:
        return s.set_autocal(who["id"], body.rig, body.enabled)
    except SessionError as exc:
        raise HTTPException(exc.code, str(exc))


class ReuseBody(BaseModel):
    rig: str = "default"
    rig_id: int | None = None
    header: str
    kinds: list[str] = ["bias", "dark", "flat"]


@router.post("/{stack_id}/calibration/reuse")
def reuse_calibration(stack_id: str, body: ReuseBody, who: dict = Depends(current_member)):
    """QA 263bb4b P2-2a: calibrate this stack from the first light with masters this member built for an earlier
    stack, when they match the light (camera, gain, binning, dark exposure, temperature within 2 C; flats from the
    same night and filter). ``header`` is the FITS header of the first light. Returns the kinds taken, so the phone
    does not copy those frames off the ASIAIR again."""
    from .engine.master_library import KINDS, find_masters, frame_meta, header_from_text
    body.rig = _require_rig(body.rig)
    if len(body.header) > 2880 * 36:
        raise HTTPException(413, "header too long")
    kinds = [k for k in body.kinds if k in KINDS and k != "darkflat"]  # flat darks match flats, not lights: set_calibration
    s = _open(stack_id)
    _member_of(s, who)
    if body.rig_id:
        body.rig = s.rig_key(who["id"], body.rig, (rig_snapshot_for(who, body.rig_id) or {}).get("rig_id"))
    try:
        light = frame_meta(header_from_text(body.header))
    except Exception:
        raise HTTPException(422, "not a FITS header")
    found, why = find_masters(stacks_root(), who["id"], light, kinds, exclude_stack=stack_id)
    taken = {}
    if found:
        with _cal_index_lock(stack_id, who["id"], body.rig), _lock(stack_id):
            try:
                taken = _open(stack_id).adopt_masters(who["id"], body.rig, found)
            except SessionError as exc:
                raise HTTPException(exc.code, str(exc))
        if taken and _open(stack_id).accepted_ids():
            _schedule_recalibrate(stack_id, who["id"], body.rig)
    log.info("calibration reuse %s: took %s (no match: %s)", stack_id, sorted(taken), why)
    return {"reused": sorted(taken), "from": {k: {kk: v for kk, v in t.items() if kk != "note"} for k, t in taken.items()},
            "no_match": why}


def stack_jobs(stack_id: str) -> dict:
    """What background work this stack has right now (plan F6), from the workers' own state: a client that missed a
    WebSocket frame (or reconnects) re-reads this instead of waiting on a progress bar that will never move.
    ``seq`` is the stack's last event number: frames with a lower seq are stale."""
    s = _open(stack_id)
    jobs = []
    with _ingest_lock:
        lights = len(_inflight.get(stack_id, {}))
    if lights:
        jobs.append({"kind": "ingest", "phase": "upload", "pending": processing_count(stack_id), "in_flight": lights})
    with _cal_pending_lock:
        for (sid_, member, rig) in list(_cal_pending):
            if sid_ == stack_id:
                jobs.append({"kind": "calibration", "phase": "master", "state": "debounced", "member": member, "rig": rig})
    with _recal_lock:
        for (sid_, member, rig), st in _recal_state.items():
            if sid_ == stack_id and (st.get("running") or st.get("pending")):
                jobs.append({"kind": "calibration", "phase": "recalibrate", "member": member, "rig": rig,
                             "state": "running" if st.get("running") else "queued"})
    with _integrate_state_lock:
        st = _integrate_state.get(stack_id)
        if st and (st.get("running") or st.get("pending")):
            jobs.append({"kind": "restack", "phase": "restack", "state": "running" if st.get("running") else "queued"})
    return {"stack_id": stack_id, "version": s.m.get("version"), "seq": s.event_seq(), "stopping": stopping(stack_id),
            "jobs": jobs}


@router.get("/{stack_id}/jobs")
def get_jobs(stack_id: str, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _member_of(s, who)
    return stack_jobs(stack_id)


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
    s = _open(stack_id)
    _require_stack_read(s, who)
    return s.contributions()


@router.get("/{stack_id}/stretch")
def get_stretch(stack_id: str, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _require_stack_read(s, who)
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


@router.get("/{stack_id}/quality-gate")
def get_quality_gate(stack_id: str, who: dict = Depends(current_member)):
    from .engine.frame_gate import GateConfig
    from .engine.session import LiveParams

    s = _open(stack_id)
    _member_of(s, who)
    live = LiveParams.from_dict(s.m.get("live"))
    counts = {"accepted": 0, "rejected": 0, "by_code": {}}
    for sub in s.m["subs"].values():
        if sub.get("status") == "accepted":
            counts["accepted"] += 1
        elif sub.get("status") == "rejected":
            counts["rejected"] += 1
            code = sub.get("reject_code") or "other"
            counts["by_code"][code] = counts["by_code"].get(code, 0) + 1
    return {"quality_gate": GateConfig.from_live(live).__dict__, "live": {
        k: getattr(live, k) for k in (
            "quality_gate", "quality_gate_hfr", "quality_gate_stars", "quality_gate_satellite",
            "quality_gate_hfr_rel", "quality_gate_hfr_cap_px", "quality_gate_star_rel",
            "quality_gate_min_baseline",
        )
    }, "counts": counts}


@router.put("/{stack_id}/quality-gate")
def put_quality_gate(stack_id: str, body: dict, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _host(s, who)
    with _lock(stack_id):
        try:
            return s.set_quality_gate(**(body or {}))
        except SessionError as exc:
            raise HTTPException(exc.code, str(exc))
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc))


@router.post("/{stack_id}/subs/{sid}/quality-override")
def override_quality_reject(stack_id: str, sid: str, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _host(s, who)
    with _lock(stack_id):
        try:
            rec = s.override_quality_reject(sid)
        except SessionError as exc:
            raise HTTPException(exc.code, str(exc))
    return {"sub": rec}


def _display_payload(s: StackSession, who: dict) -> dict:
    from .engine.display_look import chip_text, read_look, viewer_can_edit

    look = read_look(s.root)
    version = int(look.get("applied_version") or 0)
    preview = None
    jpg = s.root / "outputs" / "display_preview.jpg"
    png = s.root / "outputs" / "display_preview.png"
    if version > 0 and (jpg.is_file() or png.is_file()):
        preview = f"/api/stacks/{s.root.name}/live/display.jpg?v={version}&t={live_preview_token(s.root.name)}"
    return {
        "display_look": look,
        "can_edit": viewer_can_edit(s.m, who["id"]),
        "chip": chip_text(look),
        "preview_url": preview,
    }


@router.get("/{stack_id}/display-look")
def get_display_look(stack_id: str, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _member_of(s, who)
    return _display_payload(s, who)


@router.put("/{stack_id}/display-look")
def put_display_look(stack_id: str, body: dict, who: dict = Depends(current_member)):
    """Store the host's display sliders and debounce a preview re-render.

    The linear master, stretched masters and render_final outputs are not written.
    """
    from .engine.display_look import apply_patch, read_look, require_party_host, schedule_publish, write_look

    s = _open(stack_id)
    require_party_host(s.m, who["id"])
    try:
        current = read_look(s.root)
        look = apply_patch(current, body)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc))
    look["applied_version"] = int(current.get("applied_version") or 0) + 1
    look["set_by"] = str(who["id"])
    with _lock(stack_id):
        write_look(s.root, look)
        schedule_publish(s.root)
    s = _open(stack_id)
    return _display_payload(s, who)


@router.post("/{stack_id}/display-look/reset")
def reset_display_look(stack_id: str, who: dict = Depends(current_member)):
    """Put the live preview sliders back on the Dec 6 acceptance defaults."""
    from .engine.display_look import defaults, read_look, require_party_host, schedule_publish, write_look

    s = _open(stack_id)
    require_party_host(s.m, who["id"])
    look = defaults()
    look["applied_version"] = int(read_look(s.root).get("applied_version") or 0) + 1
    look["set_by"] = str(who["id"])
    look["preset"] = "auto"
    with _lock(stack_id):
        write_look(s.root, look)
        schedule_publish(s.root)
    s = _open(stack_id)
    return _display_payload(s, who)


@router.post("/{stack_id}/display-look/preview")
def preview_display_look(stack_id: str, body: dict, who: dict = Depends(current_member)):
    """A JPEG of the slider look. Nothing is stored and no master file is written."""
    from .engine.display_look import _preview_copy, apply_patch, read_look, render_copy, require_party_host

    s = _open(stack_id)
    require_party_host(s.m, who["id"])
    try:
        look = apply_patch(read_look(s.root), body)
        image = _preview_copy(s.root)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc))
    if image is None:
        raise HTTPException(404, "no linear stack yet")
    display, _report = render_copy(image, look)
    from PIL import Image

    from .engine.outputs import to_uint8

    buf = io.BytesIO()
    Image.fromarray(to_uint8(display)).save(buf, "JPEG", quality=80)
    return Response(buf.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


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


_PREVIEW_KEY: bytes | None = None


def _preview_key() -> bytes:
    """Random per-server key (kept in the data volume), independent of the login signing secret."""
    global _PREVIEW_KEY
    if _PREVIEW_KEY is None:
        path = stacks_root() / ".live_preview_key"
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(os.urandom(32))
            atomic_replace(tmp, path)
            os.chmod(path, 0o600)
        _PREVIEW_KEY = path.read_bytes()
    return _PREVIEW_KEY


def live_preview_token(stack_id: str) -> str:
    """Capability token for a stack's live preview image. It rides in the URL because the app's <Image>
    cannot send an Authorization header; only stack/party payloads for members carry it."""
    import hmac
    return hmac.new(_preview_key(), f"live-preview:{stack_id}".encode(), hashlib.sha256).hexdigest()[:32]


def live_preview_url(stack_id: str, version: int) -> str:
    return f"/api/stacks/{stack_id}/live/preview.jpg?v={int(version)}&t={live_preview_token(stack_id)}"


def live_fast_preview_url(stack_id: str, version: int) -> str:
    return f"/api/stacks/{stack_id}/live/preview-fast.webp?v={int(version)}&t={live_preview_token(stack_id)}"


def dark_sky_live_url(stack_id: str, version: int) -> str:
    return f"/api/stacks/{stack_id}/live/dark-sky.png?v={int(version)}&t={live_preview_token(stack_id)}"


_FULL_LOCK = threading.Lock()


def live_full_url(stack_id: str) -> str:
    return f"/api/stacks/{stack_id}/live/full.jpg?t={live_preview_token(stack_id)}"


@router.get("/{stack_id}/live/full.jpg")
def live_full(stack_id: str, t: str = "", v: int = 0):
    """Fullscreen Live zoom: the latest full-resolution master (1:1 sensor pixels), with the same Live-view
    auto-stretch as preview.jpg. Rendered once per master (cached by the master's mtime); 404 until the
    engine has integrated a full-resolution master (the app then keeps zooming the preview)."""
    import hmac
    if not _ID.match(stack_id) or not hmac.compare_digest(t, live_preview_token(stack_id)):
        raise HTTPException(404, "not found")
    root = stacks_root() / stack_id
    src = root / "outputs" / "master_linear.npy"
    if not src.exists():
        raise HTTPException(404, "no full-resolution master yet")
    out = root / "outputs" / "live_full.jpg"
    stamp_file = root / "outputs" / "live_full.src"
    stf_path = root / "outputs" / "live_stf.npz"
    stamp = str(src.stat().st_mtime_ns) + (f":{stf_path.stat().st_mtime_ns}" if stf_path.exists() else "")
    with _FULL_LOCK:  # one 26 MP render at a time (memory)
        if not out.exists() or not stamp_file.exists() or stamp_file.read_text() != stamp:
            import numpy as np
            from PIL import Image
            from .engine.session import LIVE_PREVIEW_EDGE
            from .engine.stretch import live_autostretch_full
            from .engine.outputs import load_master_npy
            image = load_master_npy(src)
            if image is None:
                raise HTTPException(404, "no full-resolution master yet")
            display = None
            if stf_path.exists():  # QA e8cd59c P2-E: the preview's exact stretch, so zoom never changes the look
                from .engine.stretch import apply_live_stf_full
                try:
                    with np.load(stf_path) as z:
                        stf = json.loads(bytes(z["stf"]).decode())
                        models = z["models"] if z["models"].ndim == 3 else None
                    if len(stf.get("lo") or []) == 3:
                        display, _ = apply_live_stf_full(image, stf, models)
                except (OSError, ValueError, KeyError):
                    display = None
            if display is None:
                factor = max(1, max(image.shape[0], image.shape[1]) // LIVE_PREVIEW_EDGE)
                display, _ = live_autostretch_full(image, factor)
            from .engine.stretch import black_floor
            black_floor(display)
            rgb8 = (display * 255.0 + 0.5).astype("uint8")
            del display
            tmp = out.with_name(f".{out.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp.jpg")
            try:
                Image.fromarray(rgb8, "RGB").save(tmp, "JPEG", quality=90)
                atomic_replace(tmp, out)
            except Exception:
                tmp.unlink(missing_ok=True)
                raise
            _atomic_write_text(stamp_file, stamp)
    return _snapshot_file_response(out, "image/jpeg", {"Cache-Control": "no-cache", "X-Master-Stamp": stamp})


def _atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(text)
        atomic_replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _snapshot_file_response(path: Path, media_type: str, headers: dict[str, str]) -> StreamingResponse:
    """Open the file first and pin Content-Length to fstat() on the open fd.
    Unlike Starlette's FileResponse (which stats before opening), an atomic atomic_replace() of path
    by a concurrent writer can never cause a Content-Length mismatch / h11 LocalProtocolError."""
    f = open(path, "rb")
    try:
        size = os.fstat(f.fileno()).st_size
    except Exception:
        f.close()
        raise

    def _stream():
        try:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            f.close()

    resp_headers = dict(headers)
    resp_headers["Content-Length"] = str(size)
    return StreamingResponse(_stream(), media_type=media_type, headers=resp_headers)


@router.get("/{stack_id}/live/dark-sky.png")
def live_dark_sky(stack_id: str, t: str = "", v: int = 0):
    """Live preview of the optional dark-sky-weighted master. Same capability token as preview.jpg."""
    import hmac
    if not _ID.match(stack_id) or not hmac.compare_digest(t, live_preview_token(stack_id)):
        raise HTTPException(404, "not found")
    s = _open(stack_id)
    path = s.root / "outputs" / "dark_sky" / "preview.png"
    if not path.exists():
        try:
            s._write_dark_sky_live_preview(s.accepted_ids(s.primary_channel()))
        except Exception:
            raise HTTPException(404, "no dark-sky preview yet")
    if not path.exists():
        raise HTTPException(404, "no dark-sky preview yet")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-cache"})


@router.get("/{stack_id}/first-sub-preview")
def first_sub_preview(stack_id: str, t: str = ""):
    """Stretched preview of the first accepted light. Same capability token as live preview.jpg."""
    import hmac
    if not _ID.match(stack_id) or not hmac.compare_digest(t, live_preview_token(stack_id)):
        raise HTTPException(404, "not found")
    from .engine.first_sub_preview import first_sub_preview_path, persist_first_sub_preview

    root = stacks_root() / stack_id
    if not root.is_dir():
        raise HTTPException(404, "not found")
    path = first_sub_preview_path(root)
    if not path.is_file():
        try:
            persist_first_sub_preview(_open(stack_id))
        except HTTPException:
            raise
        except Exception:
            pass
        path = first_sub_preview_path(root)
    if not path.is_file():
        raise HTTPException(404, "no first-sub preview yet")
    return Response(content=path.read_bytes(), media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


@router.get("/{stack_id}/live/preview.jpg")
def live_preview(stack_id: str, t: str = "", v: int = 0):
    """The running stack, stretched, as a JPEG (re-rendered by the engine after every accepted sub).
    The version in the URL changes with every sub, so clients never see a stale cached image."""
    import hmac
    if not _ID.match(stack_id) or not hmac.compare_digest(t, live_preview_token(stack_id)):
        raise HTTPException(404, "not found")
    root = stacks_root() / stack_id
    src = root / "outputs" / "preview.png"
    if not src.exists():
        raise HTTPException(404, "no preview yet")
    out = root / "outputs" / "live_preview.jpg"
    stamp_file = root / "outputs" / "live_preview.src"
    src_stamp = str(src.stat().st_mtime_ns)
    # Re-encode whenever preview.png changed at all (exact mtime, not "newer than", so nothing is ever stale).
    if not out.exists() or not stamp_file.exists() or stamp_file.read_text() != src_stamp:
        from PIL import Image
        tmp = out.with_name(f".{out.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp.jpg")
        try:
            with Image.open(src) as im:
                im = im.convert("RGB")
                im.thumbnail((1200, 1200))
                im.save(tmp, "JPEG", quality=85)
            atomic_replace(tmp, out)
            _atomic_write_text(stamp_file, src_stamp)
        except (OSError, ValueError, SyntaxError):
            tmp.unlink(missing_ok=True)
            # Mid-write by the engine: show the last good frame now, but don't let it be cached under this URL.
            if out.exists():
                return Response(content=out.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})
            raise HTTPException(503, "preview is being rendered", headers={"Retry-After": "1", "Cache-Control": "no-store"})
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
    return Response(content=out.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "public, max-age=31536000, immutable"})


@router.get("/{stack_id}/live/preview-fast.webp")
def live_preview_fast(stack_id: str, t: str = "", v: int = 0):
    """Small compressed Live preview (~800 px WebP) written ahead of preview.png after every sub."""
    import hmac
    from .engine.progressive import FAST_PREVIEW_NAME, ensure_fast_preview_file

    if not _ID.match(stack_id) or not hmac.compare_digest(t, live_preview_token(stack_id)):
        raise HTTPException(404, "not found")
    root = stacks_root() / stack_id
    path = ensure_fast_preview_file(root)
    if path is None or not path.is_file():
        raise HTTPException(404, "no preview yet")
    media = "image/webp" if path.suffix.lower() == ".webp" else "image/jpeg"
    headers = {"Cache-Control": "public, max-age=31536000, immutable"} if v else {"Cache-Control": "no-cache"}
    etag = f'"{path.stat().st_mtime_ns}"'
    headers["ETag"] = etag
    return Response(content=path.read_bytes(), media_type=media, headers=headers)


@router.get("/{stack_id}/tiles/{z}/{x}/{y}")
def live_tile(stack_id: str, z: int, x: int, y: int, request: Request, t: str = "", v: int = 0, r: str = ""):
    """One full-resolution tile for the zoomed Live view. Same capability token as preview.jpg."""
    import hmac
    from .engine.progressive import render_tile, tile_etag, tile_revision

    if not _ID.match(stack_id) or not hmac.compare_digest(t, live_preview_token(stack_id)):
        raise HTTPException(404, "not found")
    if z < 0 or x < 0 or y < 0:
        raise HTTPException(404, "not found")
    root = stacks_root() / stack_id
    current = tile_revision(root)
    if r and r != current:
        raise HTTPException(404, "stale tile revision")
    inm = request.headers.get("if-none-match")
    expected = tile_etag(current, z, x, y)
    cache = {"Cache-Control": "public, max-age=31536000, immutable", "ETag": expected, "X-Tile-Revision": current}
    if inm and inm.strip() == expected:
        return Response(status_code=304, headers=cache)
    try:
        data, etag, revision = render_tile(root, z, x, y)
    except FileNotFoundError:
        raise HTTPException(404, "no preview yet")
    except ValueError:
        raise HTTPException(404, "not found")
    cache["ETag"] = etag
    cache["X-Tile-Revision"] = revision
    return Response(content=data, media_type="image/jpeg", headers=cache)


@router.get("/{stack_id}/live/display.jpg")
def live_display(stack_id: str, t: str = "", v: int = 0):
    """The host's display-slider preview. Separate from the master files and the fast raw preview."""
    import hmac
    if not _ID.match(stack_id) or not hmac.compare_digest(t, live_preview_token(stack_id)):
        raise HTTPException(404, "not found")
    root = stacks_root() / stack_id / "outputs"
    src = root / "display_preview.jpg"
    if not src.is_file():
        src = root / "display_preview.png"
    if not src.is_file():
        raise HTTPException(404, "no display preview yet")
    return Response(content=src.read_bytes(), media_type="image/jpeg" if src.suffix == ".jpg" else "image/png",
                    headers={"Cache-Control": "no-cache"})


@router.get("/{stack_id}/live/before.jpg")
def live_before(stack_id: str, t: str = "", v: int = 0):
    """Screen 15: the Live view as it was before the last re-calibration (the slider's "Before · vN" side)."""
    import hmac
    if not _ID.match(stack_id) or not hmac.compare_digest(t, live_preview_token(stack_id)):
        raise HTTPException(404, "not found")
    src = stacks_root() / stack_id / "outputs" / "before_recal.png"
    if not src.exists():
        raise HTTPException(404, "no earlier render")
    from PIL import Image
    buf = io.BytesIO()
    with Image.open(src) as im:
        im = im.convert("RGB")
        im.thumbnail((1200, 1200))
        im.save(buf, "JPEG", quality=85)
    return Response(content=buf.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "public, max-age=31536000, immutable"})


def live_before_url(stack_id: str, version: int) -> str:
    return f"/api/stacks/{stack_id}/live/before.jpg?v={int(version)}&t={live_preview_token(stack_id)}"


@router.get("/{stack_id}/live/autocal-before.jpg")
def live_autocal_before(stack_id: str, t: str = "", v: int = 0):
    """The Live view from before synthetic calibration was first applied (the before side of a later slider)."""
    import hmac
    if not _ID.match(stack_id) or not hmac.compare_digest(t, live_preview_token(stack_id)):
        raise HTTPException(404, "not found")
    src = stacks_root() / stack_id / "outputs" / "before_autocal.png"
    if not src.exists():
        raise HTTPException(404, "no earlier render")
    from PIL import Image
    buf = io.BytesIO()
    with Image.open(src) as im:
        im = im.convert("RGB")
        im.thumbnail((1200, 1200))
        im.save(buf, "JPEG", quality=85)
    return Response(content=buf.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "public, max-age=31536000, immutable"})


def live_autocal_before_url(stack_id: str, version: int) -> str:
    return f"/api/stacks/{stack_id}/live/autocal-before.jpg?v={int(version or 0)}&t={live_preview_token(stack_id)}"


@router.get("/{stack_id}/outputs/{kind}")
def get_output(stack_id: str, kind: str, who: dict = Depends(current_member)):
    if kind not in OUTPUT_FILES:
        raise HTTPException(404, "unknown output")
    s = _open(stack_id)
    _require_stack_read(s, who)
    name, media = OUTPUT_FILES[kind]
    path = s.root / "outputs" / name
    if not path.exists():
        raise HTTPException(404, "no master yet")
    return FileResponse(path, media_type=media, filename=f"{s.m['name'].replace(' ', '_')}_{name}")


@router.get("/{stack_id}/views/{view}")
def party_view(
    stack_id: str, view: Literal["global", "personal", "coverage"],
    format: Literal["png", "npy"] | None = None,
    channel: str | None = None, rig: str | None = None, filter: str | None = None,
    who: dict = Depends(current_member),
):
    """Live PNGs or full-grid NPY arrays. Personal without a format lists the caller's masters."""
    import numpy as np
    from PIL import Image

    from .engine.outputs import to_uint8
    from .engine.stretch import live_autostretch

    headers = {"Cache-Control": "private, no-store"}
    member = str(who["id"])
    s = _open(stack_id)
    party_id = s.m.get("party_id") or s.m.get("retired_party_id")
    if not _require_active_party(party_id, member) and _member_of(s, who).get("status") != ACTIVE:
        raise HTTPException(403, "join this stack first")

    enabled = party_accumulator_enabled()
    if not enabled:
        headers["X-Party-View-Fallback"] = "current-stack"
    if view == "personal" and format is None:
        groups = s.personal_view_groups(member) if enabled and not s.frames_cleared() else {}
        return JSONResponse({
            "fallback": not enabled,
            "masters": [
                {"rig": key[0], "filter": key[1], "channel": key[2], "subs": len(ids)}
                for key, ids in sorted(groups.items())
            ],
        }, headers=headers)

    if channel is not None and channel not in CHANNELS + (OTHER,):
        raise HTTPException(404, "unknown channel")
    preview = format != "npy"
    # Use the published Live image for the default Global view and the flag-off fallback.
    if preview and (not enabled or (view == "global" and channel is None)):
        path = s.root / "outputs" / "preview.png"
        if path.is_file():
            return FileResponse(path, media_type="image/png", headers=headers)

    personal = None
    if view == "personal" and enabled:
        if rig is None or filter is None or channel is None:
            raise HTTPException(422, "select a rig, filter and channel")
        personal = (member, (rig, filter, channel))
    try:
        with _lock(stack_id):
            s = _open(stack_id)
            if not enabled:
                image = s.linear_master()
            elif view == "global" and s.frames_cleared():
                image = s.channel_master(channel) if channel else s.linear_master()
            else:
                image = s.party_view_image(view, preview=preview, personal=personal, channel=channel)
    except SessionError as exc:
        raise HTTPException(exc.code, str(exc), headers=headers) from exc
    except FileNotFoundError as exc:
        raise HTTPException(404, "registered frames are unavailable", headers=headers) from exc
    buffer = io.BytesIO()
    if not preview:
        np.save(buffer, image, allow_pickle=False)
        return Response(buffer.getvalue(), media_type="application/octet-stream", headers=headers)
    if enabled and view == "coverage":
        display = image / max(int(image.max()), 1)
    else:
        display, _ = live_autostretch(preview_source(image))
    Image.fromarray(to_uint8(display)).save(buffer, "PNG")
    return Response(buffer.getvalue(), media_type="image/png", headers=headers)


CHANNEL_FILES = {"fits": ("master.fits", "application/fits"), "preview": ("preview.jpg", "image/jpeg")}


class BlendBody(BaseModel):
    source: str = "Ha"  # Ha | OIII | SII
    target: str = "R"  # R | G | B | L
    strength: float = 0.5  # 0..1
    mode: str | None = None  # R/G/B: screen | max | add ; L: lighten | add | screen


class CombineBody(BaseModel):
    weights: list[float] = [1.0, 1.0, 1.0]  # R, G, B
    strength: float = 0.5  # 0..1, how much of the composite goes into the color master
    mode: str | None = None  # average | lighten


@router.get("/{stack_id}/masters")
def list_masters(stack_id: str, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _require_stack_read(s, who)
    return {"primary": s.primary_channel(), "masters": s.masters(), "blend_modes": BLEND_MODES,
            "combine_modes": COMBINE_MODES, "blends": s.m.get("blends") or {}, "combine": s.m.get("combine"),
            "dark_sky": s.dark_sky_status(), "contributions": s.contributions()}


DARK_SKY_FILES = {
    "fits": ("master.fits", "application/fits"),
    "preview": ("preview.jpg", "image/jpeg"),
    "live": ("preview.png", "image/png"),
}


@router.get("/{stack_id}/masters/dark-sky/{kind}")
def get_dark_sky_output(stack_id: str, kind: str, who: dict = Depends(current_member)):
    if kind not in DARK_SKY_FILES:
        raise HTTPException(404, "unknown master")
    s = _open(stack_id)
    name, media = DARK_SKY_FILES[kind]
    path = s.root / "outputs" / "dark_sky" / name
    if not path.exists():
        try:
            s._write_dark_sky_master()
        except SessionError as exc:
            raise HTTPException(exc.code, str(exc))
        path = s.root / "outputs" / "dark_sky" / name
    if not path.exists():
        raise HTTPException(404, "no dark-sky master yet")
    return FileResponse(path, media_type=media, filename=f"{s.m['name'].replace(' ', '_')}_dark_sky_{name}")


@router.get("/{stack_id}/masters/{channel}/{kind}")
def get_channel_output(stack_id: str, channel: str, kind: str, who: dict = Depends(current_member)):
    if channel not in CHANNELS + (OTHER,) or kind not in CHANNEL_FILES:
        raise HTTPException(404, "unknown master")
    s = _open(stack_id)
    _require_stack_read(s, who)
    name, media = CHANNEL_FILES[kind]
    path = s.root / "outputs" / "channels" / channel / name
    if not path.exists():
        raise HTTPException(404, f"no subs yet for {channel}")
    return FileResponse(path, media_type=media, filename=f"{s.m['name'].replace(' ', '_')}_{channel}_{name}")


@router.post("/{stack_id}/blend")
def blend_narrowband(stack_id: str, body: BlendBody, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _member_of(s, who)
    with _lock(stack_id):
        try:
            return s.blend(body.target, body.strength, body.mode, source=body.source)
        except SessionError as exc:
            raise HTTPException(exc.code, str(exc))


_BLEND_KEY = re.compile(r"^(Ha|OIII|SII)_(R|G|B|L)$")


@router.get("/{stack_id}/blend/{key}/{kind}")
def get_blend_output(stack_id: str, key: str, kind: str, who: dict = Depends(current_member)):
    if key in ("R", "L"):  # first version: /blend/R, /blend/L meant Ha
        key = f"Ha_{key}"
    if not _BLEND_KEY.match(key) or kind not in CHANNEL_FILES:
        raise HTTPException(404, "unknown blend")
    s = _open(stack_id)
    _require_stack_read(s, who)
    name, media = CHANNEL_FILES[kind]
    path = s.root / "outputs" / "blend" / key / name
    if not path.exists():
        raise HTTPException(404, "no blend yet")
    label = (s.m.get("blends") or {}).get(key, {}).get("name", key).replace(">", "-to-").replace("+", "_")
    return FileResponse(path, media_type=media, filename=f"{s.m['name'].replace(' ', '_')}_{label}_{name}")


@router.post("/{stack_id}/combine")
def combine_rgb(stack_id: str, body: CombineBody, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _member_of(s, who)
    with _lock(stack_id):
        try:
            return s.combine(tuple(body.weights), body.strength, body.mode)
        except SessionError as exc:
            raise HTTPException(exc.code, str(exc))


@router.get("/{stack_id}/combine/{which}/{kind}")
def get_combine_output(stack_id: str, which: str, kind: str, who: dict = Depends(current_member)):
    """which = rgb (the mono RGB composite) or color (color master + composite)."""
    if which not in ("rgb", "color") or kind not in CHANNEL_FILES:
        raise HTTPException(404, "unknown output")
    s = _open(stack_id)
    _require_stack_read(s, who)
    name, media = CHANNEL_FILES[kind]
    path = s.root / "outputs" / "combine" / which / name
    if not path.exists():
        raise HTTPException(404, "no RGB combine yet")
    label = "RGB" if which == "rgb" else "OSC+RGB"
    return FileResponse(path, media_type=media, filename=f"{s.m['name'].replace(' ', '_')}_{label}_{name}")


class AutoBody(BaseModel):
    target: str | None = None  # e.g. "M42"; default: plate solve / OBJECT header / stack name
    pick: int | None = None  # save this variant (index into candidates) instead of the best


@router.post("/{stack_id}/auto")
def auto_blend(stack_id: str, body: AutoBody | None = None, who: dict = Depends(current_member)):
    """Pick a blend recipe and the candidate closest to reference images of the target.

    References come from the AstroBin API when ASTROBIN_API_KEY and ASTROBIN_API_SECRET are set
    (statistics only; images are never stored or shown), else from a labelled mock fixture."""
    s = _open(stack_id)
    _member_of(s, who)
    with _lock(stack_id):
        try:
            b = body or AutoBody()
            return s.auto_blend(b.target, pick=b.pick)
        except SessionError as exc:
            raise HTTPException(exc.code, str(exc))


AUTO_FILES = {**CHANNEL_FILES, "before": ("before.jpg", "image/jpeg")}  # before: the base with After's display curve


@router.get("/{stack_id}/auto/{kind}")
def get_auto_output(stack_id: str, kind: str, who: dict = Depends(current_member)):
    if kind not in AUTO_FILES:
        raise HTTPException(404, "unknown output")
    s = _open(stack_id)
    _require_stack_read(s, who)
    name, media = AUTO_FILES[kind]
    path = s.root / "outputs" / "auto" / name
    if not path.exists():
        raise HTTPException(404, "no auto blend yet")
    label = (s.m.get("auto") or {}).get("recipe", "Auto")
    return FileResponse(path, media_type=media, filename=f"{s.m['name'].replace(' ', '_')}_{label}_{name}")


class PaletteBody(BaseModel):
    name: str = "HOO"  # HOO | Foraxx | SHO
    ha_in_green: float = 0.0  # HOO only, 0..0.6


@router.post("/{stack_id}/palette")
def make_palette(stack_id: str, body: PaletteBody, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _member_of(s, who)
    with _lock(stack_id):
        try:
            return s.palette(body.name, body.ha_in_green)
        except SessionError as exc:
            raise HTTPException(exc.code, str(exc))


@router.get("/{stack_id}/palette/{name}/{kind}")
def get_palette_output(stack_id: str, name: str, kind: str, who: dict = Depends(current_member)):
    if name not in ("HOO", "Foraxx", "SHO") or kind not in CHANNEL_FILES:
        raise HTTPException(404, "unknown palette")
    s = _open(stack_id)
    _require_stack_read(s, who)
    fname, media = CHANNEL_FILES[kind]
    path = s.root / "outputs" / "palette" / name / fname
    if not path.exists():
        raise HTTPException(404, "no palette yet")
    return FileResponse(path, media_type=media, filename=f"{s.m['name'].replace(' ', '_')}_{name}_{fname}")


# ---------------------------------------------------------------- downloads (every member, every master)
def party_member(party_id: int | None, user_id: str) -> bool:
    """Active members only. Pending, denied, and people who left do not count."""
    if party_id is None:
        return False
    try:
        pid, uid = int(party_id), int(user_id)
    except (TypeError, ValueError):
        return False
    try:
        from .db import session
        from .models import Party
        from .party_access import is_active_member

        with session() as db:
            party = db.get(Party, pid)
            if party is None:
                return False
            if uid == party.host_user_id:
                return True
            from sqlalchemy import select

            from .models import PartyMember

            member = db.scalar(select(PartyMember).where(
                PartyMember.party_id == pid, PartyMember.user_id == uid))
            return is_active_member(member)
    except Exception:
        return False


def _party_db(party_id, user_id):
    """(party, user id) or (None, None) when this is not a database party.

    A non-numeric user id, or a party id with no row, is a legacy stack. Database
    errors are not swallowed: the caller turns them into 503.
    """
    if party_id is None:
        return None, None
    try:
        pid = int(party_id)
    except (TypeError, ValueError):
        return None, None
    from .db import session
    from .models import Party

    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        # Engine tests use names ("amy") as member ids. Real accounts are integers.
        return None, None
    with session() as db:
        party = db.get(Party, pid)
        if party is None:
            return None, None
        db.expunge(party)
        return party, uid


def _require_active_party(party_id, user_id) -> bool:
    """Enforce view rights for a real party and report whether one was found."""
    try:
        party, uid = _party_db(party_id, user_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "Party membership could not be checked.") from exc
    if party is None:
        return False
    from .db import session
    from .party_access import enforce_party_right

    try:
        with session() as db:
            enforce_party_right(db, party.id, uid, "view")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "Party membership could not be checked.") from exc
    return True


def _require_stack_officer(party_id, user_id) -> None:
    """Opening a stack on a real party is host or co-host only."""
    try:
        party, uid = _party_db(party_id, user_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "Party membership could not be checked.") from exc
    if party is None:
        return
    from sqlalchemy import select

    from .db import session
    from .models import PartyMember
    from .party_access import effective_role, is_active_member

    try:
        with session() as db:
            party = db.get(type(party), party.id)
            if uid == party.host_user_id:
                return
            member = db.scalar(select(PartyMember).where(
                PartyMember.party_id == party.id, PartyMember.user_id == uid))
            if is_active_member(member) and effective_role(party, member, uid) == "co-host":
                return
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "Party membership could not be checked.") from exc
    raise HTTPException(403, "Only the host or a co-host can open a stack for this party.")


def _stack_listed_for(party_id, user_id) -> bool:
    """Legacy stacks stay listed. A real party stack is listed only for active members."""
    try:
        party, uid = _party_db(party_id, user_id)
    except HTTPException:
        return False
    except Exception:
        return False
    if party is None:
        return True
    return party_member(party.id, uid)


def _enforce_party_right(party_id, user_id, right: str) -> None:
    """Upload, download, and publish follow the active role. Fail closed for a real party."""
    try:
        party, uid = _party_db(party_id, user_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "Party membership could not be checked.") from exc
    if party is None:
        return
    from .db import session
    from .party_access import enforce_party_right

    try:
        with session() as db:
            enforce_party_right(db, party.id, uid, right)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "Party membership could not be checked.") from exc


def _can_download(s: StackSession, who: dict) -> None:
    if who["id"] in s.m["members"] or party_member(s.m.get("party_id"), who["id"]):
        _enforce_party_right(s.m.get("party_id"), who.get("id"), "download")
        return
    # A stack retired when the host changed the party's target stays downloadable by that party's members.
    if s.m.get("retired_party_id") is not None and party_member(s.m.get("retired_party_id"), who["id"]):
        _enforce_party_right(s.m.get("retired_party_id"), who.get("id"), "download")
        return
    raise HTTPException(403, "Only members of this Star Party can download its masters")


def _fmt(format: str) -> str:
    from .engine.downloads import FORMATS

    f = (format or "fits").lower()
    f = {"tif": "tiff", "jpg": "jpeg", "fit": "fits"}.get(f, f)
    if f not in FORMATS:
        raise HTTPException(400, f"format must be one of {', '.join(FORMATS)}")
    return f


def _download(s: StackSession, item: str, format: str) -> Response:
    from .engine import downloads

    try:
        data, name, media = downloads.render(s, item, _fmt(format))
    except downloads.DownloadError as exc:
        raise HTTPException(exc.code, str(exc))
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _download_all(s: StackSession, format: str, include: str | None = None, members: str | None = None) -> Response:
    from .engine import downloads

    inc = None
    if include:
        inc = {x for x in include.split(",") if x}
        if not inc <= {"group", "members"}:
            raise HTTPException(422, "include is group and/or members")
    try:
        data, name = downloads.zip_all(s, _fmt(format), include=inc,
                                       members={m for m in members.split(",") if m} if members else None)
    except downloads.DownloadError as exc:
        raise HTTPException(exc.code, str(exc))
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _list_downloads(s: StackSession) -> dict:
    from .engine import downloads

    return {"stack": s.m["id"], "target": downloads.target_name(s), "formats": list(downloads.FORMATS),
            "default_format": "fits", "items": downloads.items(s), "member_items": downloads.member_items(s),
            "date": downloads.night_date(s)}


@router.get("/{stack_id}/downloads")
def list_downloads(stack_id: str, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _can_download(s, who)
    return _list_downloads(s)


@router.get("/{stack_id}/download-all")
def download_all(stack_id: str, format: str = "fits", include: str | None = None, members: str | None = None,
                 who: dict = Depends(current_member)):
    s = _open(stack_id)
    _can_download(s, who)
    if include and "members" in include and s.m.get("share_member_masters") is False and \
            not (s.m["members"].get(who["id"]) or {}).get("host"):
        members = who["id"]
    return _download_all(s, format, include, members)


@router.get("/{stack_id}/download/{item}")
def download_item(stack_id: str, item: str, format: str = "fits", who: dict = Depends(current_member)):
    s = _open(stack_id)
    _can_download(s, who)
    return _download(s, item, format)


def _party_stack(party_id: int, who: dict) -> StackSession:
    root = stacks_root()
    found = []
    if root.exists():
        for d in sorted(root.iterdir()):
            if d.is_dir() and _ID.match(d.name):
                try:
                    st = StackSession(d)
                except SessionError:
                    continue
                if st.m.get("party_id") == party_id:
                    found.append(st)
    if not found:
        raise HTTPException(404, "This Star Party has no stack yet")
    s = max(found, key=lambda st: len(st.accepted_ids()))
    _can_download(s, who)
    return s


@party_router.get("/{party_id}/masters/downloads")
def party_downloads(party_id: int, who: dict = Depends(current_member)):
    return _list_downloads(_party_stack(party_id, who))


@party_router.get("/{party_id}/masters/download-all")
def party_download_all(party_id: int, format: str = "fits", include: str | None = None, members: str | None = None,
                       who: dict = Depends(current_member)):
    s = _party_stack(party_id, who)
    if include and "members" in include and s.m.get("share_member_masters") is False and \
            not (s.m["members"].get(who["id"]) or {}).get("host"):
        members = who["id"]
    return _download_all(s, format, include, members)


@party_router.get("/{party_id}/masters/{item}/download")
def party_download(party_id: int, item: str, format: str = "fits", who: dict = Depends(current_member)):
    return _download(_party_stack(party_id, who), item, format)


# ---------------------------------------------------------------- sky view (each member's FOV)
class SolveBody(BaseModel):
    ra: float
    dec: float
    pa_deg: float = 0.0
    scale_arcsec_px: float
    width_px: int
    height_px: int
    via: str = "astrometry"
    rig_id: int | None = None  # which of my rigs, when I shoot with more than one


@router.post("/{stack_id}/solves")
def post_solve(stack_id: str, body: SolveBody, who: dict = Depends(current_member)):
    """A member posts the plate solve of their own frame (ASIAIR / astrometry.net); never someone else's."""
    s = _open(stack_id)
    _member_of(s, who)
    with _lock(stack_id):
        try:
            return s.post_solve(who["id"], body.ra, body.dec, body.pa_deg, body.scale_arcsec_px, body.width_px,
                                body.height_px, body.via[:40], rig_id=body.rig_id)
        except SessionError as exc:
            raise HTTPException(exc.code, str(exc))


class PlanBody(BaseModel):
    kind: str
    rig: str = "default"
    rig_id: int | None = None
    headers: list[str] = []


@router.post("/{stack_id}/calibration/plan")
def calibration_plan(stack_id: str, body: PlanBody, who: dict = Depends(current_member)):
    """SPEC 2.1 / screen 13: what these calibration frames would re-calibrate, before anything uploads."""
    from .engine.master_library import frame_meta, header_from_text
    kind = (body.kind or "").strip().lower()
    if kind not in CAL_KINDS:
        raise HTTPException(422, f"kind must be one of {sorted(CAL_KINDS)}")
    if len(body.headers) > 64 or any(len(h) > 2880 * 36 for h in body.headers):
        raise HTTPException(413, "too many or too long headers")
    rig = _require_rig(body.rig)
    s = _open(stack_id)
    _member_of(s, who)
    if body.rig_id:
        rig = s.rig_key(who["id"], rig, (rig_snapshot_for(who, body.rig_id) or {}).get("rig_id"))
    try:
        metas = [frame_meta(header_from_text(h)) for h in body.headers]
    except Exception:
        raise HTTPException(422, "could not read a FITS header")
    return s.calibration_plan(who["id"], rig, kind, metas)


class ApplyToBody(BaseModel):
    apply_to: str
    rig: str = "default"
    rig_id: int | None = None


@router.post("/{stack_id}/calibration/apply_to")
def calibration_apply_to(stack_id: str, body: ApplyToBody, who: dict = Depends(current_member)):
    """SPEC 2.1 step 2 before the phone sends the frames through the ASIAIR pipeline (one /subs request per frame):
    "existing" re-calibrates my subs here once the masters are rebuilt, "future" applies only from now on."""
    if body.apply_to not in ("existing", "future"):
        raise HTTPException(422, "apply_to must be existing or future")
    rig = _require_rig(body.rig)
    s = _open(stack_id)
    _member_of(s, who)
    if body.rig_id:
        rig = s.rig_key(who["id"], rig, (rig_snapshot_for(who, body.rig_id) or {}).get("rig_id"))
    with s._locked():
        s.m.setdefault("calibration_apply", {}).setdefault(who["id"], {})[rig] = body.apply_to
    return {"rig": rig, "apply_to": body.apply_to}


class ExcludeBody(BaseModel):
    member: str
    excluded: bool = True


def _party_system_line(party_id, text: str) -> None:
    try:
        from .db import session
        from .models import PartyMessage
        with session() as db:
            db.add(PartyMessage(party_id=int(party_id), user_id=None, kind="system", body=text))
            db.commit()
    except Exception:
        pass


@router.post("/{stack_id}/group/exclude")
def group_exclude(stack_id: str, body: ExcludeBody, who: dict = Depends(current_member)):
    """SPEC 3.3: host only. Leave a member's subs out of the group master (or back in) and restack. Their own
    master, Download all and points are unchanged."""
    s = _open(stack_id)
    _host(s, who)
    try:
        with (_lock(stack_id) if party_accumulator_enabled() else nullcontext()):
            out = s.set_excluded(body.member, body.excluded, by=who["id"])
    except SessionError as exc:
        raise HTTPException(exc.code, str(exc))
    if out["changed"]:
        name = (s.m["members"].get(str(body.member)) or {}).get("name") or "a member"
        host = (s.m["members"].get(who["id"]) or {}).get("name") or "The host"
        if s.m.get("party_id"):
            _party_system_line(s.m["party_id"], f"{host} left {name}'s subs out of the group master; their own master is unchanged."
                               if body.excluded else f"{host} put {name}'s subs back in the group master.")
        _schedule_integrate(stack_id, "*")
        _notify_party(stack_id, "stack")
    return {**out, "job": "restack" if out["changed"] else None}


def _member_masters_access(s: StackSession, who: dict, member: str) -> None:
    _can_download(s, who)
    if str(member) != who["id"] and s.m.get("share_member_masters") is False and \
            not (s.m["members"].get(who["id"]) or {}).get("host"):
        raise HTTPException(403, "The host turned off downloading other members' masters")


# QA 9b3ee71 F-2 (P1): member masters are built by one background worker per stack under heavy.slot (one heavy job
# per process, memory-gated, preempted by lights), never in a request. Repeat invalidations coalesce: a member that
# is already queued or running is not queued again; one that goes stale mid-build is rebuilt once afterwards.
_member_state: dict[str, dict] = {}  # stack -> {pending, running, worker, errors, error_sig, last_fail_at}
_member_state_lock = threading.Lock()
# After a failed member build, wait this long before taking the slot for another member (QA 42aad06 B1).
_MEMBER_FAIL_BACKOFF_S = 2.0


def _member_worker(stack_id: str) -> None:
    while True:
        with _member_state_lock:
            st = _member_state[stack_id]
            if not st["pending"] or stopping(stack_id):
                st["pending"], st["running"], st["worker"] = ([] if stopping(stack_id) else st["pending"]), None, False
                return
            mid = st["pending"].pop(0)
            st["running"] = mid
        failed = False
        try:
            with _background(stack_id):
                with heavy.slot(f"member master {stack_id}", key=("member_master", stack_id, mid),
                                priority=heavy.PRIORITY_LOW):
                    preempt.check()
                    _open(stack_id).build_member_master(mid)
            with _member_state_lock:
                st["errors"].pop(mid, None)
                st.setdefault("error_sig", {}).pop(mid, None)
        except preempt.Preempted:
            with _member_state_lock:  # a light came in: build after it
                if mid not in st["pending"]:
                    st["pending"].insert(0, mid)
        except Exception as exc:  # persist error; do not requeue until ?retry=true or this member's input changes
            log.warning("member master build failed for %s/%s: %s", stack_id, mid, exc)
            failed = True
            sig = ""
            try:
                sig = _open(stack_id)._member_input_sig(mid)
            except Exception:
                pass
            with _member_state_lock:
                st["errors"][mid] = str(exc)[:200]
                st.setdefault("error_sig", {})[mid] = sig
        finally:
            with _member_state_lock:
                st["running"] = None
        # Back off after a failure so a bad member cannot tight-loop heavy.slot (QA 42aad06 B1).
        # The release above also lets a waiting calibration take the slot before the next member (B2).
        if failed:
            _time.sleep(_MEMBER_FAIL_BACKOFF_S)


def _schedule_member_masters(stack_id: str, mids) -> None:
    sigs = {}
    try:
        s = _open(stack_id)
        sigs = {mid: s._member_input_sig(mid) for mid in mids}
    except Exception:
        pass
    with _member_state_lock:
        st = _member_state.setdefault(stack_id, {"pending": [], "running": None, "worker": False,
                                                 "errors": {}, "error_sig": {}})
        st.setdefault("errors", {})
        st.setdefault("error_sig", {})
        if stopping(stack_id):
            return
        for mid in mids:
            if mid in st["errors"]:
                # Same input as the failed build: stay in error until GET ?retry=true or new subs/calibration.
                if st["error_sig"].get(mid) == sigs.get(mid):
                    continue
                st["errors"].pop(mid, None)
                st["error_sig"].pop(mid, None)
            if mid not in st["pending"] and mid != st["running"]:
                st["pending"].append(mid)
        if st["worker"] or not st["pending"]:
            return
        st["worker"] = True
    threading.Thread(target=_member_worker, args=(stack_id,), daemon=True, name=f"member-masters-{stack_id}").start()


def member_master_states(stack_id: str) -> dict:
    with _member_state_lock:
        st = _member_state.get(stack_id) or {}
        return {"pending": list(st.get("pending") or []), "running": st.get("running"), "errors": dict(st.get("errors") or {})}


def wait_member_masters(timeout: float = 60.0) -> None:
    """Tests: block until every member-master worker is idle."""
    end = _time.monotonic() + timeout
    while _time.monotonic() < end:
        with _member_state_lock:
            if not any(st["worker"] or st["pending"] for st in _member_state.values()):
                return
        _time.sleep(0.05)


@router.get("/{stack_id}/masters/members")
def member_masters(stack_id: str, retry: bool = False, who: dict = Depends(current_member)):
    """SPEC 3.1/3.2: the group master's numbers plus every member's own master. QA 9b3ee71 F-2: status only. It
    never builds and never takes the stack lock; stale masters are queued for the background worker. Each member
    and channel has a `state`: ready (fresh master), queued, running, or error; a stale master that exists is still
    served (`has_master`) while its rebuild runs."""
    s = _open(stack_id)
    _can_download(s, who)
    built = s.member_masters(build=False)
    if retry:
        with _member_state_lock:
            st = _member_state.get(stack_id) or {}
            st.get("errors", {}).clear()
            st.get("error_sig", {}).clear()
    stale = s.stale_member_masters()
    if stale:
        _schedule_member_masters(stack_id, stale)
    jobs = member_master_states(stack_id)
    contrib = {c["member"]: c for c in s.contributions()}
    rows = []
    for mid, mem in s.m["members"].items():
        chans = built.get(mid) or {}
        state = ("error" if mid in jobs["errors"] else "running" if jobs["running"] == mid
                 else "queued" if mid in jobs["pending"] or mid in stale else "ready")
        for c_ in chans.values():
            c_["state"] = "ready" if c_.get("fresh") else state
        c = contrib.get(mid) or {}
        rows.append({"member": mid, "name": mem.get("name"), "excluded": bool(c.get("excluded")),
                     "calibration": c.get("calibration") or {}, "subs": c.get("subs_in_stack", 0), "minutes": c.get("minutes", 0),
                     "sky": c.get("sky"), "dark_sky_weight_pct": c.get("dark_sky_weight_pct"),
                     "channels": chans, "rig": mem.get("rig"), "state": state if chans else "ready",
                     **({"error": jobs["errors"][mid]} if mid in jobs["errors"] else {})})
    rows.sort(key=lambda r: -r["minutes"])
    group = s.group_metrics()  # quarantines a truncated group master instead of 500 (QA d1df8a5 SIGBUS/EOFError)
    # Rebuild the group master off the request if it was missing or unreadable; same coalescing worker as integrate.
    if not s.frames_cleared():
        primary = s.primary_channel()
        if primary and s.accepted_ids(primary) and not s._has_master(primary):
            _schedule_integrate(stack_id, "*")
    return {"group": group, "members": rows, "exclude_members": s.m.get("exclude_members") or [],
            "share_member_masters": s.m.get("share_member_masters") is not False}


@router.get("/{stack_id}/masters/member/{member}/{channel}/{kind}")
def member_master_file(stack_id: str, member: str, channel: str, kind: str, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _member_masters_access(s, who, member)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", member) or channel not in set(CHANNELS) | {OTHER}:
        raise HTTPException(404, "not found")
    folder = s._member_dir(member, channel)
    if kind == "preview":
        p = folder / "preview.jpg"
        if not p.exists():
            raise HTTPException(404, "no master yet")
        return Response(content=p.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=60"})
    if kind == "fits":
        from .engine import downloads
        try:
            data, name, media = downloads.render(s, f"member-{member}-{channel}", "fits")
        except downloads.DownloadError as exc:
            raise HTTPException(exc.code, str(exc))
        return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})
    raise HTTPException(404, "kind must be preview or fits")


@router.get("/{stack_id}/subs/{sub_id}/thumb.jpg")
def sub_thumb(stack_id: str, sub_id: str, who: dict = Depends(current_member)):
    """One sub's thumbnail with its stars shown by the app (leaderboard member detail, member master)."""
    s = _open(stack_id)
    _can_download(s, who)
    p = s.sub_thumb(sub_id)
    if p is None:
        raise HTTPException(404, "no thumbnail for this sub")
    return Response(content=p.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/{stack_id}/sky")
def get_sky(stack_id: str, who: dict = Depends(current_member)):
    s = _open(stack_id)
    _can_download(s, who)  # party members only
    return s.sky()


@router.get("/{stack_id}/annotations")
def get_annotations(stack_id: str, who: dict = Depends(current_member), limit: int = 80):
    """Catalog objects projected onto the live stack. Works offline from the bundled catalog."""
    from .engine.annotations import annotations_for_stack

    s = _open(stack_id)
    _require_stack_read(s, who)
    cap = max(1, min(int(limit or 80), 200))
    return annotations_for_stack(s, limit=cap)


@party_router.get("/{party_id}/sky")
def party_sky(party_id: int, who: dict = Depends(current_member)):
    return _party_stack(party_id, who).sky()
