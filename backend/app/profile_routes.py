"""Profile PATCH for the Bortle fields. GET /api/me already returns them via user_public."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .bortle import BortleError, apply_bortle_update
from .db import session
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
