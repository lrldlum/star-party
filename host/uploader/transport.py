"""Small HTTP/1.1 client that counts how many body bytes actually left the socket.

Uploads go out in caller-sized chunks. A dropped link raises TransportError with
`body_bytes_sent` set to the prefix that was written, so the caller can resume
from the server's offset instead of sending the file again.
"""

from __future__ import annotations

import json
import socket
import ssl
from typing import Optional
from urllib.parse import urlsplit


class TransportError(OSError):
    def __init__(self, message: str, kind: str, body_bytes_sent: int = 0) -> None:
        super().__init__(message)
        self.kind = kind
        self.body_bytes_sent = body_bytes_sent


def _kind_of(exc: BaseException) -> str:
    text = str(exc).lower()
    if isinstance(exc, (TimeoutError, socket.timeout)) or "timed out" in text or "timeout" in text:
        return "timeout"
    if "ssl" in text or "tls" in text or "certificate" in text:
        return "tls"
    return "offline"


class HttpResult:
    def __init__(self, status: int, headers: dict[str, str], body: bytes, body_bytes_sent: int) -> None:
        self.status = status
        self.headers = headers
        self.body = body
        self.body_bytes_sent = body_bytes_sent

    def json(self) -> dict:
        if not self.body:
            return {}
        try:
            parsed = json.loads(self.body)
        except json.JSONDecodeError:
            return {"detail": self.body[:200].decode("utf-8", "replace")}
        return parsed if isinstance(parsed, dict) else {"detail": parsed}


def http_exchange(
    base_url: str,
    method: str,
    path: str,
    *,
    headers: Optional[dict[str, str]] = None,
    body: Optional[bytes] = None,
    timeout: float = 60.0,
) -> HttpResult:
    """One request. Raises TransportError if the link drops, including mid-body."""
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise TransportError("That address is not a Star Party host link.", "offline", 0)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    host_header = parts.netloc
    payload = b"" if body is None else body
    header_lines = [
        f"{method} {path} HTTP/1.1",
        f"Host: {host_header}",
        "Connection: close",
        "User-Agent: starparty-uploader",
    ]
    merged = {k: v for k, v in (headers or {}).items()}
    if body is not None and "Content-Length" not in merged and "content-length" not in {k.lower() for k in merged}:
        merged["Content-Length"] = str(len(payload))
    for key, value in merged.items():
        header_lines.append(f"{key}: {value}")
    raw_header = ("\r\n".join(header_lines) + "\r\n\r\n").encode("ascii", "strict")
    sock: socket.socket | ssl.SSLSocket | None = None
    sent = 0
    try:
        sock = socket.create_connection((parts.hostname, port), timeout=timeout)
        sock.settimeout(timeout)
        try:
            # A small send buffer so a mid-chunk drop reports the bytes that
            # actually left, not a whole chunk sitting in the kernel.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 16 * 1024)
        except OSError:
            pass
        if parts.scheme == "https":
            context = ssl.create_default_context()
            sock = context.wrap_socket(sock, server_hostname=parts.hostname)
        sock.sendall(raw_header)
        view = memoryview(payload)
        while sent < len(view):
            try:
                wrote = sock.send(view[sent:sent + 65536])
            except OSError as exc:
                raise TransportError(str(exc), _kind_of(exc), sent) from exc
            if wrote <= 0:
                raise TransportError("The host closed the connection.", "offline", sent)
            sent += wrote
        status, response_headers, response_body = _read_response(sock)
        return HttpResult(status, response_headers, response_body, sent)
    except TransportError:
        raise
    except OSError as exc:
        raise TransportError(str(exc), _kind_of(exc), sent) from exc
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def _read_response(sock: socket.socket) -> tuple[int, dict[str, str], bytes]:
    buf = bytearray()
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            raise TransportError("The host closed the connection.", "offline", 0)
        buf += chunk
        if len(buf) > 1_048_576:
            raise TransportError("The host sent a response that was too large.", "network", 0)
    head, _, rest = bytes(buf).partition(b"\r\n\r\n")
    lines = head.decode("iso-8859-1", "replace").split("\r\n")
    parts = lines[0].split(" ", 2)
    if len(parts) < 2 or not parts[1].isdigit():
        raise TransportError("The host sent a response we could not read.", "network", 0)
    status = int(parts[1])
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            headers[key.strip().lower()] = value.strip()
    pending = bytearray(rest)
    if "chunked" in headers.get("transfer-encoding", "").lower():
        body = _read_chunked(sock, pending)
    elif "content-length" in headers:
        need = int(headers["content-length"])
        body = _read_exact(sock, need, pending)
    else:
        while True:
            try:
                chunk = sock.recv(65536)
            except OSError:
                break
            if not chunk:
                break
            pending += chunk
        body = bytes(pending)
    return status, headers, body


def _read_exact(sock: socket.socket, need: int, pending: bytearray) -> bytes:
    while len(pending) < need:
        chunk = sock.recv(min(65536, need - len(pending)))
        if not chunk:
            raise TransportError("The host closed the connection.", "offline", 0)
        pending += chunk
    body = bytes(pending[:need])
    del pending[:need]
    return body


def _read_line(sock: socket.socket, pending: bytearray) -> bytes:
    while b"\r\n" not in pending:
        chunk = sock.recv(4096)
        if not chunk:
            raise TransportError("The host closed the connection.", "offline", 0)
        pending += chunk
    line, _, rest = bytes(pending).partition(b"\r\n")
    pending[:] = rest
    return line


def _read_chunked(sock: socket.socket, pending: bytearray) -> bytes:
    out = bytearray()
    while True:
        line = _read_line(sock, pending)
        try:
            size = int(line.split(b";", 1)[0], 16)
        except ValueError as exc:
            raise TransportError("The host sent a response we could not read.", "network", 0) from exc
        if size == 0:
            while True:
                trailer = _read_line(sock, pending)
                if trailer == b"":
                    break
            return bytes(out)
        out += _read_exact(sock, size, pending)
        blank = _read_exact(sock, 2, pending)
        if blank != b"\r\n":
            raise TransportError("The host sent a response we could not read.", "network", 0)
