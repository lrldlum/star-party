"""Localhost WebSocket-to-TCP SMB bridge for the Windows desktop window (same protocol as mac-launcher /smb-bridge).

The web app's ASIAIR connect and folder browsing speak SMB from JavaScript; a browser cannot open raw TCP, so the
desktop window asks this host to relay bytes. Read-only by construction here: the bridge only forwards bytes, and
the SMB client in the app never writes. Guards (same as the Mac launcher, QA B6):
  * only a loopback client with a same-host Origin (or none, for non-browser callers on loopback);
  * only SMB ports 445/1445;
  * only canonical dotted-quad RFC 1918 addresses (no loopback, link-local, public, hostnames, IPv6, octal/hex).
"""
from __future__ import annotations

import asyncio
import ipaddress
import re
from urllib.parse import urlsplit

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

_CANON = re.compile(r"^(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(\.(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}$")
_PORTS = (445, 1445)


def vet_target(host: str, port) -> tuple[bool, str]:
    h = str(host or "").strip()
    try:
        p = int(port)
    except (TypeError, ValueError):
        return False, "bad host or port"
    if not h or p not in _PORTS:
        return False, "only SMB ports 445/1445"
    if not _CANON.match(h):
        return False, "only a canonical private LAN IPv4 address"
    ip = ipaddress.ip_address(h)
    if not (ip.is_private and not ip.is_loopback and not ip.is_link_local and not ip.is_unspecified):
        return False, "not a private LAN address"
    a, b = (int(x) for x in h.split(".")[:2])
    if not (a == 10 or (a == 172 and 16 <= b <= 31) or (a == 192 and b == 168)):
        return False, "not a private LAN address"
    return True, h


def local_origin_ok(origin: str | None, host_header: str | None) -> bool:
    if not origin:
        return True  # non-browser caller; still loopback-only
    try:
        o = urlsplit(origin)
    except ValueError:
        return False
    return bool(o.netloc) and o.netloc.lower() == (host_header or "").lower()


def _is_loopback(client: str) -> bool:
    try:
        return ipaddress.ip_address(client).is_loopback
    except ValueError:
        return False


def register(app: FastAPI) -> None:
    async def bridge(ws: WebSocket) -> None:
        if not _is_loopback(ws.client.host if ws.client else "") or not local_origin_ok(ws.headers.get("origin"), ws.headers.get("host")):
            await ws.close(code=1008)
            return
        await ws.accept()
        ok, info = vet_target(ws.query_params.get("host", ""), ws.query_params.get("port", ""))
        if not ok:
            await ws.send_text(f"error:{info}")
            await ws.close()
            return
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(info, int(ws.query_params["port"])), 8)
        except Exception as exc:  # noqa: BLE001
            await ws.send_text(f"error:{type(exc).__name__}")
            await ws.close()
            return
        await ws.send_text("open")

        async def up() -> None:
            while True:
                msg = await ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    return
                data = msg.get("bytes")
                if data:
                    writer.write(data)
                    await writer.drain()

        async def down() -> None:
            while True:
                chunk = await reader.read(65536)
                if not chunk:
                    return
                await ws.send_bytes(chunk)

        tasks = [asyncio.create_task(up()), asyncio.create_task(down())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except WebSocketDisconnect:
            pass
        finally:
            for t in tasks:
                t.cancel()
            writer.close()
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass

    app.add_api_websocket_route("/smb-bridge", bridge)
    app.add_api_websocket_route("/smb-bridge/", bridge)
