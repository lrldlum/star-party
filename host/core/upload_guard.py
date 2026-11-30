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
import json
import os
import tempfile

_CHUNK = 64 * 1024
_JSON_CAP = 64 * 1024
_STREAM_CHUNK = 8 * 1024 * 1024
_DIAG_CAP = 256 * 1024
_PHOTO_CAP = 8 * 1024 * 1024
# A phone on a weak link can pause for several seconds between two halves of a small body.
# Only a body that is still short at EOF, or after this idle gap, is a 400.
_BODY_IDLE_S = 30.0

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


async def _send_json(send, status: int, detail: str, *, close: bool = False) -> None:
    body = json.dumps({"detail": detail}).encode()
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
    ]
    if close:
        # A short body must not leave leftover bytes for the next keep-alive request.
        headers.append((b"connection", b"close"))
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": headers,
    })
    await send({"type": "http.response.body", "body": body})


class UploadCap:
    def __init__(self, app, cap_bytes: int | None = None, max_upload_mb: int | None = None, authorize=None, denial=None) -> None:
        self.app = app
        self.cap_bytes = cap_bytes
        self.max_upload_mb = max_upload_mb
        self.authorize = authorize
        self.denial = denial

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
            await self.app(scope, receive, send)
            return
        cap, mb = budget
        headers = _header_map(scope)
        from host.core.limits import content_length_over_cap
        if content_length_over_cap(headers.get("content-length"), cap):
            await _send_json(send, 413, too_large_detail(cap), close=True)
            return
        fd, path_on_disk = tempfile.mkstemp(prefix="sp-upload-")
        os.close(fd)
        total = 0
        declared = _announced_length(headers.get("content-length"))
        try:
            with open(path_on_disk, "wb") as out:
                while True:
                    try:
                        # Idle timeout, not a short wall clock. A pause of a few seconds
                        # between chunks is a slow client. Diag uses the same wait: a
                        # 0.5 s cut was answering 400 before a 200 KiB body had arrived.
                        if declared is not None and 0 < total < declared:
                            message = await asyncio.wait_for(receive(), timeout=_BODY_IDLE_S)
                        else:
                            message = await receive()
                    except asyncio.TimeoutError:
                        break
                    if message.get("type") != "http.request":
                        break
                    piece = message.get("body") or b""
                    view = memoryview(piece)
                    offset = 0
                    while offset < len(view):
                        if declared is not None and total >= declared:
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
                    del view
                    del piece
                    if total > cap or not message.get("more_body"):
                        break
                    if declared is not None and total >= declared:
                        # Bytes past Content-Length are not this body. Close so they
                        # are not parsed as the next keep-alive request.
                        break
            if total > cap:
                await _send_json(send, 413, too_large_detail(cap), close=True)
                return
            # A short body, or one padded with the next request, is 400. A longer
            # body is cut at the declared length and answered by the route.
            sample = b""
            if declared is not None and total <= 65536:
                try:
                    with open(path_on_disk, "rb") as look:
                        sample = look.read(65536)
                except OSError:
                    sample = b""
            mismatch = _content_length_mismatch(headers.get("content-length"), total)
            padded = declared is not None and total == declared and _pipelined_body(sample)
            if padded or (mismatch is not None and (declared is None or total < declared)):
                await _send_json(send, 400, mismatch or "Content-Length does not match the body.", close=True)
                return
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
            try:
                os.unlink(path_on_disk)
            except OSError:
                pass

    async def _small_body(self, scope, receive, send) -> None:
        """Cap JSON and form bodies. A declared oversize body is refused unread."""
        detail = too_large_detail(_JSON_CAP, kind="request")
        headers = _header_map(scope)
        from host.core.limits import content_length_over_cap

        if content_length_over_cap(headers.get("content-length"), _JSON_CAP):
            await _send_json(send, 413, detail)
            return
        declared = (headers.get("content-length") or "").strip()
        if declared:
            await self.app(scope, receive, send)
            return
        chunks = []
        total = 0
        while True:
            message = await receive()
            if message.get("type") != "http.request":
                chunks.append(message)
                break
            piece = message.get("body") or b""
            total += len(piece)
            if total > _JSON_CAP:
                await _send_json(send, 413, detail)
                return
            chunks.append(message)
            if not message.get("more_body"):
                break
        index = 0

        async def replay():
            nonlocal index
            if index >= len(chunks):
                return {"type": "http.request", "body": b"", "more_body": False}
            message = chunks[index]
            index += 1
            return message

        await self.app(scope, replay, send)


class UploadCapMiddleware:
    def __init__(self, app, authorize=None, denial=None) -> None:
        self.app = UploadCap(app, authorize=authorize, denial=denial)

    async def __call__(self, scope, receive, send) -> None:
        await self.app(scope, receive, send)


def install_upload_guard(app, authorize=None, denial=None) -> None:
    app.add_middleware(UploadCapMiddleware, authorize=authorize, denial=denial)
