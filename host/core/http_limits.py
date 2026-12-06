"""Close a connection whose HTTP headers never finish, and cap open sockets.

The per-address cap is for a LAN peer. It is not applied on the tunnel origin port:
cloudflared and the host's browser are both 127.0.0.1, and the edge does not
forward a partial header. Loopback on the main port is also uncapped per address,
so the host's own browser is never refused. The header watchdog still runs on
every port, and again for each request on a kept-alive connection.

Every connection counts toward a global cap of the soft open-file limit minus 64.
Past that, the newest connections that have not finished their headers are closed
first. A reserve of those global slots is kept for loopback so the host page still
connects when the LAN is full.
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


def bind_connection_limits(state) -> None:
    """The live host state. The tunnel port is read from it on every connection."""
    global _limits_state
    _limits_state = state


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
    def __init__(self, protocol, key: str | None, loopback: bool, when: float) -> None:
        self.protocol = protocol
        self.key = key
        self.loopback = loopback
        self.when = when
        self.headed = False
        self.gone = False


class _OpenConnections:
    def __init__(self) -> None:
        self._sync = threading.Lock()
        self._items: list[_Tracked] = []
        self._by_key: dict[str, int] = {}

    def _live(self) -> list[_Tracked]:
        return [item for item in self._items if not item.gone]

    def add(self, protocol, local_port: int | None, peer: str) -> _Tracked | None:
        """Admit this connection, or return None when it must be closed."""
        loopback = _loopback(peer)
        capped = peer_cap_applies(local_port, peer)
        key = None if not capped else f"{local_port}|{address_key(peer)}"
        closing: list[_Tracked] = []
        admitted: _Tracked | None = None
        with self._sync:
            if key is not None and self._by_key.get(key, 0) >= conn_per_address():
                refused = True
            else:
                refused = False
                room = max(0, global_connection_cap() - loopback_reserve())
                if not loopback and len([item for item in self._live() if not item.loopback]) >= room:
                    victim = self._pick_locked(prefer_non_loopback=True)
                    if victim is not None:
                        self._drop_locked(victim)
                        closing.append(victim)
                    if len([item for item in self._live() if not item.loopback]) >= room:
                        refused = True
                if not refused:
                    while len(self._live()) >= global_connection_cap():
                        victim = self._pick_locked(prefer_non_loopback=not loopback)
                        if victim is None:
                            refused = True
                            break
                        self._drop_locked(victim)
                        closing.append(victim)
                if not refused:
                    admitted = _Tracked(protocol, key, loopback, time.monotonic())
                    self._items.append(admitted)
                    if key is not None:
                        self._by_key[key] = self._by_key.get(key, 0) + 1
        for victim in closing:
            self._close(victim)
        return admitted

    def _pick_locked(self, *, prefer_non_loopback: bool) -> _Tracked | None:
        victims = [item for item in self._live() if not item.headed]
        if prefer_non_loopback:
            non_loop = [item for item in victims if not item.loopback]
            if non_loop:
                victims = non_loop
        if not victims:
            return None
        return max(victims, key=lambda item: item.when)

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


_OPEN = _OpenConnections()


def reset_connection_caps() -> None:
    _OPEN.reset()


def connection_count(key: str) -> int:
    return _OPEN.count(key)


def connection_total() -> int:
    return _OPEN.total()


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
        cycle = self.cycle
        in_request = cycle is not None and not cycle.response_complete and self.headers is not None
        if in_request and not self._headers_done:
            self._headers_done = True
            if self._tracked is not None:
                _OPEN.mark_headed(self)
            self._cancel_timer()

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
