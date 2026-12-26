"""Profile PATCH for the Bortle fields. GET /api/me already returns them via user_public.

Lifetime points and the public member card live here too: GET /api/me/lifetime and
GET /api/users/{id}/profile.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .bortle import BortleError, apply_bortle_update
from .db import session
from .lifetime import lifetime_stats, public_profile
from .models import User
from .security import resolve_user
from .serialize import user_public

router = APIRouter(tags=["profile"])


class ProfilePatch(BaseModel):
    latitude: float | None = None
    longitude: float | None = None
    bortle: int | None = None
    bortle_source: str | None = None
    sqm: float | None = None


@router.patch("/api/me")
def patch_me(body: ProfilePatch, request: Request):
    db = session()
    try:
        user = resolve_user(db, request, required=True)
        try:
            apply_bortle_update(
                user,
                fields=set(body.model_fields_set),
                latitude=body.latitude,
                longitude=body.longitude,
                bortle=body.bortle,
                bortle_source=body.bortle_source,
                sqm=body.sqm,
            )
        except BortleError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        db.commit()
        db.refresh(user)
        return {"user": user_public(user)}
    finally:
        db.close()


@router.get("/api/me/lifetime")
def my_lifetime(request: Request):
    """Lifetime points, star quality, integration, frames, and parties for the signed-in member."""
    db = session()
    try:
        user = resolve_user(db, request, required=True)
        return lifetime_stats(db, user.id)
    finally:
        db.close()


@router.get("/api/users/{user_id}/profile")
def user_profile(user_id: int, request: Request):
    """Public member profile: display name, rig avatar, and lifetime stats. No email or coordinates."""
    db = session()
    try:
        resolve_user(db, request, required=True)
        user = db.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="No such member.")
        return public_profile(db, user)
    finally:
        db.close()
