"""TCP proxy that forwards until `limit` client bytes, then closes that connection once.

Later connections pass through. Used with qa/throttle_proxy.py to drop a link mid-upload.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Optional


class CutProxy:
    def __init__(self, target_port: int, limit: int) -> None:
        self.target_port = target_port
        self.limit = limit
        self.forwarded = 0
        self.cut = False
        self.port = 0
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._server: Optional[asyncio.Server] = None

    def start(self) -> int:
        ready = threading.Event()
        error: list[BaseException] = []

        def _run() -> None:
            loop = asyncio.new_event_loop()
            self._loop = loop
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(self._serve(ready))
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                error.append(exc)
                ready.set()
            finally:
                loop.close()

        self._thread = threading.Thread(target=_run, name="cut-proxy", daemon=True)
        self._thread.start()
        ready.wait(timeout=5)
        if error:
            raise error[0]
        if not self.port:
            raise RuntimeError("cut proxy did not bind")
        return self.port

    async def _serve(self, ready: threading.Event) -> None:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        socket = self._server.sockets[0]
        self.port = socket.getsockname()[1]
        ready.set()
        async with self._server:
            await self._server.serve_forever()

    async def _handle(self, client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter) -> None:
        try:
            remote_reader, remote_writer = await asyncio.open_connection("127.0.0.1", self.target_port)
        except OSError:
            client_writer.close()
            return
        await asyncio.gather(
            self._pipe(client_reader, remote_writer, count=True),
            self._pipe(remote_reader, client_writer, count=False),
        )

    async def _pipe(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, *, count: bool) -> None:
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                if count and not self.cut:
                    self.forwarded += len(data)
                    if self.forwarded >= self.limit:
                        self.cut = True
                        break
                writer.write(data)
                await writer.drain()
        except Exception:
            pass
        finally:
            try:
                writer.close()
            except Exception:
                pass

    def stop(self) -> None:
        loop = self._loop
        server = self._server
        if loop is not None and server is not None:
            loop.call_soon_threadsafe(server.close)
        thread = self._thread
        if thread is not None:
            thread.join(timeout=2)
