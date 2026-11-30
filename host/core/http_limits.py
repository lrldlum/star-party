"""Close a connection whose HTTP headers never finish, and cap open sockets per address.

uvicorn does not time out a partial request line. A few hundred of those hold file
descriptors until /api/me cannot accept another connection. This is a LAN or local
risk: the tunnel terminates at cloudflared, which already has its own header limits.
"""

from __future__ import annotations

import asyncio
import logging
import os

from uvicorn.protocols.http.h11_impl import H11Protocol

from host.core.upload_guard import address_key

_log = logging.getLogger("starparty.host")
_HEADER_IDLE_S = 10.0
_CONN_PER_ADDRESS = 32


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


class _OpenConnections:
    def __init__(self) -> None:
        self._counts: dict[str, int] = {}
        self._sync = __import__("threading").Lock()

    def admit(self, key: str) -> bool:
        with self._sync:
            if self._counts.get(key, 0) >= conn_per_address():
                return False
            self._counts[key] = self._counts.get(key, 0) + 1
            return True

    def release(self, key: str | None) -> None:
        if not key:
            return
        with self._sync:
            left = self._counts.get(key, 0) - 1
            if left <= 0:
                self._counts.pop(key, None)
            else:
                self._counts[key] = left

    def count(self, key: str) -> int:
        with self._sync:
            return self._counts.get(key, 0)

    def reset(self) -> None:
        with self._sync:
            self._counts.clear()


_OPEN = _OpenConnections()


def reset_connection_caps() -> None:
    _OPEN.reset()


def connection_count(key: str) -> int:
    return _OPEN.count(key)


class HeaderWatchProtocol(H11Protocol):
    """H11 plus a header-read deadline and a per-address cap on open connections."""

    def connection_made(self, transport) -> None:  # type: ignore[override]
        super().connection_made(transport)
        host = self.client[0] if self.client else "unknown"
        self._conn_key = address_key(host)
        self._headers_done = False
        self._timer: asyncio.TimerHandle | None = None
        if not _OPEN.admit(self._conn_key):
            self._conn_key = None
            transport.close()
            return
        self._timer = self.loop.call_later(header_idle_s(), self._headers_too_slow)

    def data_received(self, data: bytes) -> None:
        super().data_received(data)
        if self.headers is not None and not self._headers_done:
            self._headers_done = True
            self._cancel_timer()

    def connection_lost(self, exc: Exception | None) -> None:
        self._cancel_timer()
        key = getattr(self, "_conn_key", None)
        self._conn_key = None
        _OPEN.release(key)
        super().connection_lost(exc)

    def _cancel_timer(self) -> None:
        timer = getattr(self, "_timer", None)
        if timer is not None:
            timer.cancel()
            self._timer = None

    def _headers_too_slow(self) -> None:
        self._timer = None
        if self._headers_done:
            return
        peer = self._conn_key or "unknown"
        _log.warning("closed a connection from %s whose headers did not finish", peer)
        transport = self.transport
        if transport is not None:
            transport.close()
