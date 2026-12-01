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
import logging
import os
import threading
import time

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
    When it is omitted, any such token counts, which is how the socket tests run.
    """
    global _limits_state, _guest_authorize
    _limits_state = state
    _guest_authorize = authorize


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


def global_connection_cap() -> int:
    """Soft open-file limit, minus 64 for the spool, the database and ordinary files."""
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
        return max(16, int(soft) - 64)
    except Exception:
        return 192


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
    """How many cloudflared origin connections may be open at once.

    Well below the global cap, so a keep-alive crowd on the tunnel cannot
    crowd out the host page or a LAN guest.
    """
    raw = os.environ.get("STARPARTY_TUNNEL_CONN_CAP")
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return min(64, max(4, global_connection_cap() // 4))


def tunnel_auth_reserve() -> int:
    """Tunnel connections kept for a signed-in guest or a redeem. Unsigned diag cannot take them.

    A ceiling under 16 keeps no reserve unless STARPARTY_TUNNEL_AUTH_CONNS is set.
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
        return 0
    return min(8, cap // 4)


def ws_cap() -> int:
    """How many guest party sockets may stay open. Separate from the tunnel HTTP ceiling."""
    raw = os.environ.get("STARPARTY_WS_CAP")
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return 128


def ws_unauth_cap() -> int:
    raw = os.environ.get("STARPARTY_WS_UNAUTH_CAP")
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    return 8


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


def _token_is_guest(token: str | None) -> bool:
    if not token:
        return False
    check = _guest_authorize
    if check is None:
        return True
    try:
        return bool(check(token))
    except Exception:
        return False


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
    def __init__(self, protocol, key: str | None, *, main_loopback: bool, on_tunnel: bool, when: float) -> None:
        self.protocol = protocol
        self.key = key
        self.main_loopback = main_loopback
        self.on_tunnel = on_tunnel
        self.when = when
        self.headed = False
        self.gone = False
        self.websocket = False
        self.authenticated = False
        self.guest_key: str | None = None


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
                        admitted = _Tracked(
                            protocol, key, main_loopback=main_loopback, on_tunnel=on_tunnel, when=time.monotonic(),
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
        """The oldest connection that is between requests. An in-flight one, or a party socket, stays."""
        victims = [item for item in self._live() if not item.headed and not item.websocket]
        if on_tunnel:
            victims = [item for item in victims if item.on_tunnel]
        if spare_main:
            others = [item for item in victims if not item.main_loopback]
            if others:
                victims = others
        if not victims:
            return None
        return min(victims, key=lambda item: item.when)

    def _close(self, item: _Tracked) -> None:
        transport = getattr(item.protocol, "transport", None)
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

    def note_tunnel_auth(self, protocol, privileged: bool) -> bool:
        """False when an unsigned tunnel connection is past the share left for guests."""
        with self._sync:
            item = self._find_locked(protocol)
            if item is None or item.gone or not item.on_tunnel or item.websocket:
                return True
            item.authenticated = privileged
            if privileged:
                return True
            limit = tunnel_connection_cap() - tunnel_auth_reserve()
            unsigned = sum(
                1 for other in self._live()
                if other.on_tunnel and not other.websocket and not other.authenticated
            )
            return unsigned <= limit

    def begin_websocket(self, protocol, token: str | None, valid: bool) -> bool:
        """Claim a party socket. A second socket for the same guest is refused, and the first stays."""
        with self._sync:
            item = self._find_locked(protocol)
            if item is None or item.gone:
                return False
            if valid and token:
                for other in self._live():
                    if other.websocket and other.guest_key == token and other is not item:
                        return False
                if sum(1 for other in self._live() if other.websocket and other.authenticated) >= ws_cap():
                    return False
                item.websocket = True
                item.headed = True
                item.authenticated = True
                item.guest_key = token
                return True
            if sum(1 for other in self._live() if other.websocket and not other.authenticated) >= ws_unauth_cap():
                return False
            item.websocket = True
            item.headed = True
            item.authenticated = False
            return True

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
        self._classify_tunnel()
        cycle = self.cycle
        in_request = cycle is not None and not cycle.response_complete and self.headers is not None
        if in_request and not self._headers_done:
            self._headers_done = True
            if self._tracked is not None:
                _OPEN.mark_headed(self)
            self._cancel_timer()

    def handle_websocket_upgrade(self, event) -> None:  # type: ignore[override]
        token = _token_from_headers(getattr(self, "headers", None))
        valid = _token_is_guest(token)
        if not _OPEN.begin_websocket(self, token, valid):
            transport = self.transport
            if transport is not None:
                transport.close()
            return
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
        path = scope.get("path") or ""
        token = _token_from_headers(headers)
        privileged = path.rstrip("/") == "/host/api/public/redeem" or _token_is_guest(token)
        if not _OPEN.note_tunnel_auth(self, privileged):
            transport = self.transport
            if transport is not None:
                transport.close()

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
