"""Live image pins: short notes dropped on the party stack.

Coordinates are normalized image fractions in [0, 1]. Notes are stored as plain
text (markup stripped) and never include emails or tokens. Spectators can read
pins and cannot create or delete them.
"""

from __future__ import annotations

import html
import math
import re
import threading
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Party, PartyPin, User, utcnow
from .party_access import effective_role
from .party_logic import party_member

NOTE_MAX = 140
PIN_LIMIT = 80
RATE_LIMIT = 4
RATE_WINDOW_SEC = 20
TTL_MAX_S = 24 * 3600
COLORS = frozenset({"cyan", "amber", "rose", "violet", "lime"})
ICONS = frozenset({"pin", "star", "flag", "eye"})
HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
_SCRIPT = re.compile(r"(?is)<(script|style)[^>]*>.*?</\1>")
_TAG = re.compile(r"<[^>]*>")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

_recent: dict[int, list[float]] = {}
_lock = threading.Lock()

READ_ONLY = "Spectators can watch pins. They cannot drop or delete them."
MEMBERS_ONLY = "Join the party to see its pins."
NOTE_NEEDED = "Write a short note for this pin."
NOTE_LONG = f"Keep pin notes under {NOTE_MAX} characters."
BAD_COORDS = "Pin coordinates must be numbers between 0 and 1."
TOO_MANY = f"This party already has {PIN_LIMIT} pins. Delete one before dropping another."
RATE_DETAIL = "Slow down a little. Four pins every twenty seconds."
CLOSED = "This party is over. Pins stay readable, and new ones are closed."
NOT_FOUND = "No such pin."
FORBIDDEN_DELETE = "You can delete your own pins. The host or a co-host can delete any pin."


def reset_pin_rate() -> None:
    with _lock:
        _recent.clear()


def allow_pin(user_id: int, now: float | None = None) -> bool:
    stamp = now if now is not None else datetime.now(timezone.utc).timestamp()
    with _lock:
        bucket = _recent.setdefault(user_id, [])
        bucket[:] = [item for item in bucket if stamp - item < RATE_WINDOW_SEC]
        if len(bucket) >= RATE_LIMIT:
            return False
        bucket.append(stamp)
        return True


def sanitize_note(raw: str | None) -> str:
    text = html.unescape(str(raw or ""))
    text = _SCRIPT.sub("", text)
    text = _TAG.sub("", text)
    text = text.replace("<", "").replace(">", "")
    text = _CTRL.sub("", text)
    text = " ".join(text.split())
    return text[:NOTE_MAX]


def parse_coord(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=BAD_COORDS) from None
    if not math.isfinite(number) or number < 0.0 or number > 1.0:
        raise HTTPException(status_code=400, detail=BAD_COORDS)
    return number


def parse_color(value) -> str | None:
    if value is None or value == "":
        return None
    text = str(value).strip()
    if text.lower() in COLORS:
        return text.lower()
    if HEX_COLOR.match(text):
        return text.lower()
    raise HTTPException(status_code=400, detail="Pin color is cyan, amber, rose, violet, lime, or #RRGGBB.")


def parse_icon(value) -> str | None:
    if value is None or value == "":
        return None
    text = str(value).strip().lower()
    if text in ICONS:
        return text
    raise HTTPException(status_code=400, detail="Pin icon is pin, star, flag, or eye.")


def parse_ttl(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        ttl = int(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Pin TTL must be a whole number of seconds.") from None
    if ttl < 0 or ttl > TTL_MAX_S:
        raise HTTPException(status_code=400, detail=f"Pin TTL is 0 to {TTL_MAX_S} seconds.")
    return ttl or None


def _aware(stamp: datetime | None) -> datetime | None:
    if stamp is None:
        return None
    if stamp.tzinfo is None:
        return stamp.replace(tzinfo=timezone.utc)
    return stamp


def is_expired(pin: PartyPin, now: datetime | None = None) -> bool:
    if pin.deleted_at is not None:
        return True
    if pin.pinned or not pin.ttl_s:
        return False
    created = _aware(pin.created_at)
    if created is None:
        return False
    clock = now or utcnow()
    return created + timedelta(seconds=int(pin.ttl_s)) <= clock


def pin_payload(pin: PartyPin, *, public: bool = False, viewer_id: int | None = None, can_moderate: bool = False) -> dict:
    created = _aware(pin.created_at)
    payload = {
        "id": pin.id,
        "party_id": pin.party_id,
        "x": float(pin.x),
        "y": float(pin.y),
        "note": pin.note,
        "author": pin.author,
        "color": pin.color,
        "icon": pin.icon or "pin",
        "pinned": bool(pin.pinned),
        "ttl_s": pin.ttl_s,
        "created_at": created.isoformat() if created else None,
    }
    if public:
        return payload
    payload["user_id"] = pin.user_id
    payload["mine"] = viewer_id is not None and pin.user_id == viewer_id
    payload["can_delete"] = bool(can_moderate or (viewer_id is not None and pin.user_id == viewer_id))
    return payload


def active_pins(db: Session, party_id: int) -> list[PartyPin]:
    rows = db.scalars(
        select(PartyPin).where(PartyPin.party_id == party_id, PartyPin.deleted_at.is_(None)).order_by(PartyPin.id)
    ).all()
    now = utcnow()
    live = []
    dirty = False
    for pin in rows:
        if is_expired(pin, now):
            pin.deleted_at = now
            dirty = True
            continue
        live.append(pin)
    if dirty:
        db.commit()
    return live


def list_pins(db: Session, party: Party, *, public: bool = False, viewer: User | None = None, member=None) -> dict:
    can_moderate = False
    viewer_id = None
    if not public and viewer is not None:
        viewer_id = viewer.id
        role = effective_role(party, member, viewer.id)
        can_moderate = role in {"host", "co-host"}
    pins = [pin_payload(pin, public=public, viewer_id=viewer_id, can_moderate=can_moderate) for pin in active_pins(db, party.id)]
    return {"pins": pins, "read_only": public or (member is not None and effective_role(party, member, getattr(viewer, "id", None)) == "spectator")}


def require_member(db: Session, party: Party, viewer: User | None):
    member = party_member(db, party, viewer)
    if member is None:
        raise HTTPException(status_code=403, detail=MEMBERS_ONLY)
    return member


def can_drop(party: Party, member, viewer: User) -> bool:
    return effective_role(party, member, viewer.id) != "spectator"


def create_pin(db: Session, party: Party, viewer: User, body: dict) -> dict:
    if party.status == "closed":
        raise HTTPException(status_code=409, detail=CLOSED)
    member = require_member(db, party, viewer)
    if not can_drop(party, member, viewer):
        raise HTTPException(status_code=403, detail=READ_ONLY)
    raw_note = str(body.get("note") or "")
    collapsed = " ".join(raw_note.split())
    if len(collapsed) > NOTE_MAX and "<" not in raw_note and ">" not in raw_note:
        raise HTTPException(status_code=400, detail=NOTE_LONG)
    note = sanitize_note(raw_note)
    if not note:
        raise HTTPException(status_code=400, detail=NOTE_NEEDED)
    if len(note) > NOTE_MAX:
        raise HTTPException(status_code=400, detail=NOTE_LONG)
    x = parse_coord(body.get("x"))
    y = parse_coord(body.get("y"))
    color = parse_color(body.get("color"))
    icon = parse_icon(body.get("icon"))
    ttl_s = parse_ttl(body.get("ttl_s"))
    pinned = bool(body.get("pinned"))
    live = active_pins(db, party.id)
    if len(live) >= PIN_LIMIT:
        raise HTTPException(status_code=409, detail=TOO_MANY)
    if not allow_pin(viewer.id):
        raise HTTPException(status_code=429, detail=RATE_DETAIL)
    pin = PartyPin(
        party_id=party.id,
        user_id=viewer.id,
        x=x,
        y=y,
        note=note,
        author=(viewer.display_name or "Member")[:80],
        color=color,
        icon=icon,
        pinned=pinned,
        ttl_s=None if pinned else ttl_s,
    )
    db.add(pin)
    db.commit()
    db.refresh(pin)
    role = effective_role(party, member, viewer.id)
    return pin_payload(pin, viewer_id=viewer.id, can_moderate=role in {"host", "co-host"})


def delete_pin(db: Session, party: Party, viewer: User, pin_id: int) -> dict:
    member = require_member(db, party, viewer)
    if not can_drop(party, member, viewer):
        raise HTTPException(status_code=403, detail=READ_ONLY)
    pin = db.get(PartyPin, pin_id)
    if pin is None or pin.party_id != party.id or pin.deleted_at is not None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    role = effective_role(party, member, viewer.id)
    if pin.user_id != viewer.id and role not in {"host", "co-host"}:
        raise HTTPException(status_code=403, detail=FORBIDDEN_DELETE)
    pin.deleted_at = utcnow()
    db.commit()
    return {"ok": True, "id": pin.id, "party_id": party.id}


def public_pins(db: Session, party: Party) -> list[dict]:
    return [pin_payload(pin, public=True) for pin in active_pins(db, party.id)]


