"""Night Emergence export: start a render, poll status, download the clip."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from .db import session
from .engine.session import SessionError, StackSession
from .engine.timelapse import (
    credits_from_manifest,
    current_status,
    output_file,
    start_render,
)
from .engine_routes import current_member
from .models import Party, User
from .party_access import is_active_member
from .party_logic import party_member, party_target_label
from .party_recap import may_fetch_recap
from .security import resolve_user

router = APIRouter()


def _viewer(db, request: Request) -> User:
    return resolve_user(db, request, required=True, grace=True)


def _party_or_404(db, party_id: int) -> Party:
    party = db.get(Party, party_id)
    if party is None:
        raise HTTPException(status_code=404, detail="No such star party.")
    return party


def _require_party_access(db, party: Party, viewer: User) -> None:
    if may_fetch_recap(db, party, viewer):
        return
    member = party_member(db, party, viewer)
    if viewer.id == party.host_user_id or is_active_member(member):
        return
    raise HTTPException(status_code=403, detail="Join the party to export Night Emergence.")


def _stack_for_party(party_id: int) -> tuple[str, dict, object]:
    from .leaderboard import party_manifests
    from .engine_routes import stacks_root

    best = None
    best_subs = -1
    root = stacks_root()
    for stack_id, manifest in party_manifests(party_id):
        accepted = sum(1 for rec in (manifest.get("subs") or {}).values() if rec.get("status") == "accepted")
        if accepted >= best_subs:
            best = (stack_id, manifest, root / stack_id)
            best_subs = accepted
    if best is None:
        raise HTTPException(status_code=409, detail="This party has no stack to export yet.")
    return best


def _open_stack(stack_id: str) -> StackSession:
    from .engine_routes import _ID, stacks_root

    if not _ID.match(stack_id):
        raise HTTPException(status_code=404, detail="no such stack")
    try:
        return StackSession(stacks_root() / stack_id)
    except SessionError as exc:
        raise HTTPException(exc.code, str(exc))


def _require_stack_read(s: StackSession, who: dict) -> None:
    from .engine_routes import _require_stack_read as require_read

    require_read(s, who)


def _credits_for_party(db, party: Party, manifest: dict) -> list[dict]:
    try:
        from .party_recap import _contributions

        rows = _contributions(db, party)
        if rows:
            return rows
    except Exception:
        pass
    return credits_from_manifest(manifest)


def _target_for_party(db, party: Party, manifest: dict) -> str:
    label = party_target_label(db, party) or manifest.get("name") or "Star Party"
    return str(label)


def _status_payload(stack_root, *, party_id: int | None = None, stack_id: str | None = None) -> dict:
    status = current_status(stack_root)
    download = None
    if party_id is not None:
        download = f"/api/parties/{int(party_id)}/timelapse/download"
        status_url = f"/api/parties/{int(party_id)}/timelapse"
    else:
        download = f"/api/stacks/{stack_id}/timelapse/download"
        status_url = f"/api/stacks/{stack_id}/timelapse"
    return {
        **status,
        "party_id": party_id,
        "stack_id": stack_id,
        "status_url": status_url,
        "download_url": download if status.get("ready") else None,
    }


def _download_response(stack_root, filename_stem: str) -> Response:
    path = output_file(stack_root)
    if path is None:
        raise HTTPException(status_code=409, detail="Night Emergence is not ready yet.")
    status = current_status(stack_root)
    media = status.get("media_type") or "application/octet-stream"
    filename = f"{filename_stem}.{status.get('format') or path.suffix.lstrip('.')}"
    data = path.read_bytes()
    return Response(
        content=data,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, max-age=60",
            "Content-Length": str(len(data)),
        },
    )


@router.post("/api/parties/{party_id}/timelapse")
def start_party_timelapse(party_id: int, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request)
        party = _party_or_404(db, party_id)
        _require_party_access(db, party, viewer)
        stack_id, manifest, stack_root = _stack_for_party(party_id)
        session_obj = None
        try:
            session_obj = StackSession(stack_root)
        except Exception:
            session_obj = None
        start_render(
            stack_root,
            target=_target_for_party(db, party, manifest),
            credits=_credits_for_party(db, party, manifest),
            session=session_obj,
        )
        return _status_payload(stack_root, party_id=party_id, stack_id=stack_id)
    finally:
        db.close()


@router.get("/api/parties/{party_id}/timelapse")
def get_party_timelapse(party_id: int, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request)
        party = _party_or_404(db, party_id)
        _require_party_access(db, party, viewer)
        stack_id, _manifest, stack_root = _stack_for_party(party_id)
        return _status_payload(stack_root, party_id=party_id, stack_id=stack_id)
    finally:
        db.close()


@router.get("/api/parties/{party_id}/timelapse/download")
def download_party_timelapse(party_id: int, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request)
        party = _party_or_404(db, party_id)
        _require_party_access(db, party, viewer)
        _stack_id, _manifest, stack_root = _stack_for_party(party_id)
        return _download_response(stack_root, f"star-party-{party.id}-night-emergence")
    finally:
        db.close()


@router.post("/api/stacks/{stack_id}/timelapse")
def start_stack_timelapse(stack_id: str, who: dict = Depends(current_member)):
    stack = _open_stack(stack_id)
    _require_stack_read(stack, who)
    start_render(
        stack.root,
        target=str(stack.m.get("name") or "Star Party"),
        credits=credits_from_manifest(stack.m, {str(who.get("id")): str(who.get("name") or "Member")}),
        session=stack,
    )
    return _status_payload(stack.root, stack_id=stack_id, party_id=stack.m.get("party_id"))


@router.get("/api/stacks/{stack_id}/timelapse")
def get_stack_timelapse(stack_id: str, who: dict = Depends(current_member)):
    stack = _open_stack(stack_id)
    _require_stack_read(stack, who)
    return _status_payload(stack.root, stack_id=stack_id, party_id=stack.m.get("party_id"))


@router.get("/api/stacks/{stack_id}/timelapse/download")
def download_stack_timelapse(stack_id: str, who: dict = Depends(current_member)):
    stack = _open_stack(stack_id)
    _require_stack_read(stack, who)
    return _download_response(stack.root, f"stack-{stack_id}-night-emergence")
