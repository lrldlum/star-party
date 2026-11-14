"""HTTP and websocket routes for Star Party."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from .db import session
from .models import Nomination, Party, PartyMessage, PartyMute, PartyReport, User, Vote
from .party_hub import hub
from .party_logic import (
    allow_chat,
    close_voting,
    end_party,
    ensure_party,
    is_muted,
    leaderboard,
    maybe_close_voting,
    message_payload,
    open_party,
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
    body: str = Field(min_length=1, max_length=500)


class LeaveBody(BaseModel):
    remove_subs: bool = False  # default: subs stay in the shared stack


class LocationBody(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


def _viewer(db, request: Request, required: bool = False) -> User | None:
    return resolve_user(db, request, required=required)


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
        messages = db.scalars(
            select(PartyMessage).where(PartyMessage.party_id == party.id).order_by(PartyMessage.id)
        ).all()
        return {
            "party": party_payload(db, party, viewer),
            "leaderboard": leaderboard(db, party),
            "messages": [message_payload(db, message) for message in messages if message.deleted_at is None or True],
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
def list_messages(party_id: int):
    db = session()
    try:
        party = _party_or_404(db, party_id)
        rows = db.scalars(select(PartyMessage).where(PartyMessage.party_id == party.id).order_by(PartyMessage.id)).all()
        return {"messages": [message_payload(db, row) for row in rows]}
    finally:
        db.close()


def _send_chat(db, party: Party, viewer: User, body: str) -> dict:
    if party.status == "closed":
        raise HTTPException(status_code=400, detail="This party is in the archive. Chat is closed.")
    if party.status != "live":
        raise HTTPException(status_code=400, detail="Chat opens when voting closes.")
    if is_muted(db, party.id, viewer.id):
        raise HTTPException(status_code=403, detail="The host muted you for this party.")
    text = body.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Write a message first.")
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
    hub.add(party_id, websocket)
    try:
        while True:
            incoming = await websocket.receive_json()
            if incoming.get("type") != "chat":
                continue
            token = incoming.get("token")
            db = session()
            try:
                if token:
                    websocket.scope.setdefault("headers", [])
                # Resolve from the cookie or the token carried in the frame.
                fake = Request(scope={"type": "http", "http_version": "1.1", "method": "GET", "path": "/", "query_string": b"", "headers": _headers(websocket, token), "scheme": "http", "server": ("localhost", 80), "client": ("127.0.0.1", 0)})
                viewer = resolve_user(db, fake, required=False)
                party = db.get(Party, party_id)
                if viewer is None or party is None:
                    await websocket.send_json({"type": "error", "detail": "Sign in to talk."})
                    continue
                try:
                    _send_chat(db, party, viewer, str(incoming.get("body") or ""))
                except HTTPException as exc:
                    detail = exc.detail if isinstance(exc.detail, str) else "Could not send."
                    await websocket.send_json({"type": "error", "detail": detail})
            finally:
                db.close()
    except WebSocketDisconnect:
        hub.drop(party_id, websocket)
    except Exception:
        hub.drop(party_id, websocket)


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
