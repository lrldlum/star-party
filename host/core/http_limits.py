"""Close a connection whose HTTP headers never finish, and cap open sockets.

The per-address cap is for a LAN peer. It is not applied on the tunnel origin port:
cloudflared and the host's browser are both 127.0.0.1, and the edge does not
forward a partial header. Loopback on the main port is also uncapped per address,
so the host's own browser is never refused. The header watchdog still runs on
every port, and again for each request on a kept-alive connection.

Every connection counts toward a global cap of the soft open-file limit minus 64,
and so does each upload temp file. Past that, the oldest connection that has not
finished its headers is closed first. A reserve of those slots is kept for
loopback on the main port only, so cloudflared cannot spend it. The tunnel origin
has its own ceiling, well below the global cap. A kept-alive connection is
unheaded again after each response, so an idle one can be closed.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import threading
import time
from collections import OrderedDict

from uvicorn.protocols.http.h11_impl import H11Protocol

from host.core.upload_guard import _loopback, address_key

_log = logging.getLogger("starparty.host")
_HEADER_IDLE_S = 10.0
_CONN_PER_ADDRESS = 32
_limits_state = None
_guest_authorize = None


def bind_connection_limits(state, authorize=None) -> None:
    """The live host state. The tunnel port is read from it on every connection.

    ``authorize`` says whether a bearer token or ``st_session`` cookie is a guest.
    It is a cached hash or HMAC check, not a database query. A missing callback
    does not treat every bearer as signed in. Passing it as None keeps a
    callback already installed for this same state, so ``serve`` does not forget
    the one ``create_app`` registered. ``bind_connection_limits(None)`` clears both.
    """
    global _limits_state, _guest_authorize
    if state is None:
        _limits_state = None
        _guest_authorize = None
        clear_guest_cache()
        return
    same = _limits_state is state
    _limits_state = state
    if authorize is not None:
        _guest_authorize = authorize
    elif not same:
        _guest_authorize = None
    clear_guest_cache()


def header_idle_s() -> float:
    raw = os.environ.get("STARPARTY_HEADER_IDLE_S")
    if raw:
        try:
            return max(0.05, float(raw))
        except ValueError:
            pass
    return _HEADER_IDLE_S


def conn_per_address() -> int:
    raw = os.environ.get("STARPARTY_CONN_PER_ADDRESS")
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return _CONN_PER_ADDRESS


def ingest_fd_reserve() -> int:
    """Handles ingest workers, the spool, sqlite and logs need, kept out of the connection budget.

    Derived from INGEST_WORKERS: each worker opens the light, its sidecar, the manifest and a
    database connection, plus a few for sqlite and the log. STARPARTY_INGEST_FD_RESERVE overrides it.
    """
    raw = os.environ.get("STARPARTY_INGEST_FD_RESERVE")
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    try:
        workers = max(1, int(os.environ.get("INGEST_WORKERS", "2")))
    except ValueError:
        workers = 2
    return workers * 4 + 8


def global_connection_cap() -> int:
    """Soft open-file limit, minus 64, minus the ingest and database reserve.

    STARPARTY_CONN_GLOBAL is the connection budget itself (tests pin it). The default
    leaves room for ingest workers, spool files, sqlite and logs so a full socket table
    cannot make an already-accepted frame fail to open.
    """
    raw = os.environ.get("STARPARTY_CONN_GLOBAL")
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    try:
        import resource
        soft, _hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft == resource.RLIM_INFINITY:
            soft = 4096
        return max(16, int(soft) - 64 - ingest_fd_reserve())
    except Exception:
        return 192


def fd_headroom() -> int:
    """How many more descriptors this process can open. Cheap: one readdir of /proc/self/fd."""
    try:
        import resource
        soft, _hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft == resource.RLIM_INFINITY:
            soft = 4096
        soft_n = int(soft)
    except Exception:
        return 10_000
    try:
        used = len(os.listdir("/proc/self/fd"))
    except OSError:
        used = connection_total() + spool_fd_count()
    return soft_n - used


def fd_headroom_ok() -> bool:
    """True when an upload can be accepted and still leave the ingest reserve free."""
    return fd_headroom() > ingest_fd_reserve()


def loopback_reserve() -> int:
    raw = os.environ.get("STARPARTY_CONN_LOOPBACK_RESERVE")
    cap = global_connection_cap()
    if raw:
        try:
            return max(0, min(cap, int(raw)))
        except ValueError:
            pass
    return min(16, max(1, cap // 8))


def tunnel_connection_cap() -> int:
    """HTTP connections the tunnel origin may hold.

    Derived from the open-file budget so 40 guests each have a poll, an upload
    and a keep-alive. STARPARTY_TUNNEL_CONN_CAP overrides it. Websockets are not
    part of this ceiling.
    """
    raw = os.environ.get("STARPARTY_TUNNEL_CONN_CAP")
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return max(32, global_connection_cap() - loopback_reserve())


def tunnel_redeem_share() -> int:
    """Connections kept for POST /host/api/public/redeem. Not the signed-guest reserve."""
    cap = tunnel_connection_cap()
    raw = os.environ.get("STARPARTY_TUNNEL_REDEEM_CONNS")
    if raw is not None and raw.strip() != "":
        try:
            wanted = max(0, int(raw))
        except ValueError:
            wanted = 0
        return max(0, min(wanted, max(0, cap - 1)))
    if cap < 16:
        return 0
    return min(4, max(1, cap // 32))


def tunnel_auth_reserve() -> int:
    """Signed-guest HTTP connections (poll, upload, keep-alive). Not redeem, not unsigned.

    A ceiling under 16 keeps half for guests so the small socket tests still fit.
    Otherwise plan for 48 guests times 3 HTTP connections, leaving the rest unsigned.
    """
    cap = tunnel_connection_cap()
    raw = os.environ.get("STARPARTY_TUNNEL_AUTH_CONNS")
    if raw is not None and raw.strip() != "":
        try:
            wanted = max(0, int(raw))
        except ValueError:
            wanted = 0
        return max(0, min(wanted, max(0, cap - 1)))
    if cap < 16:
        return max(1, cap // 2)
    redeem = tunnel_redeem_share()
    room = max(0, cap - redeem - max(8, cap // 8))
    return max(1, min(48 * 3, room, cap - 1))


def tunnel_unsigned_share() -> int:
    cap = tunnel_connection_cap()
    return max(0, cap - tunnel_auth_reserve() - tunnel_redeem_share())


def admission_plan() -> dict:
    """The shares in DESIGN.md section 3.13. Tests read this instead of a second copy."""
    return {
        "global": global_connection_cap(),
        "loopback_reserve": loopback_reserve(),
        "tunnel": tunnel_connection_cap(),
        "signed": tunnel_auth_reserve(),
        "redeem": tunnel_redeem_share(),
        "unsigned": tunnel_unsigned_share(),
        "ws_signed": ws_cap(),
        "ws_pending": ws_pending_cap(),
        "ws_auth_window_s": ws_auth_window_s(),
    }


def ws_cap() -> int:
    """Signed-in party sockets. Separate from the tunnel HTTP ceiling, and at least 40."""
    raw = os.environ.get("STARPARTY_WS_CAP")
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return max(48, min(256, global_connection_cap() // 2))


def ws_pending_cap() -> int:
    """Sockets waiting for a first-frame token. They are not signed-in guests."""
    raw = os.environ.get("STARPARTY_WS_PENDING_CAP")
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    return 64


def ws_pending_per_ip() -> int:
    raw = os.environ.get("STARPARTY_WS_PENDING_PER_IP")
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return 8


def ws_auth_window_s() -> float:
    raw = os.environ.get("STARPARTY_WS_AUTH_WINDOW_S")
    if raw:
        try:
            return max(0.2, float(raw))
        except ValueError:
            pass
    return 4.0


def ws_unauth_cap() -> int:
    """Old name. Pending sign-in sockets use ws_pending_cap."""
    return ws_pending_cap()


def _token_from_headers(headers) -> str | None:
    cookie = ""
    auth = ""
    for key, value in headers or []:
        name = key.decode("latin1").lower() if isinstance(key, bytes) else str(key).lower()
        text = value.decode("latin1") if isinstance(value, bytes) else str(value)
        if name == "cookie":
            cookie = text
        elif name == "authorization":
            auth = text
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
        if token:
            return token
    for part in cookie.split(";"):
        part = part.strip()
        if part.startswith("st_session="):
            token = part.split("=", 1)[1].strip()
            if token:
                return token
    return None


_guest_cache: OrderedDict[tuple, bool] = OrderedDict()
_GUEST_CACHE_MAX = 256


def clear_guest_cache() -> None:
    _guest_cache.clear()


def guest_token_ok(token: str | None, authorize) -> bool:
    """True only when this token is a signed-in guest.

    A present ``Authorization`` header is not enough. The answer is cached by
    token hash and checked once per connection, not on every body chunk. With
    no checker, a bearer is unsigned: tests pass a checker, and the host passes
    the invite-hash / JWT check.
    """
    if not token or authorize is None:
        return False
    try:
        digest = hashlib.sha256(token.encode("utf-8", "surrogateescape")).digest()
    except Exception:
        return False
    key = (id(authorize), digest)
    hit = _guest_cache.get(key)
    if hit is not None:
        _guest_cache.move_to_end(key)
        return hit
    try:
        ok = bool(authorize(token))
    except Exception:
        ok = False
    _guest_cache[key] = ok
    while len(_guest_cache) > _GUEST_CACHE_MAX:
        _guest_cache.popitem(last=False)
    return ok


def _token_is_guest(token: str | None) -> bool:
    return guest_token_ok(token, _guest_authorize)


def _conn_id_from_scope(scope) -> str | None:
    """The connection id we stamped. A client-sent value does not win if both are present."""
    found = None
    for key, value in (scope or {}).get("headers") or []:
        name = key.decode("latin-1").lower() if isinstance(key, bytes) else str(key).lower()
        if name != "x-sp-conn":
            continue
        text = value.decode("latin-1") if isinstance(value, bytes) else str(value)
        if text:
            found = text
    return found


def promote_socket(scope, token: str | None) -> bool:
    """The party handler decoded ``{type:auth}``. Count this socket as signed in.

    A missing connection id means this process is not enforcing the cap (the
    cloud tests). A present id that is still pending is promoted, or refused
    when the signed socket cap is full.
    """
    conn_id = _conn_id_from_scope(scope)
    if conn_id is None:
        return True
    if not token or not _token_is_guest(token):
        return False
    return _OPEN.promote_by_conn_id(conn_id, token)


def _live_port(name: str) -> int | None:
    state = _limits_state
    if state is None:
        return None
    value = getattr(state, name, None)
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _port_is(name: str, local_port: int | None) -> bool:
    if local_port is None:
        return False
    found = _live_port(name)
    return found is not None and local_port == found


def _main_loopback(local_port: int | None, peer: str) -> bool:
    """Loopback on the host's own port. The tunnel origin is not this."""
    return _port_is("port", local_port) and not _port_is("tunnel_origin_port", local_port) and _loopback(peer)


def peer_cap_applies(local_port: int | None, peer: str) -> bool:
    """False on the tunnel origin, and for loopback on the main port.

    With no host state bound, every peer is capped. That is how the LAN test runs.
    """
    if _limits_state is None or local_port is None:
        return True
    tunnel = _live_port("tunnel_origin_port")
    if tunnel is not None and local_port == tunnel:
        return False
    host = _live_port("port")
    if host is not None and local_port == host and _loopback(peer):
        return False
    return True


class _Tracked:
    def __init__(self, protocol, key: str | None, *, main_loopback: bool, on_tunnel: bool, when: float, role: str, peer: str) -> None:
        self.protocol = protocol
        self.key = key
        self.main_loopback = main_loopback
        self.on_tunnel = on_tunnel
        self.when = when
        self.activity = when
        self.role = role
        self.peer = peer
        self.headed = False
        self.gone = False
        self.websocket = False
        self.ws_pending = False
        self.authenticated = False
        self.guest_key: str | None = None
        self.conn_id: str | None = None


class _OpenConnections:
    def __init__(self) -> None:
        self._sync = threading.Lock()
        self._items: list[_Tracked] = []
        self._by_key: dict[str, int] = {}
        self._spool = 0

    def _live(self) -> list[_Tracked]:
        return [item for item in self._items if not item.gone]

    def _used_locked(self) -> int:
        """Sockets plus temp files. Each stalled body holds both."""
        return len(self._live()) + self._spool

    def _limit_locked(self, main_loopback: bool) -> int:
        cap = global_connection_cap()
        if main_loopback:
            return cap
        return max(0, cap - loopback_reserve())

    def add(self, protocol, local_port: int | None, peer: str) -> _Tracked | None:
        """Admit this connection, or return None when it must be closed."""
        on_tunnel = _port_is("tunnel_origin_port", local_port)
        main_loopback = _main_loopback(local_port, peer)
        capped = peer_cap_applies(local_port, peer)
        key = None if not capped else f"{local_port}|{address_key(peer)}"
        closing: list[_Tracked] = []
        admitted: _Tracked | None = None
        with self._sync:
            if key is not None and self._by_key.get(key, 0) >= conn_per_address():
                pass
            else:
                if on_tunnel:
                    while self._tunnel_count_locked() >= tunnel_connection_cap():
                        victim = self._oldest_locked(on_tunnel=True)
                        if victim is None:
                            break
                        self._drop_locked(victim)
                        closing.append(victim)
                over_tunnel = on_tunnel and self._tunnel_count_locked() >= tunnel_connection_cap()
                if not over_tunnel:
                    if self._used_locked() >= self._limit_locked(main_loopback):
                        victim = self._oldest_locked(spare_main=True)
                        if victim is not None:
                            self._drop_locked(victim)
                            closing.append(victim)
                    if self._used_locked() < self._limit_locked(main_loopback):
                        now = time.monotonic()
                        role = "host" if main_loopback else ("unsigned" if on_tunnel else "lan")
                        admitted = _Tracked(
                            protocol, key, main_loopback=main_loopback, on_tunnel=on_tunnel,
                            when=now, role=role, peer=peer,
                        )
                        self._items.append(admitted)
                        if key is not None:
                            self._by_key[key] = self._by_key.get(key, 0) + 1
        for victim in closing:
            self._close(victim)
        return admitted

    def _tunnel_count_locked(self) -> int:
        """HTTP connections on the origin. A party websocket is not one of them."""
        return sum(1 for item in self._live() if item.on_tunnel and not item.websocket)

    def _oldest_locked(self, *, on_tunnel: bool = False, spare_main: bool = False) -> _Tracked | None:
        """Idle connections only. Unsigned first, by last activity. A party socket stays.

        A signed keep-alive is closed only after every unsigned and redeem idle connection is gone.
        """
        victims = [item for item in self._live() if not item.headed and not item.websocket]
        if on_tunnel:
            victims = [item for item in victims if item.on_tunnel]
        if spare_main:
            others = [item for item in victims if not item.main_loopback]
            if others:
                victims = others
        unsigned = [item for item in victims if item.role == "unsigned"]
        if unsigned:
            return min(unsigned, key=lambda item: item.activity)
        redeem = [item for item in victims if item.role == "redeem"]
        if redeem:
            return min(redeem, key=lambda item: item.activity)
        signed = [item for item in victims if item.role == "signed"]
        if signed:
            return min(signed, key=lambda item: item.activity)
        if not victims:
            return None
        return min(victims, key=lambda item: item.activity)

    def touch(self, protocol) -> None:
        with self._sync:
            item = self._find_locked(protocol)
            if item is not None:
                item.activity = time.monotonic()

    def _close(self, item: _Tracked) -> None:
        protocol = item.protocol
        scope = getattr(protocol, "scope", None)
        if isinstance(scope, dict):
            scope.setdefault("state", {})["sp_refused"] = True
        transport = getattr(protocol, "transport", None)
        if transport is None:
            return
        try:
            transport.close()
        except Exception:
            return

    def mark_headed(self, protocol) -> None:
        with self._sync:
            for item in self._items:
                if item.protocol is protocol and not item.gone:
                    item.headed = True
                    return

    def mark_unheaded(self, protocol) -> None:
        """The response is done. An idle keep-alive can be closed if the cap is full.

        A websocket stays. It is not an idle HTTP keep-alive.
        """
        with self._sync:
            for item in self._items:
                if item.protocol is protocol and not item.gone:
                    if item.websocket:
                        item.headed = True
                        return
                    item.headed = False
                    return

    def _count_role_locked(self, role: str) -> int:
        return sum(1 for item in self._live() if item.on_tunnel and not item.websocket and item.role == role)

    def note_tunnel_auth(self, protocol, role: str) -> bool:
        """Classify a tunnel HTTP connection. False when this one is past its share.

        ``role`` is ``signed``, ``redeem`` or ``unsigned``. Unclassified connections
        already count as unsigned. Redeem does not use the signed-guest reserve.
        A ceiling under 16 still allows one redeem so a guest can sign in.
        When that share is full, the oldest redeem is closed so a new guest can
        still sign in. A signed guest is never the one closed for that.
        """
        closing: list[_Tracked] = []
        with self._sync:
            item = self._find_locked(protocol)
            if item is None or item.gone or not item.on_tunnel or item.websocket:
                ok = True
            else:
                item.role = role if role in {"signed", "redeem", "unsigned"} else "unsigned"
                item.authenticated = item.role == "signed"
                item.activity = time.monotonic()
                ok = True
                if item.role == "unsigned" and self._count_role_locked("unsigned") > tunnel_unsigned_share():
                    ok = False
                elif item.role == "redeem":
                    limit = tunnel_redeem_share() or 1
                    while self._count_role_locked("redeem") > limit:
                        others = [
                            other for other in self._live()
                            if other is not item and other.role == "redeem" and not other.websocket
                        ]
                        if not others:
                            ok = False
                            break
                        oldest = min(others, key=lambda other: other.activity)
                        self._drop_locked(oldest)
                        closing.append(oldest)
        for victim in closing:
            self._close(victim)
        return ok

    def _claim_signed_socket_locked(self, item: _Tracked, token: str, closing: list[_Tracked]) -> bool:
        same = [
            other for other in self._live()
            if other is not item and other.websocket and other.authenticated and other.guest_key == token
        ]
        signed = sum(1 for other in self._live() if other.websocket and other.authenticated)
        if signed - len(same) >= ws_cap():
            return False
        for other in same:
            self._drop_locked(other)
            closing.append(other)
        item.websocket = True
        item.ws_pending = False
        item.headed = True
        item.authenticated = True
        item.role = "signed"
        item.guest_key = token
        item.activity = time.monotonic()
        return True

    def begin_websocket(self, protocol, token: str | None, valid: bool) -> bool:
        """A validated token takes a guest socket. Anything else waits in the pending pool.

        A second socket for the same guest replaces the older one. Pending sockets
        do not count as signed-in, and a full pending pool closes the oldest pending
        socket instead of a live guest.
        """
        closing: list[_Tracked] = []
        with self._sync:
            item = self._find_locked(protocol)
            if item is None or item.gone:
                return False
            if valid and token:
                ok = self._claim_signed_socket_locked(item, token, closing)
            else:
                pending = [other for other in self._live() if other.ws_pending and other is not item]
                while pending and len(pending) >= ws_pending_cap():
                    oldest = min(pending, key=lambda other: other.activity)
                    self._drop_locked(oldest)
                    closing.append(oldest)
                    pending = [other for other in pending if other is not oldest]
                if not _loopback(item.peer):
                    same_ip = [other for other in pending if other.peer == item.peer]
                    while len(same_ip) >= ws_pending_per_ip():
                        oldest = min(same_ip, key=lambda other: other.activity)
                        self._drop_locked(oldest)
                        closing.append(oldest)
                        same_ip = [other for other in same_ip if other is not oldest]
                        pending = [other for other in pending if other is not oldest]
                item.websocket = True
                item.ws_pending = True
                item.headed = True
                item.authenticated = False
                item.role = "unsigned"
                item.guest_key = None
                item.activity = time.monotonic()
                ok = True
        for victim in closing:
            self._close(victim)
        return ok

    def promote_websocket(self, protocol, token: str) -> bool:
        """The first frame carried a valid guest token. Count this socket as signed in."""
        closing: list[_Tracked] = []
        with self._sync:
            item = self._find_locked(protocol)
            if item is None or item.gone or not item.websocket:
                return False
            ok = self._claim_signed_socket_locked(item, token, closing)
        for victim in closing:
            self._close(victim)
        return ok

    def promote_by_conn_id(self, conn_id: str, token: str) -> bool:
        closing: list[_Tracked] = []
        with self._sync:
            item = next((one for one in self._live() if one.conn_id == conn_id), None)
            if item is None or item.gone or not item.websocket:
                return False
            if item.authenticated and item.guest_key == token:
                return True
            ok = self._claim_signed_socket_locked(item, token, closing)
        for victim in closing:
            self._close(victim)
        return ok

    def _find_locked(self, protocol) -> _Tracked | None:
        for item in self._items:
            if item.protocol is protocol and not item.gone:
                return item
        return None

    def spool_room(self, *, privileged: bool) -> bool:
        with self._sync:
            return self._used_locked() < self._limit_locked(privileged)

    def note_spool_fd(self) -> None:
        with self._sync:
            self._spool += 1

    def release_spool_fd(self) -> None:
        with self._sync:
            self._spool = max(0, self._spool - 1)

    def spool_fds(self) -> int:
        with self._sync:
            return self._spool

    def drop(self, protocol) -> None:
        with self._sync:
            for item in list(self._items):
                if item.protocol is protocol:
                    self._drop_locked(item)

    def _drop_locked(self, item: _Tracked) -> None:
        if item.gone:
            return
        item.gone = True
        if item in self._items:
            self._items.remove(item)
        if item.key is not None:
            left = self._by_key.get(item.key, 0) - 1
            if left <= 0:
                self._by_key.pop(item.key, None)
            else:
                self._by_key[item.key] = left

    def count(self, key: str) -> int:
        with self._sync:
            return self._by_key.get(key, 0)

    def total(self) -> int:
        with self._sync:
            return len(self._live())

    def reset(self) -> None:
        with self._sync:
            for item in self._items:
                item.gone = True
            self._items.clear()
            self._by_key.clear()
            self._spool = 0


_OPEN = _OpenConnections()


def reset_connection_caps() -> None:
    _OPEN.reset()
    clear_guest_cache()


def connection_count(key: str) -> int:
    return _OPEN.count(key)


def connection_total() -> int:
    return _OPEN.total()


def spool_room(*, privileged: bool) -> bool:
    return _OPEN.spool_room(privileged=privileged)


def note_spool_fd() -> None:
    _OPEN.note_spool_fd()


def release_spool_fd() -> None:
    _OPEN.release_spool_fd()


def spool_fd_count() -> int:
    return _OPEN.spool_fds()


class HeaderWatchProtocol(H11Protocol):
    """H11, a per-request header deadline, and the open-connection caps."""

    def connection_made(self, transport) -> None:  # type: ignore[override]
        super().connection_made(transport)
        peer = self.client[0] if self.client else "unknown"
        local = self.server[1] if self.server else None
        self._headers_done = False
        self._timer: asyncio.TimerHandle | None = None
        self._tracked = _OPEN.add(self, local, peer)
        if self._tracked is None:
            transport.close()
            return
        self._arm_header_timer()

    def data_received(self, data: bytes) -> None:
        super().data_received(data)
        _OPEN.touch(self)
        self._classify_tunnel()
        cycle = self.cycle
        in_request = cycle is not None and not cycle.response_complete and self.headers is not None
        if in_request and not self._headers_done:
            self._headers_done = True
            if self._tracked is not None:
                _OPEN.mark_headed(self)
            self._cancel_timer()

    def eof_received(self) -> bool | None:  # type: ignore[override]
        """A client that stops after a short body still gets 400, and the write side stays up to send it.

        An idle keep-alive is closed normally. Feeding h11 the EOF here wedges the loop.
        """
        cycle = self.cycle
        if cycle is not None and not cycle.response_complete:
            cycle.more_body = False
            cycle.message_event.set()
            return True
        return None

    def handle_websocket_upgrade(self, event) -> None:  # type: ignore[override]
        # uvicorn upgrades before a request cycle exists, so the header timer
        # would otherwise close the party socket at the header deadline.
        self._headers_done = True
        self._cancel_timer()
        token = _token_from_headers(getattr(self, "headers", None))
        valid = _token_is_guest(token)
        if not _OPEN.begin_websocket(self, token, valid):
            transport = self.transport
            if transport is not None:
                transport.close()
            return
        # The party handler promotes a pending socket after the server has
        # inflated {type:auth}. A raw frame parse cannot see through
        # permessage-deflate (RSV1). This id is how that handler finds us.
        conn_id = os.urandom(8).hex()
        # A client-sent X-SP-Conn must not be the id we look up. Drop every inbound one first.
        kept = []
        for pair in getattr(self, "headers", None) or []:
            name = pair[0].decode("latin-1").lower() if isinstance(pair[0], bytes) else str(pair[0]).lower()
            if name != "x-sp-conn":
                kept.append(pair)
        self.headers = kept + [(b"x-sp-conn", conn_id.encode())]
        if self._tracked is not None:
            self._tracked.conn_id = conn_id
        super().handle_websocket_upgrade(event)
        transport = self.transport
        if transport is None:
            return
        new = transport.get_protocol()
        if new is None or new is self:
            return
        original = new.connection_lost

        def _lost(exc, _owner=self, _original=original):
            _OPEN.drop(_owner)
            return _original(exc)

        new.connection_lost = _lost
        if self._tracked is not None and self._tracked.ws_pending:
            # Backstop. The app closes a socket that never signs in; this
            # catches one that never reaches the handler.
            self.loop.call_later(ws_auth_window_s() + 1.0, lambda: self._pending_expired(new))

    def _pending_expired(self, protocol) -> None:
        item = self._tracked
        if item is None or item.gone or not item.ws_pending:
            return
        _log.info("closed a party socket that did not sign in")
        transport = getattr(protocol, "transport", None)
        if transport is not None:
            transport.close()

    def _classify_tunnel(self) -> None:
        if getattr(self, "_tunnel_seen", False):
            return
        headers = getattr(self, "headers", None)
        scope = getattr(self, "scope", None)
        if not headers or not scope or scope.get("type") != "http":
            return
        self._tunnel_seen = True
        local = self.server[1] if self.server else None
        if not _port_is("tunnel_origin_port", local):
            return
        if self._should_upgrade():
            return
        path = (scope.get("path") or "").rstrip("/")
        token = _token_from_headers(headers)
        if path == "/host/api/public/redeem":
            role = "redeem"
        elif _token_is_guest(token):
            role = "signed"
        else:
            role = "unsigned"
        if not _OPEN.note_tunnel_auth(self, role):
            # The app task has been scheduled and has not run yet. It answers 503.
            # Closing here used to race that task and surface as 500.
            scope.setdefault("state", {})["sp_refused"] = True
            _log.info("refused a %s tunnel connection past its share", role)

    def on_response_complete(self) -> None:
        super().on_response_complete()
        if self.transport is None or self.transport.is_closing():
            return
        cycle = self.cycle
        if cycle is not None and not cycle.response_complete:
            # A pipelined request was already parsed with this response.
            self._headers_done = True
            self._cancel_timer()
            return
        self._headers_done = False
        if self._tracked is not None and not self._tracked.websocket:
            _OPEN.mark_unheaded(self)
        self._arm_header_timer()

    def connection_lost(self, exc: Exception | None) -> None:
        self._cancel_timer()
        _OPEN.drop(self)
        self._tracked = None
        super().connection_lost(exc)

    def _arm_header_timer(self) -> None:
        self._cancel_timer()
        self._timer = self.loop.call_later(header_idle_s(), self._headers_too_slow)

    def _cancel_timer(self) -> None:
        timer = getattr(self, "_timer", None)
        if timer is not None:
            timer.cancel()
            self._timer = None

    def _headers_too_slow(self) -> None:
        self._timer = None
        if self._headers_done:
            return
        peer = self.client[0] if self.client else "unknown"
        _log.warning("closed a connection from %s whose headers did not finish", peer)
        transport = self.transport
        if transport is not None:
            transport.close()
