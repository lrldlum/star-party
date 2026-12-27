"""Host spectator-link controls and the public read-only watch API."""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response as RawResponse

from .db import session
from .models import Party
from .party_routes import _party_or_404, _viewer
from .spectator import (
    enable_link,
    host_status,
    party_for_token,
    preview_file,
    public_payload,
    revoke_link,
    rotate_link,
)

router = APIRouter()

_READ_ONLY = "This spectator link is read-only."
_MISSING = "No such spectator link."
_HOST_ONLY = "Only the host can manage the spectator link."


def _base_url(request: Request) -> str:
    return str(request.base_url).rstrip("/")


def _require_host(db, request: Request, party_id: int) -> Party:
    viewer = _viewer(db, request, required=True)
    party = _party_or_404(db, party_id)
    if viewer.id != party.host_user_id:
        raise HTTPException(status_code=403, detail=_HOST_ONLY)
    return party


def _party_from_token(db, token: str) -> Party:
    party = party_for_token(db, token)
    if party is None:
        raise HTTPException(status_code=404, detail=_MISSING)
    return party


@router.get("/api/parties/{party_id}/spectator-link")
def get_spectator_link(party_id: int, request: Request):
    db = session()
    try:
        party = _require_host(db, request, party_id)
        return host_status(party, _base_url(request))
    finally:
        db.close()


@router.post("/api/parties/{party_id}/spectator-link")
def create_spectator_link(party_id: int, request: Request):
    db = session()
    try:
        party = _require_host(db, request, party_id)
        enable_link(party)
        db.commit()
        db.refresh(party)
        return host_status(party, _base_url(request))
    finally:
        db.close()


@router.delete("/api/parties/{party_id}/spectator-link")
def delete_spectator_link(party_id: int, request: Request):
    db = session()
    try:
        party = _require_host(db, request, party_id)
        revoke_link(party)
        db.commit()
        return {"enabled": False}
    finally:
        db.close()


@router.post("/api/parties/{party_id}/spectator-link/rotate")
def rotate_spectator_link(party_id: int, request: Request):
    db = session()
    try:
        party = _require_host(db, request, party_id)
        rotate_link(party)
        db.commit()
        db.refresh(party)
        return host_status(party, _base_url(request))
    finally:
        db.close()


@router.get("/api/spectate/{token}")
def spectate_status(token: str):
    db = session()
    try:
        party = _party_from_token(db, token)
        return public_payload(db, party, token)
    finally:
        db.close()


@router.api_route("/api/spectate/{token}", methods=["POST", "PUT", "PATCH", "DELETE"])
def spectate_write_blocked(token: str):
    db = session()
    try:
        _party_from_token(db, token)
    finally:
        db.close()
    raise HTTPException(status_code=405, detail=_READ_ONLY)


@router.get("/api/spectate/{token}/pins")
def spectate_pins(token: str):
    from .party_pins import public_pins

    db = session()
    try:
        party = _party_from_token(db, token)
        return {"pins": public_pins(db, party), "read_only": True}
    finally:
        db.close()


@router.api_route("/api/spectate/{token}/pins", methods=["POST", "PUT", "PATCH", "DELETE"])
def spectate_pins_write_blocked(token: str):
    db = session()
    try:
        _party_from_token(db, token)
    finally:
        db.close()
    raise HTTPException(status_code=405, detail=_READ_ONLY)


@router.get("/api/spectate/{token}/preview.jpg")
def spectate_preview(token: str):
    db = session()
    try:
        party = _party_from_token(db, token)
        found = preview_file(party)
    finally:
        db.close()
    if found is None:
        raise HTTPException(status_code=404, detail="No preview yet.")
    path, media = found
    return RawResponse(
        content=path.read_bytes(),
        media_type=media,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.api_route("/api/spectate/{token}/preview.jpg", methods=["POST", "PUT", "PATCH", "DELETE"])
def spectate_preview_write_blocked(token: str):
    db = session()
    try:
        _party_from_token(db, token)
    finally:
        db.close()
    raise HTTPException(status_code=405, detail=_READ_ONLY)


_WATCH_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


def _template(name: str) -> str:
    from pathlib import Path

    return (Path(__file__).resolve().parent / "templates" / name).read_text(encoding="utf-8")


def _watch_html(token: str) -> str:
    return _template("spectator.html").replace("{{TOKEN_JSON}}", json.dumps(token))


def _unavailable_page() -> HTMLResponse:
    return HTMLResponse(_template("spectator_unavailable.html"), status_code=404, headers=_WATCH_HEADERS)


def _watch_page(token: str) -> HTMLResponse:
    db = session()
    try:
        party = party_for_token(db, token)
    finally:
        db.close()
    if party is None:
        return _unavailable_page()
    return HTMLResponse(_watch_html(token), headers=_WATCH_HEADERS)


@router.get("/watch/{token}", response_class=HTMLResponse)
def watch_page(token: str):
    return _watch_page(token)


@router.get("/spectate/{token}", response_class=HTMLResponse)
def spectate_page(token: str):
    return _watch_page(token)


@router.api_route("/watch/{token}", methods=["POST", "PUT", "PATCH", "DELETE"])
@router.api_route("/spectate/{token}", methods=["POST", "PUT", "PATCH", "DELETE"])
def watch_write_blocked(token: str):
    db = session()
    try:
        _party_from_token(db, token)
    finally:
        db.close()
    raise HTTPException(status_code=405, detail=_READ_ONLY)


# Imported by tests that mount a partial app.
__all__ = ["router"]
