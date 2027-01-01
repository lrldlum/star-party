"""Host-only in-app final reprocess for a closed party.

  POST /api/parties/{id}/final-reprocess     host; 202 queued | 200 already built | 409 running
  GET  /api/parties/{id}/final-reprocess     host; job status
  GET  /api/parties/{id}/final-masters/{layer}/{fmt}   party members; fits|tiff|png|jpeg
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from .db import session
from .final_masters import find_party_stack, master_file, read_status, start_job
from .models import Party, User
from .party_logic import party_member
from .party_routes import _party_or_404, _viewer
from .security import resolve_user

router = APIRouter()


def _host_party(db, party_id: int, viewer: User) -> Party:
    party = _party_or_404(db, party_id)
    if viewer.id != party.host_user_id:
        raise HTTPException(status_code=403, detail="Only the host can build final masters.")
    return party


def _stack_or_404(party_id: int):
    root = find_party_stack(party_id)
    if root is None:
        raise HTTPException(status_code=404, detail="This Star Party has no stack yet")
    return root


@router.post("/api/parties/{party_id}/final-reprocess")
def start_final_reprocess(party_id: int, request: Request):
    db = session()
    try:
        viewer = resolve_user(db, request, required=True)
        party = _host_party(db, party_id, viewer)
        if party.status != "closed":
            raise HTTPException(status_code=409, detail="Close the party before building final masters.")
        root = _stack_or_404(party_id)
        payload, code = start_job(root, party_id)
        if code == 409:
            raise HTTPException(status_code=409, detail=payload)
        return JSONResponse(payload, status_code=code)
    finally:
        db.close()


@router.get("/api/parties/{party_id}/final-reprocess")
def final_reprocess_status(party_id: int, request: Request):
    db = session()
    try:
        viewer = resolve_user(db, request, required=True)
        _host_party(db, party_id, viewer)
        root = find_party_stack(party_id)
        if root is None:
            return {"state": "idle", "message": "", "error": None, "stack_id": None, "party_id": party_id, "masters": []}
        return read_status(root, party_id=party_id)
    finally:
        db.close()


@router.get("/api/parties/{party_id}/final-masters/{layer}/{fmt}")
def download_final_master(party_id: int, layer: str, fmt: str, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        member = party_member(db, party, viewer)
        if viewer.id != party.host_user_id and member is None:
            raise HTTPException(status_code=403, detail="Join the party to download its final masters.")
        from .party_logic import downloads_allowed
        if not downloads_allowed(party):
            raise HTTPException(status_code=410, detail="Downloads expired 48 hours after this party ended.")
        root = _stack_or_404(party_id)
        try:
            path, media = master_file(root, layer, fmt)
        except ValueError:
            raise HTTPException(status_code=400, detail="format must be fits, tiff, png, or jpeg") from None
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="No final master yet") from None
        filename = f"{layer}_master.{path.suffix.lstrip('.')}"
        return FileResponse(path, media_type=media, filename=filename)
    finally:
        db.close()
