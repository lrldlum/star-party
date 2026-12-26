"""Admin-only cleanup: delete a (test) account, delete an engine stack. Not open to normal users.

Allowed when either
  * the caller's token belongs to an email in ADMIN_EMAILS (comma-separated env list), or
  * ADMIN_LOCAL=1 (off by default) and the request comes from loopback on the box itself, with none of
    the headers Cloudflare adds to every tunnelled request. Private, RFC1918, and Docker-bridge
    addresses are never treated as admin.
Account delete also requires ?confirm_email= to match the account exactly, refuses admins and party hosts,
and by default only @example.com accounts (pass allow_real=1 to override).
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import delete, select, update

from .db import session
from .security import resolve_user

router = APIRouter()


def _admin_emails() -> set[str]:
    return {e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()}


def require_admin(request: Request) -> str:
    """Returns who is acting ('local' or the admin email); raises 403 otherwise."""
    if request.headers.get("authorization"):
        db = session()
        try:
            user = resolve_user(db, request, required=False)
        finally:
            db.close()
        if user and user.email.lower() in _admin_emails():
            return user.email
    if os.environ.get("ADMIN_LOCAL", "0") == "1":
        from .diag_routes import _box_only

        try:
            _box_only(request)
            return "local"
        except HTTPException:
            pass
    raise HTTPException(403, "admin only")


@router.delete("/api/admin/users/{user_id}")
def delete_user(user_id: int, request: Request, confirm_email: str = "", allow_real: int = 0):
    actor = require_admin(request)
    from .models import (Device, Follow, Nomination, Notification, PairCode, Party, PartyMember, PartyMessage, PartyMute,
                         PartyReport, PartyRsvp, PushDispatch, PushToken, Rig, Sub, Upload, User, Vote)
    from .storage import delete_key

    db = session()
    try:
        user = db.get(User, user_id)
        if user is None:
            raise HTTPException(404, "no such user")
        if not confirm_email or confirm_email.strip().lower() != user.email.lower():
            raise HTTPException(409, "confirm_email must match the account's email exactly")
        if user.email.lower() in _admin_emails():
            raise HTTPException(409, "refusing to delete an admin")
        if not allow_real and not user.email.lower().endswith("@example.com"):
            raise HTTPException(409, "only @example.com test accounts unless allow_real=1")
        if db.scalar(select(Party.id).where(Party.host_user_id == user_id).limit(1)) is not None:
            raise HTTPException(409, "this account hosts a party; refusing")
        objects = []
        for sub in db.scalars(select(Sub).where(Sub.user_id == user_id)).all():
            objects += [k for k in (sub.object_key, getattr(sub, "thumb_key", None)) if k]
        removed_objects = 0
        for key in objects:
            try:
                delete_key(key)
                removed_objects += 1
            except Exception:
                pass
        # Rig photos (avatars): every object under rig_photos/{user}/, then the rows go with the rigs below.
        from . import rig_photos as RP
        for rig in db.scalars(select(Rig).where(Rig.user_id == user_id)).all():
            RP.delete(rig.photo_key)
        try:
            removed_objects += RP.STORE.delete_prefix(f"rig_photos/{int(user_id)}/")
        except Exception:
            pass
        counts = {}
        for model in (Sub, Upload, Device, PairCode, Follow, PushToken, PushDispatch, PartyRsvp, Vote, PartyMute, PartyReport, Notification,
                      PartyMember, Rig):

            counts[model.__tablename__] = db.execute(delete(model).where(model.user_id == user_id)).rowcount
        for model in (PartyMessage, Nomination):  # keep the room history readable, unattributed
            counts[f"{model.__tablename__}_unlinked"] = db.execute(update(model).where(model.user_id == user_id).values(user_id=None)).rowcount
        email = user.email
        db.delete(user)
        db.commit()
        return {"deleted_user": user_id, "email": email, "rows": counts, "objects": removed_objects, "by": actor}
    finally:
        db.close()


@router.delete("/api/admin/stacks/{stack_id}")
def delete_stack(stack_id: str, request: Request, refuse_party: int = 1):
    actor = require_admin(request)
    from .engine_routes import _ID, stacks_root
    from .engine.session import StackSession

    if not _ID.match(stack_id):
        raise HTTPException(404, "no such stack")
    root = stacks_root() / stack_id
    if not root.exists():
        raise HTTPException(404, "no such stack")
    try:
        party_id = StackSession(root).m.get("party_id")
    except Exception:
        party_id = None
    if party_id is not None and refuse_party:
        raise HTTPException(409, f"stack belongs to party {party_id}; refusing (refuse_party=0 to override)")
    files = sum(1 for p in root.rglob("*") if p.is_file())
    nbytes = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    stopped = _stop_and_remove(stack_id, root)
    removed_objects = 0
    try:  # any object-store copies keyed by this stack id
        from .config import get_settings
        from .storage import client

        bucket = get_settings().s3_bucket
        for prefix in (f"stacks/{stack_id}/", f"engine/{stack_id}/", f"{stack_id}/"):
            resp = client().list_objects_v2(Bucket=bucket, Prefix=prefix)
            for o in resp.get("Contents", []) or []:
                client().delete_object(Bucket=bucket, Key=o["Key"])
                removed_objects += 1
    except Exception:
        pass
    return {"deleted_stack": stack_id, "files": files, "bytes": nbytes, "objects": removed_objects, "by": actor,
            "stopped": stopped}


STOP_LOCK_TIMEOUT_S = float(os.environ.get("ADMIN_STOP_LOCK_TIMEOUT_S", "60"))


def _stop_and_remove(stack_id: str, root: Path) -> dict:
    """QA mem-fixes P3-6: stop the stack's background jobs first (they give way at their next strip), then take the
    stack lock (bounded wait) and remove the directory, so a delete no longer blocks behind a whole recalibration."""
    from .engine_routes import _lock, stop_stack

    t0 = time.monotonic()
    cancelled = stop_stack(stack_id)
    lk = _lock(stack_id)
    got = lk.acquire(timeout=STOP_LOCK_TIMEOUT_S)
    try:
        shutil.rmtree(root, ignore_errors=not got)  # if a job still held it, remove what we can (it is stopping)
    finally:
        if got:
            lk.release()
    return {"stack": stack_id, "cancelled": cancelled, "lock_wait_s": round(time.monotonic() - t0, 2),
            "lock_timeout": not got}


PROTECTED_PARTIES = {int(x) for x in os.environ.get("ADMIN_PROTECTED_PARTIES", "3").split(",") if x.strip().isdigit()}


@router.delete("/api/admin/parties/{party_id}")
def delete_party(party_id: int, request: Request, confirm_host_email: str = ""):
    """Delete a TEST party: its rows (members, chat, votes, nominations, mutes, reports) and its engine stack(s).

    Refused for protected parties (ADMIN_PROTECTED_PARTIES, default "3"), unless confirm_host_email matches the
    host exactly, and unless the host and every member are @example.com test accounts (so a real person's party,
    or a party a real person joined, can never be removed this way). The host account itself is kept; delete it
    afterwards with DELETE /api/admin/users/{id}.
    """
    actor = require_admin(request)
    from .engine_routes import stacks_root
    from .engine.session import StackSession
    from .models import FramingLock, Nomination, Party, PartyMember, PartyMessage, PartyMute, PartyReport, User, Vote, VoteVeto

    if party_id in PROTECTED_PARTIES:
        raise HTTPException(409, f"party {party_id} is protected; refusing")
    db = session()
    try:
        party = db.get(Party, party_id)
        if party is None:
            raise HTTPException(404, "no such party")
        host = db.get(User, party.host_user_id)
        host_email = (host.email if host else "").lower()
        if not confirm_host_email or confirm_host_email.strip().lower() != host_email:
            raise HTTPException(409, "confirm_host_email must match the party host's email exactly")
        member_ids = set(db.scalars(select(PartyMember.user_id).where(PartyMember.party_id == party_id)).all())
        member_ids.add(party.host_user_id)
        emails = [e.lower() for e in db.scalars(select(User.email).where(User.id.in_(member_ids))).all()]
        real = [e for e in emails if not e.endswith("@example.com")]
        if real or not host_email.endswith("@example.com"):
            raise HTTPException(409, "party has a non-test (non-@example.com) host or member; refusing")
        counts = {}
        # Phase 2 tables reference parties/nominations: clear them first or the party delete fails on the foreign key.
        for model in (VoteVeto, FramingLock):
            counts[model.__tablename__] = db.execute(delete(model).where(model.party_id == party_id)).rowcount
        for model in (PartyReport, PartyMute, Vote, PartyMessage, Nomination, PartyMember):
            counts[model.__tablename__] = db.execute(delete(model).where(model.party_id == party_id)).rowcount
        db.delete(party)
        db.commit()
    finally:
        db.close()
    stacks, files, nbytes, stopped = [], 0, 0, []
    root = stacks_root()
    for d in (root.glob("*") if root.exists() else []):
        try:
            if not (d / "manifest.json").exists() or StackSession(d).m.get("party_id") != party_id:
                continue
        except Exception:
            continue
        files += sum(1 for p in d.rglob("*") if p.is_file())
        nbytes += sum(p.stat().st_size for p in d.rglob("*") if p.is_file())
        stopped.append(_stop_and_remove(d.name, d))
        stacks.append(d.name)
    return {"deleted_party": party_id, "host_email": host_email, "rows": counts, "stacks": stacks, "files": files,
            "bytes": nbytes, "by": actor, "stopped": stopped}


@router.post("/api/admin/parties/{party_id}/state")
def set_state(party_id: int, request: Request, state: str = "ended"):
    """Reversible hide (Nov 22 2026): state=ended takes a party off every list, nothing is deleted and no chat
    message is posted; state=active brings it back."""
    actor = require_admin(request)
    from .models import Party
    from .party_logic import party_state, set_party_state

    db = session()
    try:
        party = db.get(Party, party_id)
        if party is None:
            raise HTTPException(404, "no such party")
        try:
            set_party_state(db, party, state)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"party_id": party.id, "state": party_state(party), "status": party.status, "by": actor}
    finally:
        db.close()
