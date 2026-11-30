"""Open and close the extra LAN socket while the host is running.

``NetworkManager`` only decides the bind list. This module is what actually
listens on the chosen private address, and what stops listening when LAN
mode is turned off.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Optional

from host.core.ports import PortError, bind_host_socket

_log = logging.getLogger("starparty.host")


def _on_running_loop(loop: asyncio.AbstractEventLoop) -> bool:
    try:
        return asyncio.get_running_loop() is loop
    except RuntimeError:
        return False


def _close_listener_now(owned, sock, server, host: str, port: int) -> None:
    target = owned
    if target is None and server is not None:
        for candidate in list(getattr(server, "servers", []) or []):
            for existing in list(getattr(candidate, "sockets", None) or []):
                try:
                    bound = existing.getsockname()
                except OSError:
                    continue
                if bound[:2] == (host, port):
                    target = candidate
                    break
            if target is not None:
                break
    if target is not None:
        try:
            target.close()
        except Exception:
            pass
        servers = getattr(server, "servers", None)
        if servers is not None and target in servers:
            servers.remove(target)
    if sock is not None:
        try:
            sock.close()
        except OSError:
            pass


class LanListener:
    """Keep one listening socket in step with ``network.bind_addresses()``."""

    def __init__(self, state, server=None) -> None:
        self._state = state
        self._server = server
        self._lock = threading.Lock()
        self._socks: dict[str, object] = {}
        self._owned: dict[str, object] = {}
        self._initial: set[str] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def install(self) -> None:
        self._take_origin()
        register = getattr(self._state.network, "on_change", None)
        if callable(register):
            register(self.on_change)
        self.on_change()

    def _take_origin(self) -> None:
        network = self._state.network
        take = getattr(network, "take_origin_socket", None)
        if not callable(take):
            return
        sock = take()
        if sock is None:
            return
        try:
            port = int(sock.getsockname()[1])
        except OSError:
            try:
                sock.close()
            except OSError:
                pass
            return
        try:
            sock.setblocking(False)
        except OSError:
            pass
        self._socks[("127.0.0.1", port)] = sock

    def handoff(self) -> list:
        """Sockets uvicorn should own from startup. Later binds are adopted."""
        with self._lock:
            self._initial = set(self._socks)
            return list(self._socks.values())

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        with self._lock:
            pending = [
                (key, sock)
                for key, sock in self._socks.items()
                if key not in self._initial and key not in self._owned
            ]
        for key, sock in pending:
            self._adopt_one(key, sock)

    def sockets(self) -> list:
        with self._lock:
            return list(self._socks.values())

    def on_change(self) -> None:
        wanted: dict[tuple[str, int], tuple[str, int]] = {}
        for host, port in self._state.network.bind_addresses():
            if host == "127.0.0.1" and int(port) == int(self._state.port):
                continue
            wanted[(host, int(port))] = (host, int(port))
        serving = getattr(self._state.network, "serving_origin", None)
        origin = serving() if callable(serving) else None
        if isinstance(origin, int) and origin not in {0, int(self._state.port)}:
            wanted[("127.0.0.1", origin)] = ("127.0.0.1", origin)
        with self._lock:
            for key in list(self._socks):
                if key not in wanted:
                    self._drop_locked(key)
            for key, (host, port) in wanted.items():
                if key in self._socks:
                    continue
                sock = None
                if host == "127.0.0.1":
                    take = getattr(self._state.network, "take_origin_socket", None)
                    if callable(take):
                        sock = take()
                if sock is None:
                    try:
                        sock = bind_host_socket(host, port, fallback=False)
                    except PortError:
                        raise
                    except OSError as exc:
                        raise PortError(
                            f"Cannot listen on {host}:{port}. {exc.strerror or exc}"
                        ) from exc
                try:
                    sock.setblocking(False)
                except OSError:
                    pass
                self._socks[key] = sock
                self._adopt_one(key, sock)

    def close(self) -> None:
        with self._lock:
            for host in list(self._socks):
                self._drop_locked(host)

    def _adopt_one(self, key: tuple[str, int], sock) -> None:
        loop = self._loop
        server = self._server
        if loop is None or server is None or not loop.is_running():
            return
        if key in self._owned or key in self._initial:
            return

        async def listen() -> None:
            config = server.config

            def create_protocol(_loop=None):
                return config.http_protocol_class(
                    config=config,
                    server_state=server.server_state,
                    app_state=server.lifespan.state,
                    _loop=_loop,
                )

            created = await loop.create_server(
                create_protocol,
                sock=sock,
                ssl=config.ssl,
                backlog=config.backlog,
            )
            server.servers.append(created)
            self._owned[key] = created

        try:
            asyncio.get_running_loop()
            on_loop = True
        except RuntimeError:
            on_loop = False
        if on_loop and asyncio.get_running_loop() is loop:
            loop.create_task(listen())
            return
        asyncio.run_coroutine_threadsafe(listen(), loop).result(timeout=5)

    def _drop_locked(self, key: tuple[str, int]) -> None:
        owned = self._owned.pop(key, None)
        sock = self._socks.pop(key, None)
        server = self._server
        loop = self._loop
        host, port = key

        async def shutdown() -> None:
            target = owned
            if target is None and server is not None:
                for candidate in list(getattr(server, "servers", []) or []):
                    for existing in list(getattr(candidate, "sockets", None) or []):
                        try:
                            bound = existing.getsockname()
                        except OSError:
                            continue
                        if bound[:2] == (host, port):
                            target = candidate
                            break
                    if target is not None:
                        break
            if target is not None:
                target.close()
                if server is not None and target in getattr(server, "servers", []):
                    server.servers.remove(target)
                await target.wait_closed()
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass

        if loop is not None and loop.is_running() and not _on_running_loop(loop):
            try:
                asyncio.run_coroutine_threadsafe(shutdown(), loop).result(timeout=5)
                return
            except RuntimeError:
                pass
            except TimeoutError:
                _log.warning("a listener on %s:%s did not close within 5s", host, port)
                return
        # Already on the loop thread (SIGTERM/Ctrl-C). Waiting on that loop
        # blocks until the timeout. Close the listener here instead.
        _close_listener_now(owned, sock, server, host, port)
