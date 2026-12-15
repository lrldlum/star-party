"""Stop an oversize upload before it is buffered or spooled.

Starlette parses ``File(...)`` into a ``SpooledTemporaryFile`` before the route
runs, and ``request.body()`` keeps the whole payload in RAM. This guard sits
in front of the app. When an authorizer is installed, a missing or unknown
token is rejected before the body is read. An allowed body is counted onto a
temporary file in small pieces and replayed in those pieces. One byte past
the cap is 413, and the route is not called.
"""

from __future__ import annotations

import asyncio
import errno
import ipaddress
import json
import logging
import os
import tempfile
import threading
import time

from host.core.busy_log import log_busy

_CHUNK = 64 * 1024
_JSON_CAP = 64 * 1024
_STREAM_CHUNK = 8 * 1024 * 1024
_DIAG_CAP = 256 * 1024
_PHOTO_CAP = 8 * 1024 * 1024
# A phone on a weak link can pause for several seconds between two halves of a small body.
# Only a body that is still short at EOF, or after this idle gap, is a 400.
# The timer starts at the first read, before any byte arrives.
_BODY_IDLE_S = 30.0
# A lying diag body at or under this size is answered as soon as those bytes are in hand.
_DIAG_LIE_MAX = 240 * 1024
# Guest stalls are split by where the connection came from, so one origin cannot fill the other.
# Host routes have their own small budget and are not charged to either guest pool.
# A slot is taken only after the body has already been pending for a short while, so a fast upload
# never counts. Slots are released in a finally, and one held past the idle timer plus a margin
# is reclaimed so a leaked acquire cannot 503 the process until restart.
_HOST_SLOTS = 8
_TUNNEL_SLOTS = 32
_LAN_SLOTS = 32
_BODY_PER_ADDRESS = 8
_SLOT_AFTER_S = 1.0
_SLOT_MARGIN_S = 5.0
_BUSY = "The host is busy. Retrying."
_log = logging.getLogger("starparty.host")

# Filled in by the guard for the request it just handled. Tests read these.
peak_buffered = 0
bytes_written = 0


def _note_buffered(size: int) -> None:
    global peak_buffered
    if size > peak_buffered:
        peak_buffered = size


def _note_written(size: int) -> None:
    global bytes_written
    bytes_written += size


def _reset_meters() -> None:
    global peak_buffered, bytes_written
    peak_buffered = 0
    bytes_written = 0


def _kind(method: str, path: str) -> str | None:
    """Every POST/PUT that carries an upload body. ``None`` skips the guard."""
    if method not in {"POST", "PUT"}:
        return None
    if "/jobs/" in path:
        return None
    if method == "PUT" and "/subs/stream/" in path:
        return "stream"
    if method == "POST" and "/subs" in path:
        return "subs"
    if method == "PUT":
        parts = path.strip("/").split("/")
        if (len(parts) == 6 and parts[:3] == ["api", "me", "rigs"] and parts[3].isdigit()
                and parts[4] == "calibration" and parts[5] in {"flat", "dark", "bias", "darkflat"}):
            return "calibration"
    if method == "POST" and path.endswith("/calibration"):
        return "calibration"
    if method == "POST" and path.endswith("/quick_preview"):
        return "preview"
    if method == "POST" and "/rigs/" in path and path.endswith("/photo"):
        return "photo"
    if method == "POST" and path == "/api/diag/events":
        return "diag"
    if path.startswith("/api/uploads"):
        return "upload"
    return None


def _content_length_mismatch(declared: str | None, actual: int) -> str | None:
    """None when the header is absent or matches. Otherwise the 400 detail."""
    if declared is None or not str(declared).strip():
        return None
    try:
        announced = int(str(declared).strip())
    except ValueError:
        return "Content-Length is not a whole number of bytes."
    if announced != actual:
        return "Content-Length does not match the body."
    return None


def _header_map(scope) -> dict[str, str]:
    out = {}
    for key, value in scope.get("headers") or []:
        out[key.decode("latin1").lower()] = value.decode("latin1")
    return out


def _presented_token(scope) -> str | None:
    headers = _header_map(scope)
    auth = headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
        return token or None
    cookie = headers.get("cookie") or ""
    for part in cookie.split(";"):
        part = part.strip()
        if part.startswith("st_session="):
            value = part.split("=", 1)[1].strip()
            return value or None
    return None


def size_phrase(n_bytes: int) -> str:
    """Name a byte cap with the unit that matches how the cap is counted."""
    if n_bytes >= 1024 * 1024 and n_bytes % (1024 * 1024) == 0:
        return f"{n_bytes // (1024 * 1024)} MiB"
    if n_bytes >= 1024 and n_bytes % 1024 == 0:
        return f"{n_bytes // 1024} KiB"
    return f"{n_bytes} bytes"


def too_large_detail(n_bytes: int, *, kind: str = "file") -> str:
    noun = "request" if kind == "request" else "file"
    return f"That {noun} is too large. The limit is {size_phrase(n_bytes)}."


def _announced_length(declared: str | None) -> int | None:
    if declared is None or not str(declared).strip():
        return None
    try:
        return int(str(declared).strip())
    except ValueError:
        return None


def cut_limit(cut_s: float) -> float:
    """How long a test may wait for a slow cut. The cut itself stays ``cut_s``.

    A 30 s cut was observed at 31.6 s against a 31.5 s bound. The margin is
    two seconds, or 15 percent of the cut, whichever is larger.
    """
    cut = max(0.0, float(cut_s))
    return cut + max(2.0, 0.15 * cut)


def body_idle_s() -> float:
    """How long a body read waits for the next byte. Tests set STARPARTY_BODY_IDLE_S."""
    raw = os.environ.get("STARPARTY_BODY_IDLE_S")
    if raw:
        try:
            return max(0.05, float(raw))
        except ValueError:
            pass
    return _BODY_IDLE_S


def body_total_s(declared: int | None) -> float:
    """Hard stop for one body. Tests set STARPARTY_BODY_TOTAL_S.

    Otherwise the cap is 30 minutes, or longer when the declared size could not
    arrive at 16 KiB/s inside that window.
    """
    raw = os.environ.get("STARPARTY_BODY_TOTAL_S")
    if raw:
        try:
            return max(0.05, float(raw))
        except ValueError:
            pass
    by_size = (declared or 0) / (16 * 1024)
    return max(30 * 60, by_size)


def body_min_window_s() -> float:
    """How often a body must show it is still moving. Tests set STARPARTY_BODY_MIN_WINDOW_S."""
    return max(0.05, _float_env("STARPARTY_BODY_MIN_WINDOW_S", 30.0))


def tunnel_unauth_total_s() -> float:
    """How long an unsigned tunnel body may run. A guest upload is not this."""
    return max(0.05, _float_env("STARPARTY_TUNNEL_UNAUTH_TOTAL_S", 45.0))


def tunnel_unauth_bytes() -> int:
    """Size cap for an unsigned body on the tunnel. The client splits diag batches under this."""
    return max(1, _int_env("STARPARTY_TUNNEL_UNAUTH_BYTES", 64 * 1024))


def tunnel_redeem_bytes() -> int:
    """POST /host/api/public/redeem. A real body is about 120 bytes."""
    return max(1, _int_env("STARPARTY_TUNNEL_REDEEM_BYTES", 1024))


def tunnel_redeem_total_s() -> float:
    return max(0.05, _float_env("STARPARTY_TUNNEL_REDEEM_TOTAL_S", 10.0))


def tunnel_redeem_slots() -> int:
    """Body slots for redeem only. They are not the signed-guest reserve."""
    cap = pool_cap("tunnel")
    raw = os.environ.get("STARPARTY_TUNNEL_REDEEM_SLOTS")
    if raw is not None and raw.strip() != "":
        try:
            return max(0, int(raw))
        except ValueError:
            return 0
    if cap < 16:
        return 1
    return min(4, max(1, cap // 8))


def tunnel_slot_reserve() -> int:
    """Unsigned tunnel slots held back only when a test sets STARPARTY_TUNNEL_AUTH_SLOTS.

    Signed uploads have their own pool (``tunnel_signed_slots``) and do not sit
    in this one, so the default reserve is 0.
    """
    cap = pool_cap("tunnel")
    raw = os.environ.get("STARPARTY_TUNNEL_AUTH_SLOTS")
    if raw is not None and raw.strip() != "":
        try:
            wanted = max(0, int(raw))
        except ValueError:
            wanted = 0
        return max(0, min(wanted, max(0, cap - 1)))
    return 0


def tunnel_signed_slots() -> int:
    """Body slots for signed tunnel uploads. Not shared with unsigned diag.

    About 48 guests, and never more than a quarter of the open-file budget.
    STARPARTY_TUNNEL_AUTH_SLOTS overrides it.
    """
    raw = os.environ.get("STARPARTY_TUNNEL_AUTH_SLOTS")
    if raw is not None and raw.strip() != "":
        try:
            return max(0, int(raw))
        except ValueError:
            return 0
    try:
        from host.core.http_limits import global_connection_cap
        budget = global_connection_cap()
    except Exception:
        budget = 256
    return min(48, max(1, budget // 4))


def body_min_bytes(declared: int | None) -> int:
    """Bytes that must arrive in one window, or the body is closed.

    STARPARTY_BODY_MIN_BYTES overrides this. Zero turns the check off.
    A large declared body has to move at least 1 KiB per window, so one address
    cannot hold a slot for hours by sending a byte now and then. A small body
    uses a lower floor: 1 byte every 0.25 s is 120 bytes in 30 s and must be
    allowed to finish.
    """
    raw = os.environ.get("STARPARTY_BODY_MIN_BYTES")
    if raw is not None and raw.strip() != "":
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    if declared is not None and declared >= 64 * 1024:
        return 1024
    # 1 byte every 0.25 s is 120 bytes in 30 s and must finish. A floor of 32
    # let a single late burst pass the window, re-arm idle, and die one window
    # later (about 60 s). 96 bytes still allows the steady trickle and cuts
    # that burst at the first window.
    return 96


_TOO_SLOW = "The upload was too slow. It will retry."
_UPLOAD_PER_ADDRESS = 16
_SLOT_WAIT_S = 3.0
_UPLOAD_KINDS = {"stream", "subs", "calibration", "preview", "photo", "upload"}


def upload_per_address() -> int:
    return _int_env("STARPARTY_UPLOAD_PER_ADDRESS", _UPLOAD_PER_ADDRESS)


def slot_wait_s() -> float:
    return _float_env("STARPARTY_SLOT_WAIT_S", _SLOT_WAIT_S)


class _BodyClock:
    """Idle resets on every chunk. A separate window requires a minimum rate."""

    def __init__(self, declared: int | None, *, total_s: float | None = None) -> None:
        now = time.monotonic()
        self.idle_s = body_idle_s()
        self.idle_until = now + self.idle_s
        self.absolute = now + (body_total_s(declared) if total_s is None else total_s)
        self.window_s = body_min_window_s()
        self.min_bytes = body_min_bytes(declared)
        self.window_started = now
        self.window_bytes = 0
        self._got_chunk = False

    def credit(self, n: int) -> None:
        """Idle resets on every chunk. The first chunk does not pay for the rate window.

        A GUI drip, single or chunked, sends one opening packet and then a trickle.
        Counting that packet met the floor for the whole first window, so the cut
        landed on the next window, about 60 s, instead of at 30 s.
        """
        if n <= 0:
            return
        self.idle_until = time.monotonic() + self.idle_s
        if not self._got_chunk:
            self._got_chunk = True
            return
        self.window_bytes += n

    def bump(self, n: int = 1) -> None:
        if n <= 0:
            return
        self.idle_until = time.monotonic() + self.idle_s
        self.window_bytes += n

    def rate_deadline(self) -> float:
        """When this window must have moved enough. Idle is not this deadline."""
        if self.min_bytes <= 0:
            return self.absolute
        return self.window_started + self.window_s

    def expired(self, now: float) -> str | None:
        if now >= self.absolute:
            return "total"
        if now >= self.idle_until:
            return "timeout"
        if self.min_bytes > 0 and now - self.window_started >= self.window_s:
            if self.window_bytes < self.min_bytes:
                return "slow"
            self.window_started = now
            self.window_bytes = 0
        return None


def _too_slow(message) -> bool:
    """Idle, the total cap, and the minimum rate. A finished short body is not one of these."""
    return message == "timeout" or message == "total" or message == "slow"


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return max(0.0, float(raw))
    except ValueError:
        return default


def pool_cap(pool: str) -> int:
    if pool == "host":
        return _int_env("STARPARTY_HOST_SLOTS", _HOST_SLOTS)
    if pool == "tunnel":
        return _int_env("STARPARTY_TUNNEL_SLOTS", _TUNNEL_SLOTS)
    return _int_env("STARPARTY_LAN_SLOTS", _LAN_SLOTS)


def per_address_cap() -> int:
    return _int_env("STARPARTY_BODY_PER_ADDRESS", _BODY_PER_ADDRESS)


def signed_slots_per_token() -> int:
    """How many signed tunnel uploads one guest token may hold at once."""
    raw = os.environ.get("STARPARTY_SIGNED_SLOTS_PER_TOKEN")
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return 4


def signed_slots_per_invite() -> int:
    """How many signed uploads one invite may hold, across every token it minted.

    Twelve redeems of one invite used to take the whole pool (4 slots each, three
    addresses). One guest's worth of slots stays free for a different invite.
    """
    raw = os.environ.get("STARPARTY_SIGNED_SLOTS_PER_INVITE")
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    pool = tunnel_signed_slots()
    leave = signed_slots_per_token()
    return max(leave, pool - leave)


def slot_after_s() -> float:
    """A body is free until it has been pending this long. Fast uploads never take a slot."""
    return _float_env("STARPARTY_BODY_SLOT_AFTER_S", _SLOT_AFTER_S)


def slot_margin_s() -> float:
    return _float_env("STARPARTY_SLOT_MARGIN_S", _SLOT_MARGIN_S)


def address_key(ip: str) -> str:
    """IPv4 stays one address. IPv6 is one bucket per /64, so a subnet cannot multiply the cap."""
    try:
        parsed: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        parsed = parsed.ipv4_mapped
    if isinstance(parsed, ipaddress.IPv6Address):
        network = ipaddress.IPv6Network((int(parsed) & ~((1 << 64) - 1), 64), strict=False)
        return f"{network.network_address}/64"
    return str(parsed)


class _Held:
    def __init__(self, pool: str, key: str, when: float, *, privileged: bool = False, role: str = "plain") -> None:
        self.pool = pool
        self.key = key
        self.acquired_at = when
        self.privileged = privileged
        self.role = role
        self.released = False


class _BodySlots:
    """Waiting bodies, split by host / tunnel / LAN. Release is idempotent."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._held: list[_Held] = []
        self._pool: dict[str, int] = {"host": 0, "tunnel": 0, "lan": 0, "redeem": 0, "signed": 0}
        self._by_key: dict[tuple[str, str], int] = {}
        self._by_token: dict[str, int] = {}
        self._by_identity: dict[str, int] = {}
        self._by_invite: dict[str, int] = {}

    def reclaim(self, *, now: float | None = None, limit: float | None = None) -> int:
        """Drop slots held past the idle timer plus a margin. A forgotten release cannot last forever."""
        moment = time.monotonic() if now is None else now
        ceiling = body_idle_s() + slot_margin_s() if limit is None else limit
        dropped = 0
        with self._lock:
            for slot in list(self._held):
                if slot.released or moment - slot.acquired_at <= ceiling:
                    continue
                self._drop_locked(slot)
                dropped += 1
                _log.warning(
                    "reclaimed a %s body slot for %s held %.0fs",
                    slot.pool, slot.key, moment - slot.acquired_at,
                )
        return dropped

    def take(self, pool: str, key: str, *, now: float | None = None, per_address: int | None = None, privileged: bool = False, role: str = "plain", token: str | None = None, identity: str | None = None, invite: str | None = None) -> _Held | None:
        moment = time.monotonic() if now is None else now
        self.reclaim(now=moment)
        with self._lock:
            if role == "redeem":
                held = sum(1 for slot in self._held if slot.role == "redeem" and not slot.released)
                if held >= tunnel_redeem_slots():
                    return None
                slot = _Held("redeem", key, moment, privileged=False, role="redeem")
                self._held.append(slot)
                self._pool["redeem"] = self._pool.get("redeem", 0) + 1
                return slot
            if role == "signed" and pool == "tunnel":
                held = sum(1 for slot in self._held if slot.role == "signed" and not slot.released)
                if held >= tunnel_signed_slots():
                    return None
                # A venue Wi-Fi is one address. The per-token cap stops one guest hogging
                # the pool. A per-address cap reset the 17th guest on that Wi-Fi (QA 6375a09 P2).
                token_key = token or ""
                if self._by_token.get(token_key, 0) >= signed_slots_per_token():
                    return None
                # One person who redeemed twice must not get 4 slots per token.
                if identity and self._by_identity.get(identity, 0) >= signed_slots_per_token():
                    return None
                if invite and self._by_invite.get(invite, 0) >= signed_slots_per_invite():
                    return None
                slot = _Held("signed", key, moment, privileged=True, role="signed")
                slot.token_key = token_key
                slot.identity = identity
                slot.invite = invite
                self._held.append(slot)
                self._pool["signed"] = self._pool.get("signed", 0) + 1
                self._by_token[token_key] = self._by_token.get(token_key, 0) + 1
                if identity:
                    self._by_identity[identity] = self._by_identity.get(identity, 0) + 1
                if invite:
                    self._by_invite[invite] = self._by_invite.get(invite, 0) + 1
                return slot
            if pool == "tunnel" and not privileged:
                reserve = tunnel_slot_reserve()
                unsigned = sum(
                    1 for slot in self._held
                    if slot.pool == "tunnel" and not slot.privileged and not slot.released
                )
                if unsigned >= pool_cap("tunnel") - reserve:
                    return None
            if self._pool.get(pool, 0) >= pool_cap(pool):
                return None
            limit = per_address_cap() if per_address is None else per_address
            if self._by_key.get((pool, key), 0) >= limit:
                return None
            slot = _Held(pool, key, moment, privileged=privileged, role="signed" if privileged else "plain")
            self._held.append(slot)
            self._pool[pool] = self._pool.get(pool, 0) + 1
            self._by_key[(pool, key)] = self._by_key.get((pool, key), 0) + 1
            return slot

    def give(self, slot: _Held | None) -> None:
        if slot is None:
            return
        with self._lock:
            self._drop_locked(slot)

    def touch(self, slot: _Held | None, now: float | None = None) -> None:
        """A chunk arrived. Reclaim must not treat this slot as abandoned."""
        if slot is None:
            return
        moment = time.monotonic() if now is None else now
        with self._lock:
            if not slot.released:
                slot.acquired_at = moment

    def _drop_locked(self, slot: _Held) -> None:
        if slot.released:
            return
        slot.released = True
        if slot in self._held:
            self._held.remove(slot)
        self._pool[slot.pool] = max(0, self._pool.get(slot.pool, 0) - 1)
        ident = (slot.pool, slot.key)
        left = self._by_key.get(ident, 0) - 1
        if left <= 0:
            self._by_key.pop(ident, None)
        else:
            self._by_key[ident] = left
        token_key = getattr(slot, "token_key", None)
        if token_key is not None:
            left_token = self._by_token.get(token_key, 0) - 1
            if left_token <= 0:
                self._by_token.pop(token_key, None)
            else:
                self._by_token[token_key] = left_token
        identity = getattr(slot, "identity", None)
        if identity:
            left_id = self._by_identity.get(identity, 0) - 1
            if left_id <= 0:
                self._by_identity.pop(identity, None)
            else:
                self._by_identity[identity] = left_id
        invite = getattr(slot, "invite", None)
        if invite:
            left_inv = self._by_invite.get(invite, 0) - 1
            if left_inv <= 0:
                self._by_invite.pop(invite, None)
            else:
                self._by_invite[invite] = left_inv

    def room_for_signed(self, token: str, identity: str | None = None, invite: str | None = None) -> bool:
        """Whether another signed upload for this token can start. Does not take the slot.

        Checked from the headers, before the body is read, so a full pool is a 503
        the client can see instead of a reset while it is still sending.
        """
        with self._lock:
            held = sum(1 for slot in self._held if slot.role == "signed" and not slot.released)
            if held >= tunnel_signed_slots():
                return False
            if self._by_token.get(token or "", 0) >= signed_slots_per_token():
                return False
            if identity and self._by_identity.get(identity, 0) >= signed_slots_per_token():
                return False
            if invite and self._by_invite.get(invite, 0) >= signed_slots_per_invite():
                return False
            return True

    def counts(self) -> dict[str, int]:
        with self._lock:
            return {name: self._pool.get(name, 0) for name in ("host", "tunnel", "lan")}

    def key_count(self, pool: str, key: str) -> int:
        with self._lock:
            return self._by_key.get((pool, key), 0)

    def reset(self) -> None:
        with self._lock:
            for slot in self._held:
                slot.released = True
            self._held.clear()
            self._pool = {"host": 0, "tunnel": 0, "lan": 0, "redeem": 0, "signed": 0}
            self._by_key.clear()
            self._by_token.clear()
            self._by_identity.clear()
            self._by_invite.clear()


_SLOTS = _BodySlots()
_GUEST_IDENTITY = None
_GUEST_INVITE = None


def set_guest_identity(fn) -> None:
    """Map a device token to one person, so every token they hold shares the slot cap."""
    global _GUEST_IDENTITY
    _GUEST_IDENTITY = fn


def set_guest_invite(fn) -> None:
    """Map a device token to the invite that minted it."""
    global _GUEST_INVITE
    _GUEST_INVITE = fn


def _guest_label(fn, token: str) -> str | None:
    if fn is None or not token:
        return None
    try:
        found = fn(token)
    except Exception:
        return None
    if not found:
        return None
    return str(found)


def guest_identity(token: str) -> str | None:
    return _guest_label(_GUEST_IDENTITY, token)


def guest_invite(token: str) -> str | None:
    return _guest_label(_GUEST_INVITE, token)


def reset_body_slots() -> None:
    _SLOTS.reset()


class _Permit:
    """Charges a pool slot only after the body has been pending. Release always runs."""

    def __init__(self, scope, tunnel_port: int | None, *, upload: bool = False, host_port: int | None = None, interfaces: set[str] | None = None, privileged: bool = False, role: str = "plain") -> None:
        self.pool, self.key = pool_for(scope, tunnel_port, host_port, interfaces)
        self.upload = upload
        self.privileged = privileged
        self.role = role
        self.token = _presented_token(scope) or ""
        self.started = time.monotonic()
        self.slot: _Held | None = None
        self._wait_from: float | None = None

    def __enter__(self) -> "_Permit":
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()

    def release(self) -> None:
        _SLOTS.give(self.slot)
        self.slot = None

    def due(self, now: float) -> bool:
        return self.slot is None and now - self.started >= slot_after_s()

    def charge(self, now: float) -> bool:
        if self.slot is not None:
            return True
        limit = upload_per_address() if self.upload else per_address_cap()
        identity = guest_identity(self.token) if self.role == "signed" else None
        invite = guest_invite(self.token) if self.role == "signed" else None
        self.slot = _SLOTS.take(
            self.pool, self.key, now=now, per_address=limit, privileged=self.privileged, role=self.role,
            token=self.token, identity=identity, invite=invite,
        )
        return self.slot is not None

    def note_progress(self) -> None:
        _SLOTS.touch(self.slot)


async def _next_message(permit: _Permit, receive, clock: _BodyClock):
    """The next ASGI message, or 'timeout', 'total', or 'busy'.

    Idle is measured from the last chunk. A fast body finishes before a slot is charged.
    An upload that is over its address cap waits briefly for a slot instead of failing at once.
    """
    while True:
        now = time.monotonic()
        why = clock.expired(now)
        if why:
            return why
        if permit.due(now) and permit.slot is None and not permit.charge(now):
            if not permit.upload:
                return "busy"
            if permit._wait_from is None:
                permit._wait_from = now
            if now - permit._wait_from >= slot_wait_s():
                return "busy"
            await asyncio.sleep(0.05)
            continue
        permit._wait_from = None
        wait = min(clock.idle_until, clock.absolute, clock.rate_deadline()) - now
        if permit.slot is None:
            wait = min(wait, permit.started + slot_after_s() - now)
        if wait <= 0:
            continue
        try:
            message = await asyncio.wait_for(receive(), timeout=wait)
        except asyncio.TimeoutError:
            continue
        if isinstance(message, dict) and message.get("body"):
            permit.note_progress()
        return message


def _capacity_gone(exc: BaseException) -> bool:
    """A reset or a dropped peer while we were making room. Not an application bug."""
    if isinstance(exc, (ConnectionError, BrokenPipeError, TimeoutError)):
        return True
    name = type(exc).__name__
    if name in {"ClientDisconnect", "ConnectionClosed"}:
        return True
    text = str(exc).lower()
    return "disconnect" in text or "reset" in text or "broken pipe" in text


def _fd_or_sqlite(exc: BaseException) -> bool:
    """A full file table or a database that cannot be opened. The client should retry."""
    if isinstance(exc, OSError) and getattr(exc, "errno", None) in {
        errno.EMFILE, errno.ENFILE, errno.ENOSPC, errno.ENOMEM,
    }:
        return True
    text = str(exc).lower()
    return (
        "too many open files" in text
        or "no usable temporary directory" in text
        or "unable to open database file" in text
        or "database is locked" in text
        or "database is busy" in text
    )


def _busy_reason(exc: BaseException) -> str:
    if _fd_or_sqlite(exc):
        return "fd or database"
    return "connection closed"


def _loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host in {"localhost", "127.0.0.1", "::1"}


def _global_unicast(text: str) -> str | None:
    try:
        parsed: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(text.strip())
    except ValueError:
        return None
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        parsed = parsed.ipv4_mapped
    if not parsed.is_global or parsed.is_multicast or parsed.is_unspecified:
        return None
    return str(parsed)


def body_client_ip(scope, tunnel_port: int | None) -> str:
    """Peer address, or CF-Connecting-IP when cloudflared is on its own loopback port.

    Tunnel guests share one peer. The header is used only for that hop, so a forged
    header on the main port cannot split the per-IP stall cap.
    """
    client = scope.get("client") or (None, None)
    peer = str(client[0]) if client and client[0] else "unknown"
    if tunnel_port is None or not _loopback(peer):
        return peer
    server = scope.get("server") or (None, None)
    try:
        port = int(server[1])
    except (TypeError, ValueError):
        return peer
    if port != int(tunnel_port):
        return peer
    connecting = (_header_map(scope).get("cf-connecting-ip") or "").split(",")[0].strip()
    return _global_unicast(connecting) or peer


def _peer_and_port(scope) -> tuple[str, int | None]:
    client = scope.get("client") or (None, None)
    peer = str(client[0]) if client and client[0] else "unknown"
    server = scope.get("server") or (None, None)
    try:
        port = int(server[1])
    except (TypeError, ValueError):
        port = None
    return peer, port


def _on_tunnel(scope, tunnel_port: int | None) -> bool:
    if tunnel_port is None:
        return False
    peer, port = _peer_and_port(scope)
    return bool(_loopback(peer) and port is not None and port == int(tunnel_port))


def _canonical_ip(text: str) -> str:
    raw = (text or "").strip().lower()
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    try:
        parsed: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(raw)
    except ValueError:
        return raw
    mapped = getattr(parsed, "ipv4_mapped", None)
    if mapped is not None:
        return str(mapped)
    return str(parsed)


def client_is_this_computer(peer: str, *, on_tunnel: bool, interfaces: set[str] | None = None) -> bool:
    """The same rule as the host page: loopback or one of this machine's own addresses.

    A phone on the LAN is not this computer, even with the host key. cloudflared's
    loopback hop is not this computer either. The in-process test client is.
    """
    if on_tunnel or not peer:
        return False
    if peer == "testclient":
        return True
    canonical = _canonical_ip(peer)
    if _loopback(canonical):
        return True
    allowed = {_canonical_ip(str(ip)) for ip in (interfaces or set())}
    return canonical in allowed


def _on_host_computer(scope, host_port: int | None, interfaces: set[str] | None = None) -> bool:
    """This computer's browser on the main port, including its own LAN address."""
    if host_port is None:
        return False
    peer, port = _peer_and_port(scope)
    if port is None or port != int(host_port):
        return False
    return client_is_this_computer(peer, on_tunnel=False, interfaces=interfaces)


def _on_desktop_port(scope, desktop_port: int | None) -> bool:
    """The accept port is the desktop listener. The secret is checked by the route."""
    if desktop_port is None:
        return False
    peer, port = _peer_and_port(scope)
    try:
        if port is None or int(port) != int(desktop_port):
            return False
    except (TypeError, ValueError):
        return False
    if peer == "testclient":
        return True
    return _loopback(peer)


def host_request_blocked(
    scope,
    tunnel_port: int | None,
    host_port: int | None,
    interfaces: set[str] | None = None,
    desktop_port: int | None = None,
) -> bool:
    """Off-machine host API calls, and unsigned bodies, are refused before the body.

    GET /host/api/health and /host/api/public/* stay open: health is the probe,
    and redeem is how a guest arrives. POST /host/api/session is the sign-in, so
    it may read a body, but only from this computer on the main port. A signed-out
    GET or DELETE has no body and is left to the route, which answers 401. The
    host page treats that 401 as the sign-in form. Another machine, host key or
    not, is refused.
    """
    path = scope.get("path") or ""
    if not path.startswith("/host/api/") or path.startswith("/host/api/public/"):
        return False
    if path.rstrip("/") == "/host/api/health":
        return False
    if _on_desktop_port(scope, desktop_port):
        return False
    if not _on_host_computer(scope, host_port, interfaces):
        return True
    method = (scope.get("method") or "").upper()
    if method not in {"POST", "PUT", "PATCH"}:
        return False
    if method == "POST" and path.rstrip("/") == "/host/api/session":
        return False
    if _presented_token(scope):
        return False
    cookie = (_header_map(scope).get("cookie") or "")
    return "sp_host=" not in cookie


def pool_for(scope, tunnel_port: int | None, host_port: int | None = None, interfaces: set[str] | None = None) -> tuple[str, str]:
    """Which budget a body uses, and the per-address key inside it.

    The host budget is only this computer on the main port. Tunnel traffic is
    the cloudflared loopback port. A tunnel request with no usable CF-Connecting-IP
    is `tunnel-unknown`, not 127.0.0.1. Everything else is LAN.
    """
    path = scope.get("path") or ""
    peer, _port = _peer_and_port(scope)
    if path.startswith("/host/api/") and not path.startswith("/host/api/public/") and _on_host_computer(scope, host_port, interfaces):
        return "host", address_key(peer)
    if _on_tunnel(scope, tunnel_port):
        connecting = (_header_map(scope).get("cf-connecting-ip") or "").split(",")[0].strip()
        trusted = _global_unicast(connecting) if connecting else None
        if not trusted:
            return "tunnel", "tunnel-unknown"
        return "tunnel", address_key(trusted)
    return "lan", address_key(peer)


def _read_file(path: str) -> bytes:
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return b""


def _diag_body_is_a_lie(blob: bytes) -> bool:
    """True when these bytes are not a diag events object. The route would answer 422."""
    try:
        parsed = json.loads(blob or b"{}")
    except ValueError:
        return True
    return not isinstance(parsed, dict) or not isinstance(parsed.get("events"), list)


def _length_and_chunked(headers: dict) -> bool:
    """True when Content-Length and Transfer-Encoding: chunked are both set.

    Keeping both lets a parser honor one and a second parser honor the other.
    That is request smuggling. The request is refused unread.
    """
    length = headers.get("content-length")
    if length is None or not str(length).strip():
        return False
    return "chunked" in (headers.get("transfer-encoding") or "").lower()


def _pipelined_body(blob: bytes) -> bool:
    """True when a short body was padded with the next keep-alive request."""
    marker = blob.find(b" HTTP/1.")
    if marker < 0:
        return False
    window = blob[max(0, marker - 80):marker]
    return any(method in window for method in (b"POST ", b"GET ", b"PUT ", b"PATCH "))


async def _send_json(send, status: int, detail: str, *, close: bool = False, reason: str = "") -> None:
    body = json.dumps({"detail": detail}).encode()
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
    ]
    if close:
        # A short body must not leave leftover bytes for the next keep-alive request.
        headers.append((b"connection", b"close"))
    if status == 503:
        headers.append((b"retry-after", b"2"))
        log_busy(reason or "busy")
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": headers,
    })
    await send({"type": "http.response.body", "body": body})


async def _drain_request(receive, seconds: float = 0.3) -> None:
    """Read a little of a body we are refusing, then stop.

    The client is often already sending. Closing without reading becomes a reset,
    so Retry-After never arrives. A short drain lets the 503 be read. Expect:
    100-continue is honoured by not reading at all when the client is still waiting:
    this drain times out and the 503 is the answer, not a 100.
    """
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            message = await asyncio.wait_for(receive(), timeout=max(0.01, deadline - time.monotonic()))
        except (asyncio.TimeoutError, TimeoutError):
            return
        if not isinstance(message, dict):
            return
        if message.get("type") != "http.request" or not message.get("more_body"):
            return


async def _refuse_busy(send, receive, *, reason: str = "busy") -> None:
    await _send_json(send, 503, _BUSY, close=True, reason=reason)
    await _drain_request(receive)


class UploadCap:
    def __init__(self, app, cap_bytes: int | None = None, max_upload_mb: int | None = None, authorize=None, denial=None, tunnel_port: int | None = None, host_port: int | None = None, interfaces=None, desktop_port: int | None = None) -> None:
        self.app = app
        self.cap_bytes = cap_bytes
        self.max_upload_mb = max_upload_mb
        self.authorize = authorize
        self.denial = denial
        self._tunnel_port = tunnel_port
        self._host_port = host_port
        self._desktop_port = desktop_port
        self._interfaces = interfaces

    def _interface_set(self) -> set[str]:
        value = self._interfaces
        if callable(value):
            try:
                value = value()
            except Exception:
                return set()
        if not value:
            return set()
        return {str(item) for item in value}

    def _guest_token_ok(self, scope) -> bool:
        """Signed only after the token check. Cached on the request, never per chunk."""
        state = scope.setdefault("state", {})
        if "sp_signed" in state:
            return bool(state["sp_signed"])
        from host.core.http_limits import guest_token_ok
        ok = guest_token_ok(_presented_token(scope), self.authorize)
        state["sp_signed"] = ok
        return ok

    def _tunnel_role(self, scope) -> str:
        """signed, redeem, unsigned, or other. Redeem is not a signed guest."""
        if not _on_tunnel(scope, self._tunnel()):
            return "other"
        if (scope.get("path") or "").rstrip("/") == "/host/api/public/redeem":
            return "redeem"
        if self._guest_token_ok(scope):
            return "signed"
        return "unsigned"

    def _tunnel_privileged(self, scope) -> bool:
        """A signed-in guest. Redeem has its own pool and does not take this reserve."""
        return self._tunnel_role(scope) == "signed"

    def _unsigned_tunnel(self, scope) -> bool:
        return self._tunnel_role(scope) == "unsigned"

    def _clock_for(self, scope, declared: int | None) -> _BodyClock:
        role = self._tunnel_role(scope)
        if role == "redeem":
            return _BodyClock(declared, total_s=min(body_total_s(declared), tunnel_redeem_total_s()))
        if role == "unsigned":
            return _BodyClock(declared, total_s=min(body_total_s(declared), tunnel_unauth_total_s()))
        return _BodyClock(declared)

    def _permit(self, scope, *, upload: bool = False, interfaces: set[str] | None = None) -> _Permit:
        role = self._tunnel_role(scope)
        return _Permit(
            scope, self._tunnel(), upload=upload, host_port=self._host(), interfaces=interfaces,
            privileged=role == "signed", role=role if role in {"signed", "redeem"} else "plain",
        )

    def _port(self, value) -> int | None:
        if callable(value):
            try:
                value = value()
            except Exception:
                return None
        if value is None or isinstance(value, bool):
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def _tunnel(self) -> int | None:
        return self._port(self._tunnel_port)

    def _host(self) -> int | None:
        return self._port(self._host_port)

    def _desktop(self) -> int | None:
        return self._port(self._desktop_port)

    def _cap(self, kind: str) -> tuple[int, int] | None:
        if kind == "diag":
            return _DIAG_CAP, 1
        if self.cap_bytes is not None:
            cap, mb = self.cap_bytes, self.max_upload_mb or 1
        else:
            if os.environ.get("HOST_MODE") != "1":
                return None
            from host.core.limits import host_upload_budget
            found = host_upload_budget()
            if found is None:
                return None
            cap, mb = found
        if kind == "photo":
            return _PHOTO_CAP, max(1, _PHOTO_CAP // (1024 * 1024))
        if kind in {"stream", "preview"}:
            return min(cap, _STREAM_CHUNK), min(mb, 8)
        return cap, mb

    def _known(self, scope) -> bool:
        if self.authorize is None:
            return True
        token = _presented_token(scope)
        if not token:
            return False
        try:
            return bool(self.authorize(token))
        except Exception:
            return False

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") == "http" and (scope.get("state") or {}).get("sp_refused"):
            await _send_json(send, 503, _BUSY, close=True, reason="connection share")
            return
        try:
            await self._dispatch(scope, receive, send)
        except BaseException as exc:
            # Evicting connections, a full file table, or sqlite must not answer 500.
            if isinstance(exc, (KeyboardInterrupt, SystemExit)) or not isinstance(exc, Exception):
                raise
            if scope.get("type") != "http" or not (_capacity_gone(exc) or _fd_or_sqlite(exc)):
                raise
            try:
                await _send_json(send, 503, _BUSY, close=True, reason=_busy_reason(exc))
            except Exception:
                return

    async def _dispatch(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        early = _header_map(scope)
        if _length_and_chunked(early):
            await _send_json(
                send, 400, "Content-Length and Transfer-Encoding cannot both be set.", close=True,
            )
            return
        method = scope.get("method") or ""
        path = scope.get("path") or ""
        interfaces = self._interface_set()
        if host_request_blocked(scope, self._tunnel(), self._host(), interfaces, self._desktop()):
            await _send_json(send, 403, "Sign in from the host computer.", close=True)
            return
        kind = _kind(method, path)
        if kind is None:
            if method in {"POST", "PUT", "PATCH"}:
                await self._small_body(scope, receive, send)
                return
            await self.app(scope, receive, send)
            return
        _reset_meters()
        if kind != "diag" and not self._known(scope):
            detail = "Sign in first."
            token = _presented_token(scope)
            if token and self.denial is not None:
                try:
                    detail = self.denial(token) or detail
                except Exception:
                    pass
            await _send_json(send, 401, detail)
            return
        budget = self._cap(kind)
        if budget is None:
            await self._forward_idle(scope, receive, send)
            return
        cap, mb = budget
        headers = _header_map(scope)
        from host.core.limits import content_length_over_cap
        if content_length_over_cap(headers.get("content-length"), cap):
            await _send_json(send, 413, too_large_detail(cap), close=True)
            return
        permit = self._permit(scope, upload=kind in _UPLOAD_KINDS, interfaces=interfaces)
        path_on_disk = None
        total = 0
        declared = _announced_length(headers.get("content-length"))
        if self._unsigned_tunnel(scope) and declared is not None and declared > tunnel_unauth_bytes():
            await _send_json(send, 413, too_large_detail(tunnel_unauth_bytes()), close=True)
            return
        overflow = False
        clock = self._clock_for(scope, declared)
        held_spool = False
        if kind in _UPLOAD_KINDS:
            # Decide before any body byte. A 202 we cannot ingest, or a 503 written
            # halfway through the body, is how frames were lost or the phone saw a reset.
            from host.core.http_limits import fd_headroom_ok
            token = _presented_token(scope)
            role = self._tunnel_role(scope) if self._tunnel() else ""
            identity = guest_identity(token) if role == "signed" else None
            invite = guest_invite(token) if role == "signed" else None
            if not fd_headroom_ok():
                await _refuse_busy(send, receive, reason="fd headroom")
                return
            if role == "signed" and not _SLOTS.room_for_signed(token, identity, invite):
                await _refuse_busy(send, receive, reason="signed slots")
                return
        try:
            # Inside the release. A full disk, a full file table, or a full fd budget
            # must not keep the slot. The temp file itself counts toward that budget.
            from host.core.http_limits import note_spool_fd, spool_room
            privileged = _on_host_computer(scope, self._host(), interfaces)
            if not spool_room(privileged=privileged):
                await _send_json(send, 503, _BUSY, close=True, reason="spool fds")
                return
            try:
                fd, path_on_disk = tempfile.mkstemp(prefix="sp-upload-")
                os.close(fd)
            except OSError as exc:
                if getattr(exc, "errno", None) in {errno.ENOSPC, errno.EMFILE, errno.ENFILE}:
                    await _send_json(send, 503, _BUSY, close=True, reason="temp file")
                    return
                raise
            note_spool_fd()
            held_spool = True
            with open(path_on_disk, "wb") as out:
                while True:
                    message = await _next_message(permit, receive, clock)
                    if _too_slow(message):
                        # Free the slot and the temp file before the 408, so the retry
                        # is not waiting on this request and a crash cannot keep the fd.
                        permit.release()
                        if held_spool:
                            from host.core.http_limits import release_spool_fd
                            release_spool_fd()
                            held_spool = False
                        if path_on_disk is not None:
                            try:
                                os.unlink(path_on_disk)
                            except OSError:
                                pass
                            path_on_disk = None
                        await _send_json(send, 408, _TOO_SLOW, close=True)
                        return
                    if message == "busy":
                        await _send_json(send, 503, _BUSY, close=True, reason="upload slots")
                        return
                    if message.get("type") != "http.request":
                        break
                    piece = message.get("body") or b""
                    view = memoryview(piece)
                    offset = 0
                    while offset < len(view):
                        if declared is not None and total >= declared:
                            overflow = True
                            break
                        room = cap + 1 - total
                        if room <= 0:
                            break
                        size = min(_CHUNK, len(view) - offset, room)
                        if declared is not None:
                            size = min(size, declared - total)
                        if size <= 0:
                            break
                        out.write(view[offset:offset + size])
                        _note_written(size)
                        _note_buffered(size)
                        total += size
                        offset += size
                        clock.credit(size)
                    del view
                    del piece
                    if total > cap or not message.get("more_body"):
                        break
                    if declared is not None and total >= declared and (message.get("more_body") or offset < len(piece)):
                        overflow = True
                        break
            if total > cap:
                await _send_json(send, 413, too_large_detail(cap), close=True)
                return
            # A short body, or one padded with the next request, is 400. A diag body
            # that is already complete and not JSON is 422 now, so the route does not
            # have to read it again. Extra bytes h11 has already taken off this body
            # can still become uvicorn's own 400.
            sample = b""
            if declared is not None and total <= _DIAG_LIE_MAX:
                sample = _read_file(path_on_disk)
            mismatch = _content_length_mismatch(headers.get("content-length"), total)
            padded = declared is not None and total == declared and _pipelined_body(sample[:65536])
            if padded or (mismatch is not None and (declared is None or total < declared)):
                await _send_json(send, 400, mismatch or "Content-Length does not match the body.", close=True)
                return
            if (
                kind == "diag"
                and declared is not None
                and declared <= _DIAG_LIE_MAX
                and total >= declared
                and (overflow or _diag_body_is_a_lie(sample))
            ):
                await _send_json(send, 422, "diag batch must be JSON", close=True)
                return
            permit.release()
            replay_from = open(path_on_disk, "rb")

            async def send_closed(message):
                if declared is not None and message.get("type") == "http.response.start":
                    headers_out = list(message.get("headers") or [])
                    if not any(key.lower() == b"connection" for key, _value in headers_out):
                        headers_out.append((b"connection", b"close"))
                    message = {**message, "headers": headers_out}
                await send(message)

            async def replay():
                data = replay_from.read(_CHUNK)
                _note_buffered(len(data))
                if not data:
                    return {"type": "http.request", "body": b"", "more_body": False}
                peek = replay_from.read(1)
                if peek:
                    replay_from.seek(-1, os.SEEK_CUR)
                    more = True
                else:
                    more = False
                return {"type": "http.request", "body": data, "more_body": more}

            try:
                await self.app(scope, replay, send_closed)
            finally:
                replay_from.close()
        finally:
            permit.release()
            if held_spool:
                from host.core.http_limits import release_spool_fd
                release_spool_fd()
            if path_on_disk is not None:
                try:
                    os.unlink(path_on_disk)
                except OSError:
                    pass

    async def _forward_idle(self, scope, receive, send) -> None:
        """A body with no upload cap still cannot sit forever, and still counts once it is slow."""
        permit = self._permit(scope, interfaces=self._interface_set())
        clock = self._clock_for(scope, None)
        queued: list = []
        try:
            first = await _next_message(permit, receive, clock)
            if first == "busy":
                await _send_json(send, 503, _BUSY, close=True, reason="upload slots")
                return
            if _too_slow(first):
                await _send_json(send, 408, _TOO_SLOW, close=True)
                return
            if first.get("body"):
                clock.credit(len(first.get("body") or b""))
            queued.append(first)

            async def wrapped():
                if queued:
                    return queued.pop(0)
                nxt = await _next_message(permit, receive, clock)
                if nxt == "busy" or _too_slow(nxt):
                    return {"type": "http.disconnect"}
                if isinstance(nxt, dict) and nxt.get("body"):
                    clock.credit(len(nxt.get("body") or b""))
                return nxt

            await self.app(scope, wrapped, send)
        finally:
            permit.release()

    async def _small_body(self, scope, receive, send) -> None:
        """Cap JSON and form bodies. A stall is closed here, not left inside the app."""
        detail = too_large_detail(_JSON_CAP, kind="request")
        headers = _header_map(scope)
        from host.core.limits import content_length_over_cap

        if content_length_over_cap(headers.get("content-length"), _JSON_CAP):
            await _send_json(send, 413, detail, close=True)
            return
        declared_n = _announced_length(headers.get("content-length"))
        if self._tunnel_role(scope) == "redeem" and declared_n is not None and declared_n > tunnel_redeem_bytes():
            await _send_json(send, 413, too_large_detail(tunnel_redeem_bytes()), close=True)
            return
        if self._unsigned_tunnel(scope) and declared_n is not None and declared_n > tunnel_unauth_bytes():
            await _send_json(send, 413, too_large_detail(tunnel_unauth_bytes()), close=True)
            return
        permit = self._permit(scope, interfaces=self._interface_set())
        pieces: list[bytes] = []
        total = 0
        clock = self._clock_for(scope, declared_n)
        try:
            while True:
                message = await _next_message(permit, receive, clock)
                if _too_slow(message):
                    await _send_json(send, 408, _TOO_SLOW, close=True)
                    return
                if message == "busy":
                    await _send_json(send, 503, _BUSY, close=True, reason="upload slots")
                    return
                if message.get("type") != "http.request":
                    break
                piece = message.get("body") or b""
                if declared_n is not None and total >= declared_n:
                    break
                if declared_n is not None and total + len(piece) > declared_n:
                    piece = piece[: declared_n - total]
                total += len(piece)
                if total > _JSON_CAP:
                    await _send_json(send, 413, detail, close=True)
                    return
                if piece:
                    pieces.append(piece)
                    clock.credit(len(piece))
                if not message.get("more_body"):
                    break
                if declared_n is not None and total >= declared_n:
                    break
        finally:
            permit.release()
        if declared_n is not None and total < declared_n:
            await _send_json(send, 400, "Content-Length does not match the body.", close=True)
            return
        blob = b"".join(pieces)
        sent = False

        async def replay():
            nonlocal sent
            if sent:
                return {"type": "http.request", "body": b"", "more_body": False}
            sent = True
            return {"type": "http.request", "body": blob, "more_body": False}

        await self.app(scope, replay, send)


class UploadCapMiddleware:
    def __init__(self, app, authorize=None, denial=None, tunnel_port: int | None = None, host_port: int | None = None, interfaces=None, desktop_port: int | None = None) -> None:
        self.app = UploadCap(
            app, authorize=authorize, denial=denial, tunnel_port=tunnel_port, host_port=host_port,
            interfaces=interfaces, desktop_port=desktop_port,
        )

    async def __call__(self, scope, receive, send) -> None:
        await self.app(scope, receive, send)


def install_upload_guard(app, authorize=None, denial=None, tunnel_port: int | None = None, host_port: int | None = None, interfaces=None, desktop_port: int | None = None) -> None:
    app.add_middleware(
        UploadCapMiddleware,
        authorize=authorize, denial=denial, tunnel_port=tunnel_port, host_port=host_port,
        interfaces=interfaces, desktop_port=desktop_port,
    )
