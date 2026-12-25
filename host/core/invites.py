"""Invite tokens. DESIGN.md section 3.7.

Stored only as sha256 hex. The plaintext is returned once, from create.
Expired, revoked, exhausted and party-ended redeems all say
"This invite is no longer valid" (410). An unknown token is 404.
Both paths hash the token before branching.
"""

from __future__ import annotations

import hashlib
import os
import secrets
from base64 import urlsafe_b64encode
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

GENERIC = "This invite is no longer valid"
UNKNOWN = "Unknown invite"
TTL_MIN = 5
TTL_MAX = 10080
TTL_DEFAULT = 240
USES_MIN = 1
USES_MAX = 100
USES_DEFAULT = 10
INVITE_OFF = "This invite was turned off. Ask the host for a new QR code."


def revoke_grace() -> timedelta:
    """How long a signed-in guest stays signed in after Revoke, so Undo can keep them."""
    try:
        seconds = float(os.environ.get("STARPARTY_REVOKE_GRACE_S", "10"))
    except ValueError:
        seconds = 10.0
    return timedelta(seconds=max(0.0, seconds))


class InviteError(Exception):
    def __init__(self, status: int, detail: str, reason: Optional[str] = None) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.reason = reason


def clock_from_env() -> datetime:
    """Wall clock, unless tests set STARPARTY_TEST_MODE=1 and STARPARTY_TEST_NOW.

    The override is ignored when test mode is off, so a leftover env var cannot
    shift a real install.
    """
    if os.environ.get("STARPARTY_TEST_MODE") == "1":
        raw = (os.environ.get("STARPARTY_TEST_NOW") or "").strip()
        if raw:
            from app.utc_time import parse_utc

            parsed = parse_utc(raw)
            if parsed is None:
                return datetime.now(timezone.utc)
            return parsed.astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def new_token() -> str:
    body = urlsafe_b64encode(secrets.token_bytes(24)).decode("ascii").rstrip("=")
    token = "spi_" + body
    if len(token) != 36:
        raise RuntimeError("invite token must be spi_ plus 32 characters")
    return token


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _iso(dt: datetime) -> str:
    from app.utc_time import as_utc

    moment = as_utc(dt)
    if moment is None:
        return ""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class InviteBook:
    def __init__(self, now: Optional[Callable[[], datetime]] = None, guest_session_days: int = 7, store=None) -> None:
        self._now = now or clock_from_env
        self.guest_session_days = guest_session_days
        self.store = store
        self.party_open = True
        self._party_ended = False
        self._by_id: dict[str, dict] = {}
        self._by_hash: dict[str, str] = {}
        self.devices: dict[str, dict] = {}
        self._clients: dict[tuple[str, str], str] = {}
        self._next_user = 2
        if store is not None:
            self._load_store()

    def now(self) -> datetime:
        current = self._now()
        if current.tzinfo is None:
            return current.replace(tzinfo=timezone.utc)
        return current

    def create(
        self,
        *,
        party_id: int,
        label: Optional[str] = None,
        ttl_minutes: Optional[int] = None,
        max_uses: Optional[int] = None,
    ) -> dict:
        ttl = TTL_DEFAULT if ttl_minutes is None else ttl_minutes
        uses = USES_DEFAULT if max_uses is None else max_uses
        if isinstance(ttl, bool) or not isinstance(ttl, int) or not TTL_MIN <= ttl <= TTL_MAX:
            raise InviteError(422, f"ttl_minutes must be between {TTL_MIN} and {TTL_MAX}.")
        if isinstance(uses, bool) or not isinstance(uses, int) or not USES_MIN <= uses <= USES_MAX:
            raise InviteError(422, f"max_uses must be between {USES_MIN} and {USES_MAX}.")
        token = new_token()
        created = self.now()
        expires = created + timedelta(minutes=ttl)
        invite_id = "inv_" + secrets.token_hex(8)
        row = {
            "id": invite_id,
            "token_hash": token_hash(token),
            "label": label,
            "party_id": party_id,
            "created_at": created,
            "expires_at": expires,
            "max_uses": uses,
            "uses": 0,
            "revoked_at": None,
        }
        if self.store is not None:
            self.store.insert_invite(row)
        self._by_id[invite_id] = row
        self._by_hash[row["token_hash"]] = invite_id
        return {
            "id": invite_id,
            "token": token,
            "label": label,
            "expires_at": _iso(expires),
            "max_uses": uses,
            "uses": 0,
            "party_id": party_id,
        }

    def _load_store(self) -> None:
        invites, devices = self.store.load(session_days=self.guest_session_days)
        for row in invites:
            self._by_id[row["id"]] = row
            self._by_hash[row["token_hash"]] = row["id"]
        for device in devices:
            self.devices[device["token_hash"]] = device
            self._next_user = max(self._next_user, int(device["user_id"]) + 1)

    def _row_for(self, token: str) -> Optional[dict]:
        digest = token_hash(token or "")
        invite_id = self._by_hash.get(digest)
        if invite_id is None:
            return None
        return self._by_id[invite_id]

    def _reason(self, row: dict) -> Optional[str]:
        if self._party_ended:
            return "party_ended"
        if row["revoked_at"] is not None:
            return "revoked"
        if self.now() >= row["expires_at"]:
            return "expired"
        if row["uses"] >= row["max_uses"]:
            return "exhausted"
        return None

    def same_client(self, invite_token: str, presented: str | None, client_id: str | None) -> bool:
        """True when this redeem is the same phone or browser, not a new guest."""
        row = self._row_for(invite_token)
        if row is None:
            return False
        return self._existing_device(row["id"], presented, client_id) is not None

    def guest_identity(self, device_token: str) -> str | None:
        """One id for every token this person holds, so the slot cap is per person."""
        device = self.devices.get(token_hash(device_token or ""))
        if device is None or not self.device_ok(device):
            return None
        return f"user:{device.get('user_id')}"

    def guest_invite(self, device_token: str) -> str | None:
        """The invite that minted this token. One invite cannot hold the whole slot pool."""
        device = self.devices.get(token_hash(device_token or ""))
        if device is None or not self.device_ok(device):
            return None
        return device.get("invite_id") or None

    def _existing_device(self, invite_id: str, presented: str | None, client_id: str | None) -> dict | None:
        if presented:
            device = self.devices.get(token_hash(presented))
            if device and device.get("invite_id") == invite_id and self.device_ok(device):
                return device
        if client_id:
            digest = self._clients.get((invite_id, client_id))
            device = self.devices.get(digest) if digest else None
            if device and self.device_ok(device):
                return device
        return None

    def redeem(
        self,
        token: str,
        device_name: str,
        party_id: int,
        stack_id: str,
        *,
        presented: str | None = None,
        client_id: str | None = None,
    ) -> dict:
        row = self._row_for(token)
        if row is None:
            raise InviteError(404, UNKNOWN)
        reason = self._reason(row)
        client_id = (client_id or "").strip()[:64] or None
        prior = self._existing_device(row["id"], presented, client_id)
        # A used-up invite still belongs to the phone that already redeemed it.
        if prior is not None and reason in {None, "exhausted"}:
            return self._reissue(prior, device_name, row, party_id, stack_id, client_id)
        if reason is not None:
            raise InviteError(410, GENERIC, reason)
        device = secrets.token_urlsafe(32)
        expires = self.now() + timedelta(days=self.guest_session_days)
        digest = token_hash(device)
        if self.store is not None:
            user_id, uses = self.store.record_redeem(row["id"], device_name, digest, expires, stack_id)
            row["uses"] = uses
        else:
            row["uses"] += 1
            user_id = self._next_user
            self._next_user += 1
        self.devices[digest] = {
            "invite_id": row["id"],
            "expires_at": expires,
            "revoked": False,
            "display_name": device_name or "Guest",
            "user_id": user_id,
        }
        if client_id:
            self._clients[(row["id"], client_id)] = digest
        return {
            "token": device,
            "user": {"id": user_id, "display_name": device_name or "Guest"},
            "party_id": party_id,
            "stack_id": stack_id,
            "expires_at": _iso(self.devices[token_hash(device)]["expires_at"]),
        }

    def _reissue(self, prior: dict, device_name: str, row: dict, party_id: int, stack_id: str, client_id: str | None) -> dict:
        """Same person, one token. The old token stops working and the use count stays."""
        fresh = secrets.token_urlsafe(32)
        digest = token_hash(fresh)
        old = next((key for key, device in self.devices.items() if device is prior), None)
        if old is not None:
            self.devices.pop(old, None)
        if self.store is not None and old is not None:
            self.store.replace_device(old, digest, device_name or prior.get("display_name") or "Guest")
        name = device_name or prior.get("display_name") or "Guest"
        self.devices[digest] = {
            "invite_id": row["id"],
            "expires_at": prior.get("expires_at"),
            "revoked": False,
            "display_name": name,
            "user_id": prior.get("user_id"),
        }
        if client_id:
            self._clients[(row["id"], client_id)] = digest
        return {
            "token": fresh,
            "user": {"id": prior.get("user_id"), "display_name": name},
            "party_id": party_id,
            "stack_id": stack_id,
            "expires_at": _iso(prior["expires_at"]) if prior.get("expires_at") else "",
        }

    def device_ok(self, row: dict) -> bool:
        """A guest device is usable only until its real expiry. None is not forever."""
        if row.get("revoked"):
            return False
        expires = row.get("expires_at")
        if expires is None:
            return False
        return self.now() < expires

    def token_usable(self, device_token: str) -> bool:
        row = self.devices.get(token_hash(device_token or ""))
        if row is None or not self.device_ok(row):
            return False
        invite = self._by_id.get(row.get("invite_id"))
        if invite is not None and self._sessions_ended(invite):
            return False
        return True

    def denial_detail(self, device_token: str) -> str | None:
        row = self.devices.get(token_hash(device_token or ""))
        if row is None:
            return None
        invite = self._by_id.get(row.get("invite_id"))
        if invite is not None and invite.get("revoked_at") is not None:
            return INVITE_OFF
        return None

    def list_public(self) -> list[dict]:
        out = []
        for row in self._by_id.values():
            reason = self._reason(row)
            if reason == "party_ended":
                state = "revoked"
            elif reason is None:
                state = "active"
            else:
                state = reason
            out.append({
                "id": row["id"],
                "label": row["label"],
                "created_at": _iso(row["created_at"]),
                "expires_at": _iso(row["expires_at"]),
                "max_uses": row["max_uses"],
                "uses": row["uses"],
                "revoked": row["revoked_at"] is not None or self._party_ended,
                "state": state,
                "revoke_url": f"/host/api/invites/{row['id']}",
            })
        return out

    def restore(self, invite_id: str) -> bool:
        """Undo a revoke. Inside the grace window, guests who are already signed in stay signed in."""
        if self._party_ended:
            return False
        row = self._by_id.get(invite_id)
        if row is None or row["revoked_at"] is None:
            return False
        # Inside the window the same devices stay signed in. Once it has
        # expired, those devices are finished; restoring the link does not
        # bring them back.
        ended = self._sessions_ended(row)
        if ended:
            self._drop_devices(invite_id)
        row["revoked_at"] = None
        if self.store is not None:
            self.store.restore_invite(
                invite_id, drop_devices=ended, session_days=self.guest_session_days,
            )
        return True

    def _drop_devices(self, invite_id: str) -> None:
        for device in self.devices.values():
            if device.get("invite_id") == invite_id:
                device["revoked"] = True

    def _sessions_ended(self, row: dict) -> bool:
        revoked = row.get("revoked_at")
        if revoked is None:
            return False
        return self.now() >= revoked + revoke_grace()

    def revoke(self, invite_id: str) -> bool:
        row = self._by_id.get(invite_id)
        if row is None:
            return False
        row["revoked_at"] = self.now()
        if self.store is not None:
            self.store.revoke_invite(invite_id, row["revoked_at"])
        return True

    def end_party(self) -> None:
        self.party_open = False
        self._party_ended = True
        now = self.now()
        for row in self._by_id.values():
            if row["revoked_at"] is None:
                row["revoked_at"] = now
        for device in self.devices.values():
            device["revoked"] = True
        if self.store is not None:
            self.store.end_party(now)

    def open_party(self) -> None:
        """A new party can issue new invites. Invites already revoked stay revoked."""
        self.party_open = True
        self._party_ended = False

    def contains_plaintext(self, token: str) -> bool:
        """True only if a stored field equals the plaintext. Hashes must not."""
        for row in self._by_id.values():
            for value in row.values():
                if value == token:
                    return True
        return False
