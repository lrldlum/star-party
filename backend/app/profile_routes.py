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


class AsiairPathsPut(BaseModel):
    light: dict | None = None
    dark: dict | None = None
    flat: dict | None = None
    bias: dict | None = None


@router.get("/api/me/asiair-paths")
def get_asiair_paths(request: Request):
    """ASIAIR storage + folder per frame type for the signed-in account (null slot = ASIAIR default)."""
    from . import asiair_paths

    db = session()
    try:
        user = resolve_user(db, request, required=True)
        return asiair_paths.view(asiair_paths.loads(user.asiair_paths))
    finally:
        db.close()


@router.put("/api/me/asiair-paths")
def put_asiair_paths(body: AsiairPathsPut, request: Request):
    """Partial update: only the frame types in the body change. {"dark": null} goes back to the default."""
    from . import asiair_paths

    db = session()
    try:
        user = resolve_user(db, request, required=True)
        update = {k: getattr(body, k) for k in body.model_fields_set}
        try:
            merged = asiair_paths.normalize(update, asiair_paths.loads(user.asiair_paths))
        except asiair_paths.PathsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        user.asiair_paths = asiair_paths.dumps(merged)
        email = user.email
        db.commit()
    finally:
        db.close()
    asiair_paths.notify(email, merged)
    return asiair_paths.view(merged)
