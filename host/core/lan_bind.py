"""Open and close the extra LAN socket while the host is running.

``NetworkManager`` only decides the bind list. This module is what actually
listens on the chosen private address, and what stops listening when LAN
mode is turned off.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Optional

from host.core.ports import PortError, bind_host_socket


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
        register = getattr(self._state.network, "on_change", None)
        if callable(register):
            register(self.on_change)
        self.on_change()

    def handoff(self) -> list:
        """Sockets uvicorn should own from startup. Later binds are adopted."""
        with self._lock:
            self._initial = set(self._socks)
            return list(self._socks.values())

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        with self._lock:
            pending = [
                (host, sock)
                for host, sock in self._socks.items()
                if host not in self._initial and host not in self._owned
            ]
        for host, sock in pending:
            self._adopt_one(host, sock)

    def sockets(self) -> list:
        with self._lock:
            return list(self._socks.values())

    def on_change(self) -> None:
        wanted = [
            host
            for host, _port in self._state.network.bind_addresses()
            if host != "127.0.0.1"
        ]
        with self._lock:
            for host in list(self._socks):
                if host not in wanted:
                    self._drop_locked(host)
            for host in wanted:
                if host in self._socks:
                    continue
                try:
                    sock = bind_host_socket(host, self._state.port, fallback=False)
                except PortError:
                    raise
                except OSError as exc:
                    raise PortError(
                        f"Cannot listen on {host}:{self._state.port}. {exc.strerror or exc}"
                    ) from exc
                try:
                    sock.setblocking(False)
                except OSError:
                    pass
                self._socks[host] = sock
                self._adopt_one(host, sock)

    def close(self) -> None:
        with self._lock:
            for host in list(self._socks):
                self._drop_locked(host)

    def _adopt_one(self, host: str, sock) -> None:
        loop = self._loop
        server = self._server
        if loop is None or server is None or not loop.is_running():
            return
        if host in self._owned or host in self._initial:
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
            self._owned[host] = created

        try:
            asyncio.get_running_loop()
            on_loop = True
        except RuntimeError:
            on_loop = False
        if on_loop and asyncio.get_running_loop() is loop:
            loop.create_task(listen())
            return
        asyncio.run_coroutine_threadsafe(listen(), loop).result(timeout=5)

    def _drop_locked(self, host: str) -> None:
        owned = self._owned.pop(host, None)
        sock = self._socks.pop(host, None)
        server = self._server
        loop = self._loop

        async def shutdown() -> None:
            target = owned
            if target is None and server is not None:
                port = self._state.port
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

        if loop is not None and loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(shutdown(), loop).result(timeout=5)
                return
            except RuntimeError:
                pass
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
