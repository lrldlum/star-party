"""Minimal host for the 3.6 redeem + stream API, with the real status codes.

Test fixture only. Tokens it issues are fixed fake values, never real secrets.
"""

from __future__ import annotations

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


DEVICE_TOKEN = "dt-test-fixture"
PARTY_NAME = "Friday party"
PARTY_ID = 1
STACK_ID = "ab12cd34ef567890"


class FakeHost:
    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.invites: dict[str, str] = {}
        self.oneshot: list[int] = []
        self.disk_full = False
        self.revoked = False
        self.sticky: int | None = None
        self.retry_after = "5"
        self.redeems = 0
        self.stream_starts: list[dict] = []
        self.puts: list[tuple[int, int]] = []
        self.completes: list[str] = []
        self.subs: dict[str, dict] = {}
        self.meta: dict[str, dict] = {}
        self.health_hits = 0
        self.denied = 0
        self._lock = threading.Lock()
        self._httpd = _Server(("127.0.0.1", 0), self)
        self._httpd.daemon_threads = True
        self.port = int(self._httpd.server_address[1])
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="fake-host", daemon=True)
        self._thread.start()

    def allow(self, token: str, state: str = "ok") -> None:
        self.invites[token] = state

    def prime(self, upload_id: str, size: int, data: bytes, filename: str = "old.fits") -> None:
        token = _token_for(upload_id)
        path = self.directory / token
        path.write_bytes(data)
        self.meta[token] = {"upload_id": upload_id, "size": size, "filename": filename, "path": str(path)}

    def close(self) -> None:
        httpd = self._httpd
        if httpd is None:
            return
        self._httpd = None
        httpd.shutdown()
        httpd.server_close()
        self._thread.join(timeout=2)

    @property
    def sub_count(self) -> int:
        return len(self.subs)


class _Server(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address: tuple[str, int], host: FakeHost) -> None:
        self.host = host
        super().__init__(address, _Handler)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: _Server

    def do_GET(self) -> None:
        self._dispatch()

    def do_POST(self) -> None:
        self._dispatch()

    def do_PUT(self) -> None:
        self._dispatch()

    def log_message(self, fmt: str, *args: object) -> None:
        return

    def _dispatch(self) -> None:
        host = self.server.host
        path = urlsplit(self.path).path
        if self.command == "GET" and path == "/host/api/health":
            host.health_hits += 1
            self._send(200, {"ok": True, "app": "starparty-host", "version": "0.1.0", "api_version": 1, "mode": "host"})
            return
        if self.command == "POST" and path == "/host/api/public/redeem":
            self._redeem()
            return
        if path.startswith("/api/parties/"):
            self._party()
            return
        if "/subs/stream" in path:
            self._stream(path)
            return
        self._send(404, {"detail": "Unknown invite"})

    def _redeem(self) -> None:
        host = self.server.host
        body = self._json()
        token = str((body or {}).get("token") or "")
        state = host.invites.get(token)
        host.redeems += 1
        if state is None:
            self._send(404, {"detail": "Unknown invite"})
            return
        if state != "ok":
            self._send(410, {"detail": "This invite is no longer valid", "reason": state})
            return
        self._send(200, {
            "token": DEVICE_TOKEN,
            "user": {"id": 2, "display_name": str((body or {}).get("device_name") or "guest")},
            "party_id": PARTY_ID,
            "stack_id": STACK_ID,
            "expires_at": "2099-01-01T00:00:00Z",
        })

    def _party(self) -> None:
        if not self._member():
            return
        self._send(200, {"party": {"id": PARTY_ID, "name": PARTY_NAME, "stack_id": STACK_ID}})

    def _stream(self, path: str) -> None:
        if not self._member():
            return
        host = self.server.host
        parts = [part for part in path.split("/") if part]
        # api stacks {id} subs stream [{token} [complete]]
        if self.command == "POST" and path.endswith("/stream"):
            self._start()
            return
        if self.command == "PUT" and len(parts) >= 6 and parts[-2] == "stream":
            self._put(parts[-1])
            return
        if self.command == "POST" and path.endswith("/complete"):
            self._complete(parts[-2])
            return
        self._send(404, {"detail": "no such upload"})

    def _start(self) -> None:
        host = self.server.host
        body = self._json() or {}
        upload_id = str(body.get("upload_id") or "")
        size = int(body.get("size") or 0)
        filename = str(body.get("filename") or "frame.fits")
        restart = bool(body.get("restart"))
        host.stream_starts.append({
            "upload_id": upload_id,
            "size": size,
            "filename": filename,
            "restart": restart,
        })
        code = self._injected()
        if code is not None:
            self._fail(code)
            return
        token = _token_for(upload_id)
        with host._lock:
            meta = host.meta.get(token)
            if meta and int(meta["size"]) != size and not restart:
                self._send(409, {
                    "detail": "the server has a different size for this upload",
                    "stored_size": int(meta["size"]),
                    "offset": Path(meta["path"]).stat().st_size,
                })
                return
            path = host.directory / token
            if meta and (restart or int(meta["size"]) != size):
                path.write_bytes(b"")
            if not meta or restart or int(meta["size"]) != size:
                if not path.exists():
                    path.write_bytes(b"")
                host.meta[token] = {"upload_id": upload_id, "size": size, "filename": filename, "path": str(path)}
            offset = path.stat().st_size
        self._send(200, {"token": token, "offset": offset, "size": size})

    def _put(self, token: str) -> None:
        host = self.server.host
        meta = host.meta.get(token)
        if meta is None:
            self._send(404, {"detail": "no such upload"})
            return
        try:
            offset = int(self.headers.get("Upload-Offset", ""))
        except ValueError:
            self._send(400, {"detail": "send the Upload-Offset header"})
            return
        data = self._raw()
        if data is None:
            return
        path = Path(meta["path"])
        have = path.stat().st_size if path.exists() else 0
        if offset != have:
            self._send(409, {"detail": f"offset mismatch: the server has {have} bytes", "offset": have})
            return
        if have + len(data) > int(meta["size"]):
            self._send(422, {"detail": "more bytes than the announced size"})
            return
        if offset == 0 and host.sticky == 415 and not data.startswith(b"SIMPLE"):
            self._send(415, {"detail": "This file is not a FITS image."})
            return
        with open(path, "ab") as handle:
            handle.write(data)
        host.puts.append((offset, len(data)))
        self._send(200, {"offset": have + len(data), "size": int(meta["size"])})

    def _complete(self, token: str) -> None:
        host = self.server.host
        meta = host.meta.get(token)
        if meta is None:
            self._send(404, {"detail": "no such upload"})
            return
        path = Path(meta["path"])
        have = path.stat().st_size if path.exists() else 0
        if have != int(meta["size"]):
            self._send(409, {"detail": f"{have} of {meta['size']} bytes arrived; send the rest first", "offset": have})
            return
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            while True:
                block = handle.read(1024 * 1024)
                if not block:
                    break
                digest.update(block)
        sha = digest.hexdigest()
        upload_id = meta["upload_id"]
        host.completes.append(upload_id)
        existing = host.subs.get(upload_id)
        if existing:
            existing["completes"] += 1
            self._send(200, {"sub": {"id": existing["sub_id"], "status": "accepted", "duplicate": True}, "version": 1})
            return
        sub_id = "sub_" + upload_id[:12]
        host.subs[upload_id] = {"sub_id": sub_id, "sha256": sha, "completes": 1, "upload_id": upload_id}
        self._send(200, {"sub": {"id": sub_id, "status": "accepted", "duplicate": False}, "version": 1})

    def _injected(self) -> int | None:
        host = self.server.host
        if host.revoked:
            return 401
        if host.oneshot:
            return host.oneshot.pop(0)
        if host.disk_full:
            return 507
        if host.sticky in (413, 415, 401):
            return host.sticky
        return None

    def _fail(self, code: int) -> None:
        host = self.server.host
        headers = {}
        if code in (429, 503, 408):
            headers["Retry-After"] = host.retry_after
        detail = {
            401: "The host ended your access",
            413: "This frame is too big.",
            415: "This file is not a FITS image.",
            429: "The host is busy.",
            503: "The host is not answering.",
            507: "The host's disk is full. Ask the host to free space.",
        }.get(code, "The host rejected this frame.")
        self._send(code, {"detail": detail}, headers)

    def _member(self) -> bool:
        header = self.headers.get("Authorization", "")
        token = header[7:] if header.startswith("Bearer ") else ""
        if token != DEVICE_TOKEN or self.server.host.revoked:
            self.server.host.denied += 1
            self._send(401, {"detail": "The host ended your access"})
            return False
        return True

    def _json(self) -> dict | None:
        raw = self._raw()
        if raw is None:
            return None
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            self._send(400, {"detail": "That request was not valid."})
            return None
        return parsed if isinstance(parsed, dict) else {}

    def _raw(self) -> bytes | None:
        try:
            need = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            need = 0
        if need > 64 * 1024 * 1024:
            self._send(413, {"detail": "This frame is too big."})
            return None
        data = self.rfile.read(need) if need else b""
        if len(data) != need:
            return None
        return data

    def _send(self, status: int, payload: dict, extra: dict | None = None) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)


def _token_for(upload_id: str) -> str:
    return hashlib.sha256(upload_id.encode("utf-8")).hexdigest()[:24]
