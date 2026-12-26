"""Onboarding status: ecosystem plus at least one saved rig."""

from __future__ import annotations

from sqlalchemy import select

from .ecosystems import adapter_for, get_ecosystem, labels_for
from .models import Rig, User


def has_rig(db, user_id: int) -> bool:
    return db.scalar(select(Rig.id).where(Rig.user_id == user_id).limit(1)) is not None


def status_for(db, user: User) -> dict:
    eco = get_ecosystem(getattr(user, "ecosystem_id", None))
    rig_saved = has_rig(db, user.id)
    required = eco is None or not rig_saved
    labels = labels_for(eco["id"] if eco else None)
    return {
        "required": required,
        "ecosystem_id": eco["id"] if eco else None,
        "has_rig": rig_saved,
        "ecosystem": eco,
        "adapter": adapter_for(eco["id"] if eco else None),
        "labels": labels,
        "reason": (
            None
            if not required
            else ("ecosystem" if eco is None else "rig")
        ),
    }


def attach_user(db, user: User, payload: dict) -> dict:
    """Add onboarding fields onto a user_public dict or an auth/me payload."""
    status = status_for(db, user)
    if "user" in payload and isinstance(payload["user"], dict):
        payload["user"]["ecosystem_id"] = status["ecosystem_id"]
        payload["user"]["onboarding_required"] = status["required"]
        payload["onboarding"] = status
        return payload
    payload["ecosystem_id"] = status["ecosystem_id"]
    payload["onboarding_required"] = status["required"]
    return payload
