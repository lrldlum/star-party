"""Stop an oversize upload before the framework spools it to disk.

Starlette parses ``File(...)`` into a ``SpooledTemporaryFile`` before the route
runs. A Content-Length check inside the route is already too late. This guard
sits in front of the app: a declared length over the cap never reaches the
parser, and a chunked body is counted and refused at cap+1.
"""

from __future__ import annotations

import json
import os

_STREAM_CHUNK = 8 * 1024 * 1024


def _guarded(method: str, path: str) -> bool:
    if method not in {"POST", "PUT"}:
        return False
    return "/subs" in path and "/jobs/" not in path


def _header_map(scope) -> dict[str, str]:
    out = {}
    for key, value in scope.get("headers") or []:
        out[key.decode("latin1").lower()] = value.decode("latin1")
    return out


async def _send_too_large(send, max_upload_mb: int) -> None:
    body = json.dumps({"detail": f"That file is too large. The limit is {max_upload_mb} MB."}).encode()
    await send({
        "type": "http.response.start",
        "status": 413,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
        ],
    })
    await send({"type": "http.response.body", "body": body})


class UploadCap:
    def __init__(self, app, cap_bytes: int | None = None, max_upload_mb: int | None = None) -> None:
        self.app = app
        self.cap_bytes = cap_bytes
        self.max_upload_mb = max_upload_mb

    def _budget(self, path: str, method: str) -> tuple[int, int] | None:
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
        if method == "PUT" and "/subs/stream/" in path:
            cap = min(cap, _STREAM_CHUNK)
            mb = min(mb, 8)
        return cap, mb

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        method = scope.get("method") or ""
        path = scope.get("path") or ""
        budget = self._budget(path, method) if _guarded(method, path) else None
        if budget is None:
            await self.app(scope, receive, send)
            return
        cap, mb = budget
        headers = _header_map(scope)
        from host.core.limits import content_length_over_cap
        if content_length_over_cap(headers.get("content-length"), cap):
            await _send_too_large(send, mb)
            return
        buffered = []
        total = 0
        while True:
            message = await receive()
            if message.get("type") != "http.request":
                buffered.append(message)
                break
            piece = message.get("body") or b""
            total += len(piece)
            if total > cap:
                await _send_too_large(send, mb)
                return
            buffered.append(message)
            if not message.get("more_body"):
                break
        cursor = {"i": 0}

        async def replay():
            i = cursor["i"]
            cursor["i"] += 1
            if i < len(buffered):
                return buffered[i]
            return {"type": "http.request", "body": b"", "more_body": False}

        await self.app(scope, replay, send)


class UploadCapMiddleware:
    def __init__(self, app) -> None:
        self.app = UploadCap(app)

    async def __call__(self, scope, receive, send) -> None:
        await self.app(scope, receive, send)


def install_upload_guard(app) -> None:
    app.add_middleware(UploadCapMiddleware)
