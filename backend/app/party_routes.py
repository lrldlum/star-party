"""HTTP and websocket routes for Star Party."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from .db import session
from .models import Nomination, Party, PartyMessage, PartyMute, PartyReport, User, Vote
from .party_hub import hub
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
    open_party,
    party_member,
    party_payload,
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


class VoteBody(BaseModel):
    nomination_id: int


class ChatBody(BaseModel):
    # Length is checked in _send_chat so the phone gets a readable message, not a 422 list.
    body: str = Field(default="", max_length=20000)


class ReadBody(BaseModel):
    last_id: int | None = None


class LeaveBody(BaseModel):
    remove_subs: bool = False  # default: subs stay in the shared stack


class LocationBody(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


def _viewer(db, request: Request, required: bool = False) -> User | None:
    return resolve_user(db, request, required=required)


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


def _resolve_target(body: NominateBody) -> tuple[str, float, float]:
    if body.ra is not None and body.dec is not None:
        return body.name.strip(), float(body.ra), float(body.dec)
    key = body.name.strip().lower()
    for catalog_name, common, ra, dec in BRIGHT_OBJECTS:
        label = f"{catalog_name} · {common}"
        if key in {catalog_name.lower(), common.lower(), label.lower()}:
            return label, ra, dec
    raise HTTPException(status_code=400, detail="Name a catalog object, or send RA and Dec.")


@router.get("/api/parties/current")
def current_party(request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=False)
        party = open_party(db)
        if party is None:
            if viewer is None:
                return {"party": None}
            party = ensure_party(db, viewer)
        else:
            party = maybe_close_voting(db, party)
        return {"party": party_payload(db, party, viewer), "leaderboard": leaderboard(db, party)}
    finally:
        db.close()


@router.get("/api/parties")
def list_parties():
    db = session()
    try:
        rows = db.scalars(select(Party).order_by(Party.id.desc())).all()
        return {"parties": [party_payload(db, row, None) for row in rows]}
    finally:
        db.close()


@router.get("/api/parties/{party_id}")
def get_party(party_id: int, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=False)
        party = _party_or_404(db, party_id)
        member = party_member(db, party, viewer)
        messages = db.scalars(
            select(PartyMessage).where(PartyMessage.party_id == party.id).order_by(PartyMessage.id)
        ).all() if member is not None else []
        return {
            "party": {**party_payload(db, party, viewer), "is_member": member is not None},
            "leaderboard": leaderboard(db, party),
            # Chat is members-only; everyone else sees the room without the conversation.
            "messages": [message_payload(db, message) for message in messages],
            "chat_unread": chat_unread(db, party, member) if member is not None else 0,
        }
    finally:
        db.close()


@router.post("/api/parties/{party_id}/nominations")
def nominate(party_id: int, body: NominateBody, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if party.status != "voting":
            raise HTTPException(status_code=400, detail="Voting is closed.")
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
        party = _party_or_404(db, party_id)
        if party.status != "voting":
            raise HTTPException(status_code=400, detail="Voting is closed.")
        nomination = db.get(Nomination, body.nomination_id)
        if nomination is None or nomination.party_id != party.id:
            raise HTTPException(status_code=404, detail="That target is not on tonight's list.")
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
        party = _party_or_404(db, party_id)
        if viewer.id != party.host_user_id:
            raise HTTPException(status_code=403, detail="Only the host can close voting.")
        try:
            close_voting(db, party)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return party_payload(db, party, viewer)
    finally:
        db.close()


@router.post("/api/parties/{party_id}/end")
def end_now(party_id: int, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if viewer.id != party.host_user_id:
            raise HTTPException(status_code=403, detail="Only the host can end the party.")
        end_party(db, party)
        return party_payload(db, party, viewer)
    finally:
        db.close()


@router.post("/api/parties/{party_id}/join")
def join_now(party_id: int, request: Request):
    from .party_logic import join_party

    with session() as db:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        if party.status == "closed":
            raise HTTPException(status_code=409, detail="This party is over.")
        member = join_party(db, party, viewer)
        return {"party_id": party.id, "user_id": viewer.id, "joined_at": member.joined_at.isoformat()}


@router.post("/api/parties/{party_id}/leave")
def leave_now(party_id: int, request: Request, body: LeaveBody | None = None):
    from .party_logic import leave_party

    body = body or LeaveBody()
    with session() as db:
        viewer = _viewer(db, request, required=True)
        party = _party_or_404(db, party_id)
        result = leave_party(db, party, viewer, remove_subs=body.remove_subs)
    return result


@router.get("/api/parties/{party_id}/messages")
def list_messages(party_id: int, request: Request):
    db = session()
    try:
        party = _party_or_404(db, party_id)
        _require_member(db, party, _viewer(db, request, required=True))
        rows = db.scalars(select(PartyMessage).where(PartyMessage.party_id == party.id).order_by(PartyMessage.id)).all()
        return {"messages": [message_payload(db, row) for row in rows]}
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


def _send_chat(db, party: Party, viewer: User, body: str) -> dict:
    with _chat_lock(viewer.id):  # serialises a person's own sends, so a double tap is caught below
        return _send_chat_locked(db, party, viewer, body)


def _send_chat_locked(db, party: Party, viewer: User, body: str) -> dict:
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
    # The same text from the same person within a few seconds is a double tap or a retry: return the
    # message already stored instead of posting it again.
    recent = db.scalar(select(PartyMessage).where(PartyMessage.party_id == party.id, PartyMessage.user_id == viewer.id,
                                                  PartyMessage.kind == "chat", PartyMessage.deleted_at.is_(None))
                       .order_by(PartyMessage.id.desc()).limit(1))
    if recent is not None and recent.body == text and _age_seconds(recent.created_at) < 5:
        return message_payload(db, recent)
    if not allow_chat(viewer.id):
        raise HTTPException(status_code=429, detail="Slow down a little. Five messages every twenty seconds.")
    message = PartyMessage(party_id=party.id, user_id=viewer.id, kind="chat", body=text)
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
        return _send_chat(db, party, viewer, body.body)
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
        message = _send_chat(db, party, viewer, body.body)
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
        return {"ok": True}
    finally:
        db.close()


@router.put("/api/me/location")
def save_location(body: LocationBody, request: Request):
    db = session()
    try:
        viewer = _viewer(db, request, required=True)
        viewer.latitude = body.latitude
        viewer.longitude = body.longitude
        db.commit()
        return {"latitude": viewer.latitude, "longitude": viewer.longitude}
    finally:
        db.close()


@router.websocket("/ws/parties/{party_id}")
async def party_socket(websocket: WebSocket, party_id: int):
    await websocket.accept()
    # Live chat pushes are members-only, like the chat endpoints.
    # Auth is the session cookie, or a first {type:"auth", token} message — never a ?token= query.
    viewer = await _socket_viewer(websocket)
    db = session()
    try:
        party = db.get(Party, party_id)
        allowed = party is not None and party_member(db, party, viewer) is not None
    finally:
        db.close()
    if not allowed:
        await websocket.close(code=4403)
        return
    hub.add(party_id, websocket)
    try:
        while True:
            incoming = await websocket.receive_json()
            if incoming.get("type") != "chat":
                continue
            token = incoming.get("token")
            db = session()
            try:
                frame_viewer = viewer
                if token:
                    websocket.scope.setdefault("headers", [])
                    frame_viewer = resolve_user(db, _fake_request(websocket, token), required=False)
                elif frame_viewer is None:
                    # Cookie-authenticated sockets still resolve on each frame.
                    frame_viewer = resolve_user(db, _fake_request(websocket, None), required=False)
                party = db.get(Party, party_id)
                if frame_viewer is None or party is None:
                    await websocket.send_json({"type": "error", "detail": "Sign in to talk."})
                    continue
                try:
                    _send_chat(db, party, frame_viewer, str(incoming.get("body") or ""))
                except HTTPException as exc:
                    detail = exc.detail if isinstance(exc.detail, str) else "Could not send."
                    await websocket.send_json({"type": "error", "detail": detail})
            finally:
                db.close()
    except WebSocketDisconnect:
        hub.drop(party_id, websocket)
    except Exception:
        hub.drop(party_id, websocket)


def _fake_request(websocket: WebSocket, token: str | None) -> Request:
    return Request(scope={"type": "http", "http_version": "1.1", "method": "GET", "path": "/", "query_string": b"",
                          "headers": _headers(websocket, token), "scheme": "http",
                          "server": ("localhost", 80), "client": ("127.0.0.1", 0)})


async def _socket_viewer(websocket: WebSocket):
    """Identify the caller from the st_session cookie, or from the first auth frame."""
    db = session()
    try:
        viewer = resolve_user(db, _fake_request(websocket, None), required=False)
        if viewer is not None:
            return viewer
    finally:
        db.close()
    try:
        incoming = await asyncio.wait_for(websocket.receive_json(), timeout=5)
    except Exception:
        return None
    if incoming.get("type") != "auth":
        return None
    token = incoming.get("token")
    if not isinstance(token, str) or not token:
        return None
    db = session()
    try:
        return resolve_user(db, _fake_request(websocket, token), required=False)
    finally:
        db.close()


def _headers(websocket: WebSocket, token: str | None) -> list[tuple[bytes, bytes]]:
    headers = []
    cookie = websocket.cookies.get("st_session")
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
