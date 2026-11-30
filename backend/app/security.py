from __future__ import annotations

import hashlib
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


def resolve_user(db: Session, request: Request, required: bool = True) -> User | None:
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
        from host.core.invites import clock_from_env
        if getattr(device, "invite_id", None):
            from datetime import timedelta

            from .models import Invite
            from host.core.invites import INVITE_OFF, revoke_grace
            invite = db.get(Invite, device.invite_id)
            revoked = getattr(invite, "revoked_at", None) if invite is not None else None
            if revoked is not None:
                if revoked.tzinfo is None:
                    revoked = revoked.replace(tzinfo=timezone.utc)
                # Same clock as the invite book. A test clock in the past must not
                # look already expired against the wall clock, and the reverse.
                now = clock_from_env()
                if now >= revoked + revoke_grace():
                    # The undo window is over. This device cannot be signed back in.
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
        expires = getattr(device, "expires_at", None)
        if expires is not None:
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if expires <= clock_from_env():
                if required:
                    raise HTTPException(status_code=401, detail="Sign in first.")
                return None
        device.last_seen = clock_from_env()
        user = db.get(User, device.user_id)
        if user:
            return user
    if required:
        raise HTTPException(status_code=401, detail="Sign in first.")
    return None
