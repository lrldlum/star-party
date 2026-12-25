"""Mandatory rig / ecosystem onboarding.

    GET  /api/ecosystems          supported imaging ecosystems and UI labels
    GET  /api/me/onboarding       whether this account still needs setup
    PUT  /api/me/onboarding       save ecosystem and, when needed, the first rig
"""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import rigs as R
from .ecosystems import EcosystemError, list_ecosystems, require_ecosystem
from .models import Rig, utcnow
from .onboarding import status_for
from .rigs_routes import MAX_RIGS, _out
from .security import resolve_user

router = APIRouter(tags=["onboarding"])


class OnboardingBody(BaseModel):
    ecosystem_id: str = Field(min_length=1, max_length=32)
    rig: dict | None = None
    adapter: str | None = None


def _db():
    from .db import session

    return session()


@router.get("/api/ecosystems")
def ecosystems():
    return {"ecosystems": list_ecosystems()}


@router.get("/api/me/onboarding")
def get_onboarding(request: Request):
    db = _db()
    try:
        user = resolve_user(db, request, required=True)
        return status_for(db, user)
    finally:
        db.close()


@router.put("/api/me/onboarding")
def put_onboarding(body: OnboardingBody, request: Request):
    db = _db()
    try:
        user = resolve_user(db, request, required=True)
        try:
            eco = require_ecosystem(body.ecosystem_id)
        except EcosystemError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if body.adapter and body.adapter not in eco["adapters"]:
            raise HTTPException(status_code=422, detail=f"{eco['label']} does not use the {body.adapter} adapter.")
        user.ecosystem_id = eco["id"]
        created = None
        if body.rig:
            try:
                spec = R.validate(body.rig)
            except R.RigError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            rows = list(db.scalars(select(Rig).where(Rig.user_id == user.id).order_by(Rig.id)))
            if rows:
                current = next((row for row in rows if row.is_default), rows[0])
                current.name, current.spec, current.updated_at = spec["name"], json.dumps(spec), utcnow()
                created = current
            else:
                if len(rows) >= MAX_RIGS:
                    raise HTTPException(status_code=409, detail=f"Up to {MAX_RIGS} rigs")
                created = Rig(user_id=user.id, name=spec["name"], spec=json.dumps(spec), is_default=True)
                db.add(created)
        db.commit()
        db.refresh(user)
        status = status_for(db, user)
        if status["required"]:
            raise HTTPException(
                status_code=422,
                detail="Save your imaging ecosystem and rig specs to finish setup.",
            )
        out = dict(status)
        if created is not None:
            db.refresh(created)
            out["rig"] = _out(created)
        return out
    finally:
        db.close()
