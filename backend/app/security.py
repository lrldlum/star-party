from __future__ import annotations

import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Device, User

TOKEN_DAYS = 30


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def user_token(user_id: int) -> str:
    payload = {
        "uid": user_id,
        "typ": "user",
        "exp": datetime.now(timezone.utc) + timedelta(days=TOKEN_DAYS),
    }
    return jwt.encode(payload, get_settings().jwt_secret, algorithm="HS256")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_device_token() -> str:
    return secrets.token_urlsafe(32)


def read_bearer(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.cookies.get("st_session")


def resolve_user(db: Session, request: Request, required: bool = True, *, grace: bool = False) -> User | None:
    """Resolve a bearer token.

    ``grace`` is only for the party page, so Undo can keep a guest on screen.
    Uploads pass the default and a revoked device token is refused at once.
    The host invite helpers are imported only in host mode, because the cloud
    image does not ship the ``host`` package.
    """
    token = read_bearer(request)
    if not token:
        if required:
            raise HTTPException(status_code=401, detail="Sign in first.")
        return None
    try:
        payload = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        payload = None
    if payload and payload.get("typ") == "user":
        user = db.get(User, int(payload["uid"]))
        if user:
            return user
    device = db.scalar(select(Device).where(Device.token_hash == hash_token(token)))
    if device:
        now = datetime.now(timezone.utc)
        in_undo = False
        if os.environ.get("HOST_MODE") == "1" and getattr(device, "invite_id", None):
            from .models import Invite
            from host.core.invites import INVITE_OFF, clock_from_env, revoke_grace
            now = clock_from_env()
            invite = db.get(Invite, device.invite_id)
            revoked = getattr(invite, "revoked_at", None) if invite is not None else None
            if revoked is not None:
                if revoked.tzinfo is None:
                    revoked = revoked.replace(tzinfo=timezone.utc)
                # Uploads stop the moment the invite is revoked. The page may
                # keep showing the guest until the undo window ends.
                ended = (not grace) or now >= revoked + revoke_grace()
                if not ended:
                    # An upload during Undo stamps expires_at into the past. Ignore
                    # that stamp until the window ends. restore() clears it.
                    in_undo = True
                if ended:
                    cutoff = now - timedelta(seconds=1)
                    current = getattr(device, "expires_at", None)
                    if current is not None and current.tzinfo is None:
                        current = current.replace(tzinfo=timezone.utc)
                    if current is None or current > cutoff:
                        device.expires_at = cutoff
                        db.commit()
                    if required:
                        raise HTTPException(status_code=401, detail=INVITE_OFF)
                    return None
        expires = None if in_undo else getattr(device, "expires_at", None)
        if expires is not None:
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if expires <= now:
                if required:
                    raise HTTPException(status_code=401, detail="Sign in first.")
                return None
        device.last_seen = now
        user = db.get(User, device.user_id)
        if user:
            return user
    if required:
        raise HTTPException(status_code=401, detail="Sign in first.")
    return None
