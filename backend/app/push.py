"""Expo push delivery with a replaceable transport so tests never leave the process."""

from __future__ import annotations

import logging
from typing import Callable

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Notification, PushDispatch, PushToken, User, utcnow

log = logging.getLogger("stacktogether")

EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"

PushTransport = Callable[[list[dict]], None]
_transport: PushTransport | None = None

PREF_FOR_KIND = {
    "join_request": "notify_join_requests",
    "party_reminder": "notify_party_reminders",
    "stalled_rig": "notify_stalled_rigs",
}


def set_push_transport(transport: PushTransport | None) -> None:
    """Tests inject a list collector. None restores the Expo HTTP sender."""
    global _transport
    _transport = transport


def _http_transport(messages: list[dict]) -> None:
    httpx.post(EXPO_PUSH_URL, json=messages, timeout=8.0)


def send_expo_push(messages: list[dict]) -> None:
    if not messages:
        return
    transport = _transport or _http_transport
    try:
        transport(messages)
    except Exception:
        log.info("expo push skipped (%s messages)", len(messages))


def pref_enabled(user: User | None, kind: str) -> bool:
    if user is None:
        return False
    field = PREF_FOR_KIND.get(kind)
    if field is None:
        return True
    value = getattr(user, field, True)
    return True if value is None else bool(value)


def notification_prefs(user: User) -> dict:
    return {
        "join_requests": pref_enabled(user, "join_request"),
        "party_reminders": pref_enabled(user, "party_reminder"),
        "stalled_rigs": pref_enabled(user, "stalled_rig"),
    }


def apply_notification_prefs(user: User, fields: dict) -> None:
    mapping = {
        "join_requests": "notify_join_requests",
        "party_reminders": "notify_party_reminders",
        "stalled_rigs": "notify_stalled_rigs",
    }
    for key, column in mapping.items():
        if key in fields and fields[key] is not None:
            setattr(user, column, bool(fields[key]))


def already_sent(db: Session, user_id: int, kind: str, dedupe_key: str) -> bool:
    return db.scalar(select(PushDispatch.id).where(
        PushDispatch.user_id == user_id,
        PushDispatch.kind == kind,
        PushDispatch.dedupe_key == dedupe_key,
    )) is not None


def notify_user(
    db: Session,
    user_id: int,
    *,
    title: str,
    body: str,
    data: dict | None = None,
    kind: str,
    dedupe_key: str | None = None,
    target_id: int | None = None,
) -> bool:
    """Write an in-app notice and send Expo pushes when the matching preference is on.

    Returns True when a notice was recorded. A duplicate dedupe key is a no-op.
    """
    user = db.get(User, user_id)
    if not pref_enabled(user, kind):
        return False
    if dedupe_key and already_sent(db, user_id, kind, dedupe_key):
        return False
    db.add(Notification(user_id=user_id, target_id=target_id, title=title[:160], body=body[:400]))
    if dedupe_key:
        db.add(PushDispatch(user_id=user_id, kind=kind, dedupe_key=dedupe_key[:160], created_at=utcnow()))
    messages = []
    for token in db.scalars(select(PushToken).where(PushToken.user_id == user_id)).all():
        messages.append({
            "to": token.token,
            "title": title,
            "body": body,
            "data": data or {},
            "sound": "default",
        })
    db.flush()
    send_expo_push(messages)
    return True
