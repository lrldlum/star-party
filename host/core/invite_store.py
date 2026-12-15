"""Persist invites and guest device tokens in the host sqlite database.

The engine resolves ``Authorization: Bearer <device token>`` from the ``devices``
table. An in-memory copy is not enough: a guest upload after redeem, and the
same token after a restart, must see the rows written here.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    from app.utc_time import as_utc

    moment = as_utc(value)
    return None if moment is None else moment.astimezone(timezone.utc)


class SqliteInviteStore:
    def migrate_null_guest_expiry(self, session_days: int = 7) -> int:
        """Guest rows with no expiry are not forever. Give them a finite session."""
        from sqlalchemy import select

        from app.db import session
        from app.models import Device

        days = max(1, int(session_days))
        expiry = datetime.now(timezone.utc) + timedelta(days=days)
        db = session()
        try:
            rows = db.scalars(
                select(Device).where(Device.invite_id.is_not(None), Device.expires_at.is_(None))
            ).all()
            for device in rows:
                device.expires_at = expiry
            if rows:
                db.commit()
            return len(rows)
        finally:
            db.close()

    def load(self, *, session_days: int = 7) -> tuple[list[dict], list[dict]]:
        from sqlalchemy import select

        from app.db import session
        from app.models import Device, Invite

        self.migrate_null_guest_expiry(session_days)
        db = session()
        try:
            invites = []
            for row in db.scalars(select(Invite).order_by(Invite.created_at)).all():
                invites.append({
                    "id": row.id,
                    "token_hash": row.token_hash,
                    "label": row.label,
                    "party_id": row.party_id,
                    "created_at": _aware(row.created_at),
                    "expires_at": _aware(row.expires_at),
                    "max_uses": row.max_uses,
                    "uses": row.uses,
                    "revoked_at": _aware(row.revoked_at),
                })
            devices = []
            for row in db.scalars(select(Device).where(Device.invite_id.is_not(None))).all():
                devices.append({
                    "token_hash": row.token_hash,
                    "invite_id": row.invite_id,
                    "expires_at": _aware(row.expires_at),
                    "display_name": row.name,
                    "user_id": row.user_id,
                    "revoked": False,
                })
            return invites, devices
        finally:
            db.close()

    def insert_invite(self, row: dict) -> None:
        from app.db import session
        from app.models import Invite

        db = session()
        try:
            db.add(Invite(
                id=row["id"],
                token_hash=row["token_hash"],
                label=row["label"],
                party_id=row["party_id"],
                created_at=row["created_at"],
                expires_at=row["expires_at"],
                max_uses=row["max_uses"],
                uses=row["uses"],
                revoked_at=row["revoked_at"],
            ))
            db.commit()
        finally:
            db.close()

    def record_redeem(self, invite_id: str, device_name: str, token_hash: str, expires_at: datetime, stack_id: str) -> tuple[int, int]:
        """Write the guest user and device token. Return ``(user_id, uses)``."""
        from sqlalchemy import select

        from app.db import session
        from app.engine.session import StackSession
        from app.engine_routes import stacks_root
        from app.models import Device, Invite, PartyMember, User

        db = session()
        try:
            invite = db.get(Invite, invite_id)
            if invite is None:
                raise RuntimeError("invite disappeared before redeem")
            invite.uses = int(invite.uses or 0) + 1
            user = User(
                email=f"guest-{secrets.token_hex(8)}@localhost",
                password_hash="!",
                display_name=(device_name or "Guest")[:80],
                share_consent=True,
            )
            db.add(user)
            db.flush()
            db.add(Device(
                user_id=user.id,
                name=(device_name or "Guest")[:80],
                token_hash=token_hash,
                expires_at=expires_at,
                invite_id=invite_id,
            ))
            already = db.scalar(select(PartyMember).where(
                PartyMember.party_id == invite.party_id, PartyMember.user_id == user.id,
            ))
            if already is None:
                db.add(PartyMember(party_id=invite.party_id, user_id=user.id))
            db.commit()
            user_id, uses, party_id = user.id, invite.uses, invite.party_id
        finally:
            db.close()
        if not stack_id:
            stack_id = _stack_for_party(party_id)
        if stack_id:
            stack = stacks_root() / str(stack_id)
            if (stack / "manifest.json").is_file():
                StackSession(stack).join(str(user_id), (device_name or "Guest")[:80], host=False)
        return user_id, uses

    def replace_device(self, old_hash: str, new_hash: str, device_name: str) -> None:
        """The same guest redeemed again. Keep their user. Drop the old token."""
        from sqlalchemy import select

        from app.db import session
        from app.models import Device

        db = session()
        try:
            device = db.scalar(select(Device).where(Device.token_hash == old_hash))
            if device is None:
                return
            device.token_hash = new_hash
            if device_name:
                device.name = device_name[:80]
            db.commit()
        finally:
            db.close()

    def revoke_invite(self, invite_id: str, when: datetime) -> None:
        from sqlalchemy import select

        from app.db import session
        from app.models import Device, Invite

        db = session()
        try:
            invite = db.get(Invite, invite_id)
            if invite is None:
                return
            if invite.revoked_at is None:
                invite.revoked_at = when
            db.commit()
        finally:
            db.close()

    def restore_invite(self, invite_id: str, *, drop_devices: bool = False, session_days: int = 7) -> None:
        from datetime import datetime, timedelta, timezone

        from sqlalchemy import select

        from app.db import session
        from app.models import Device, Invite

        db = session()
        try:
            invite = db.get(Invite, invite_id)
            if invite is None:
                return
            devices = db.scalars(select(Device).where(Device.invite_id == invite_id)).all()
            if drop_devices:
                cutoff = datetime.now(timezone.utc) - timedelta(seconds=1)
                for device in devices:
                    device.expires_at = cutoff
            else:
                # Keep the expiry from before the revoke. A legacy NULL is not forever.
                fallback = datetime.now(timezone.utc) + timedelta(days=max(1, int(session_days)))
                for device in devices:
                    if device.expires_at is None:
                        device.expires_at = fallback
            invite.revoked_at = None
            db.commit()
        finally:
            db.close()

    def ensure_party(self, name: str, target: Optional[str]) -> dict:
        """Host user, party row, and engine stack. Reuses an open party."""
        from sqlalchemy import select

        from app.db import session
        from app.engine.session import StackSession
        from app.engine_routes import stacks_root
        from app.models import Party, PartyMember, User

        db = session()
        try:
            existing = db.scalar(select(Party).where(Party.status != "closed").order_by(Party.id.desc()))
            if existing is not None:
                stack_id = _stack_for_party(existing.id)
                count = len(db.scalars(select(PartyMember).where(PartyMember.party_id == existing.id)).all())
                return {
                    "id": existing.id,
                    "name": existing.name or name,
                    "target": existing.target_label,
                    "stack_id": stack_id,
                    "status": "open",
                    "members": count or 1,
                    "subs": 0,
                    "created_at": _epoch(existing.created_at),
                }
            host = db.scalar(select(User).where(User.email == "host@localhost"))
            if host is None:
                host = User(email="host@localhost", password_hash="!", display_name="Host", share_consent=True)
                db.add(host)
                db.flush()
            now = datetime.now(timezone.utc)
            party = Party(
                host_user_id=host.id,
                status="live",
                night_label=(name or "Star Party")[:80],
                vote_closes_at=now + timedelta(hours=12),
                name=(name or "Star Party")[:80],
                target_label=(target or None),
            )
            db.add(party)
            db.flush()
            db.add(PartyMember(party_id=party.id, user_id=host.id))
            db.commit()
            party_id, host_id, host_name = party.id, host.id, host.display_name
            created_at = _epoch(party.created_at)
        finally:
            db.close()
        stack_id = secrets.token_hex(6)
        root = stacks_root() / stack_id
        StackSession.create(root, name=name or "Star Party", session_id=stack_id, party_id=party_id,
                            live={"defer_full_outputs": True})
        StackSession(root).join(str(host_id), host_name, host=True)
        _claim_feed_for_new_party(party_id, host_id)
        return {
            "id": party_id,
            "name": (name or "Star Party")[:80],
            "target": target,
            "stack_id": stack_id,
            "status": "open",
            "members": 1,
            "subs": 0,
            "created_at": created_at,
        }

    def end_party(self, when: datetime) -> None:
        from sqlalchemy import select

        from app.db import session
        from app.models import Device, Invite, Party

        db = session()
        closing: list[int] = []
        try:
            for invite in db.scalars(select(Invite).where(Invite.revoked_at.is_(None))).all():
                invite.revoked_at = when
            for device in db.scalars(select(Device).where(Device.invite_id.is_not(None))).all():
                device.token_hash = _dead_hash()
                device.expires_at = when
            closing = [party.id for party in db.scalars(select(Party).where(Party.status != "closed")).all()]
            from app.party_logic import remember_open_status
            for party in db.scalars(select(Party).where(Party.status != "closed")).all():
                remember_open_status(party)
                party.status = "closed"
                party.closed_at = when
            db.commit()
        finally:
            db.close()
        for party_id in closing:
            try:
                from app.engine.live_accumulator import publish_deferred_masters

                publish_deferred_masters(party_id)
            except Exception:
                pass

    def migrate_open_parties(self) -> int:
        """Parties opened before the live-status change stay usable after an upgrade."""
        from sqlalchemy import select

        from app.db import session
        from app.models import Party

        db = session()
        try:
            rows = list(db.scalars(select(Party).where(Party.status == "open")).all())
            for party in rows:
                party.status = "live"
            if rows:
                db.commit()
            return len(rows)
        finally:
            db.close()

    def latest_open_party(self) -> Optional[dict]:
        from sqlalchemy import select

        from app.db import session
        from app.models import Party, PartyMember

        self.migrate_open_parties()
        db = session()
        try:
            party = db.scalar(select(Party).where(Party.status != "closed").order_by(Party.id.desc()))
            if party is None:
                return None
            count = len(db.scalars(select(PartyMember).where(PartyMember.party_id == party.id)).all())
            stack_id = _stack_for_party(party.id)
            subs = 0
            if stack_id:
                from host.core.ingest import stack_accepted
                subs = stack_accepted(stack_id)
            return _feed_dict(db, party, count, stack_id, subs)
        finally:
            db.close()

    def resolve_feed(self, memory: dict | None):
        """The party the ASIAIR should feed right now, KEEP to leave memory alone, or None to stop.

        Reads the database on every call so a party created or closed in another request is seen
        without restarting the host. A closed selection does not fall through to a newer party.
        """
        from sqlalchemy import select

        from app.db import session
        from app.models import Party
        from app.party_logic import resolve_ingest_party

        db = session()
        try:
            if isinstance(memory, dict) and memory.get("id") is not None:
                try:
                    row = db.get(Party, int(memory["id"]))
                except (TypeError, ValueError):
                    row = None
                if row is None:
                    return KEEP
                host_id = row.host_user_id
            else:
                hosts = list(dict.fromkeys(db.scalars(
                    select(Party.host_user_id).where(Party.status != "closed")).all()))
                if len(hosts) != 1:
                    return KEEP
                host_id = hosts[0]
            party = resolve_ingest_party(db, host_id)
            if party is None:
                return None
            return _feed_dict(db, party)
        finally:
            db.close()


def _claim_feed_for_new_party(party_id: int, host_id: int) -> None:
    """A party the host just started gets the feed when nothing else has it.

    A closed party's selection stays a tombstone until this explicit start.
    An open party that already has the feed is left alone.
    """
    from app.db import session
    from app.models import Party
    from app.party_logic import resolve_ingest_party, set_ingest_party

    db = session()
    try:
        if resolve_ingest_party(db, host_id) is not None:
            return
        party = db.get(Party, party_id)
        if party is None or party.status == "closed":
            return
        set_ingest_party(db, party)
    finally:
        db.close()


KEEP = object()


def _feed_dict(db, party, count: int | None = None, stack_id: str | None = None, subs: int | None = None) -> dict:
    from sqlalchemy import select

    from app.models import PartyMember

    if count is None:
        count = len(db.scalars(select(PartyMember).where(PartyMember.party_id == party.id)).all())
    if stack_id is None:
        stack_id = _stack_for_party(party.id)
    if subs is None:
        subs = 0
        if stack_id:
            from host.core.ingest import stack_accepted
            subs = stack_accepted(stack_id)
    return {
        "id": party.id,
        "name": party.name,
        "target": party.target_label,
        "stack_id": stack_id,
        "status": "open" if party.status != "closed" else "closed",
        "members": count or 1,
        "subs": subs,
        "created_at": _epoch(party.created_at),
    }


def _epoch(value) -> float | None:
    # The database stores naive UTC. A naive .timestamp() would read it as local time.
    from app.utc_time import epoch

    return epoch(value)


def _dead_hash() -> str:
    import hashlib
    return hashlib.sha256(("revoked-" + secrets.token_hex(16)).encode("utf-8")).hexdigest()


def _stack_for_party(party_id: int) -> Optional[str]:
    import json

    from app.engine_routes import stacks_root

    root = stacks_root()
    if not root.is_dir():
        return None
    for child in sorted(root.iterdir()):
        manifest = child / "manifest.json"
        if not manifest.is_file():
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except ValueError:
            continue
        try:
            same = int(data.get("party_id")) == int(party_id)
        except (TypeError, ValueError):
            same = False
        if same:
            return str(data.get("id") or child.name)
    return None


def open_sqlite_invite_store():
    """The sqlite store when this process is a host, else None (in-memory book)."""
    import os

    if os.environ.get("HOST_MODE") != "1":
        return None
    if not os.environ.get("DATABASE_URL", "").startswith("sqlite"):
        return None
    from app.config import get_settings
    get_settings.cache_clear()
    from app.db import init_db
    init_db()
    return SqliteInviteStore()
