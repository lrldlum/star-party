"""Status page on 127.0.0.1 only. Loopback Host, plus a per-run token.

The port is STARPARTY_UPLOADER_PORT, else uploader.status_port, else 8742.

GET / is the page. Everything else needs the run token in `X-Uploader-Token`
or the `sp_uploader` cookie. POST also requires the header, so another web
page on the guest's computer cannot submit the form (CSRF).
"""

from __future__ import annotations

import json
import socket
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from host.uploader.http_uploader import HttpUploader

_STATIC = Path(__file__).resolve().parent / "static"
_PAGE = (_STATIC / "index.html").read_text(encoding="utf-8")
_JS = (_STATIC / "app.js").read_text(encoding="utf-8")


class UploaderServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address: tuple[str, int], uploader: "HttpUploader", bound: socket.socket | None = None) -> None:
        self.uploader = uploader
        super().__init__(address, UploaderHandler, bind_and_activate=False)
        if bound is None:
            self.server_bind()
            self.server_activate()
            return
        try:
            self.socket.close()
        except OSError:
            pass
        self.socket = bound
        self.server_address = bound.getsockname()
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port


class UploaderHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: UploaderServer

    def do_GET(self) -> None:
        self._dispatch()

    def do_POST(self) -> None:
        self._dispatch()

    def log_message(self, fmt: str, *args: object) -> None:
        return

    def _dispatch(self) -> None:
        if not self._host_ok():
            self._json(403, {"detail": "This page is only available on this computer."})
            return
        path = urlsplit(self.path).path
        if self.command == "GET" and path == "/":
            self._page()
            return
        if self.command == "GET" and path == "/app.js":
            if not self._token_ok(header_required=False):
                self._json(403, {"detail": "This page was opened without its session token. Reload it from this computer."})
                return
            self._bytes(200, _JS.encode("utf-8"), "text/javascript; charset=utf-8")
            return
        if not self._token_ok(header_required=self.command == "POST"):
            self._json(403, {"detail": "This page was opened without its session token. Reload it from this computer."})
            return
        if self.command == "GET" and path == "/uploader/status":
            self._json(200, self.server.uploader.public_status())
            return
        if self.command == "POST" and path == "/uploader/configure":
            self._configure()
            return
        if self.command == "POST" and path == "/uploader/connect-asiair":
            body = self._body()
            manual = None
            if isinstance(body, dict):
                manual = body.get("manual_host")
            self.server.uploader.connect_asiair(manual if isinstance(manual, str) else None)
            self._json(200, {"ok": True, "message": self.server.uploader.public_status()["message"]})
            return
        if self.command == "POST" and path == "/uploader/retry":
            self.server.uploader.retry_failed()
            self._json(200, {"ok": True})
            return
        if self.command == "POST" and path == "/uploader/preupload":
            body = self._body()
            enabled = True if not isinstance(body, dict) else bool(body.get("enabled", True))
            self.server.uploader.set_preupload_gate(enabled)
            self._json(200, {"ok": True, "preupload": self.server.uploader.preupload.status()})
            return
        if self.command == "POST" and path == "/uploader/force-skipped":
            body = self._body()
            sha = None if not isinstance(body, dict) else body.get("sha256")
            n = self.server.uploader.force_skipped(str(sha) if sha else None)
            self._json(200, {"ok": True, "queued": n, "preupload": self.server.uploader.preupload.status()})
            return
        self._json(404, {"detail": "That page is not on the uploader."})

    def _configure(self) -> None:
        from host.contracts.types import SinkRejected, SinkRetryable
        from host.uploader.parse_target import TargetParseError, parse_address_and_token, parse_target

        body = self._body()
        if not isinstance(body, dict):
            self._json(400, {"detail": "Paste the invite link from the host, or the host address and the invite token."})
            return
        try:
            if body.get("link") or body.get("target"):
                target = parse_target(str(body.get("link") or body.get("target")))
            elif body.get("base_url") and body.get("token"):
                target = parse_address_and_token(str(body["base_url"]), str(body["token"]))
            elif body.get("address") and body.get("token"):
                target = parse_address_and_token(str(body["address"]), str(body["token"]))
            else:
                raise TargetParseError("Paste the invite link from the host, or the host address and the invite token.")
            self.server.uploader.configure(target)
        except TargetParseError as exc:
            self._json(400, {"detail": str(exc)})
            return
        except SinkRejected as exc:
            status = 400
            text = str(exc)
            if text == "Unknown invite":
                status = 404
            elif text.startswith("This invite is no longer valid"):
                status = 410
            elif text == "The host ended your access":
                status = 401
            self._json(status, {"detail": text})
            return
        except SinkRetryable as exc:
            self._json(429, {"detail": str(exc)})
            return
        self._json(200, {"ok": True, "message": self.server.uploader.public_status()["message"]})

    def _page(self) -> None:
        status = self.server.uploader.public_status()
        sink = status["sink"]
        air = status["asiair"]
        total = int(sink.get("bytes_total_current") or 0)
        sent = int(sink.get("bytes_sent_current") or 0)
        percent = f"{(100 * sent) // total}%" if total else "—"
        token = self.server.uploader.run_token
        replacements = {
            "@@TOKEN@@": escape(token, quote=True),
            "@@MESSAGE@@": escape(str(status.get("message") or "")),
            "@@HOST@@": escape(_show(status.get("host"))),
            "@@VIA@@": escape("tunnel" if status.get("via") == "tunnel" else "LAN" if status.get("via") == "lan" else _show(status.get("via"))),
            "@@PARTY@@": escape(_show(status.get("party_name"))),
            "@@SINK_QUEUED@@": escape(_show(sink.get("queued"))),
            "@@SINK_UPLOADING@@": escape(_show(sink.get("uploading"))),
            "@@SINK_UPLOADED@@": escape(_show(sink.get("uploaded"))),
            "@@SINK_FAILED@@": escape(_show(sink.get("failed"))),
            "@@SINK_SENT@@": escape(_show(sink.get("bytes_sent_current"))),
            "@@SINK_TOTAL@@": escape(_show(sink.get("bytes_total_current"))),
            "@@SINK_PERCENT@@": escape(percent),
            "@@SINK_LAST_OK@@": escape(_show(sink.get("last_ok_at"))),
            "@@SINK_LAST_ERROR@@": escape(_show(sink.get("last_error"))),
            "@@SINK_PAUSED@@": escape(_show(sink.get("paused_reason"))),
            "@@AIR_STATE@@": escape(_show(air.get("state"))),
            "@@AIR_ADDRESS@@": escape(_show(air.get("address"))),
            "@@AIR_VIA@@": escape(_show(air.get("via"))),
            "@@AIR_SHARE@@": escape(_show(air.get("share"))),
            "@@AIR_SHARES@@": escape(_show(air.get("shares"))),
            "@@AIR_SEEN@@": escape(_show(air.get("frames_seen_new"))),
            "@@AIR_PULLED@@": escape(_show(air.get("frames_pulled"))),
            "@@AIR_CAL@@": escape(_show(air.get("frames_skipped_calibration"))),
            "@@AIR_DUP@@": escape(_show(air.get("frames_skipped_duplicate"))),
            "@@AIR_LAST@@": escape(_show(air.get("last_frame_at"))),
            "@@AIR_FILE@@": escape(_show(air.get("current_file"))),
            "@@AIR_BYTES@@": escape(_show(air.get("current_bytes"))),
            "@@AIR_TOTAL@@": escape(_show(air.get("current_total"))),
            "@@AIR_RE@@": escape(_show(air.get("reconnect_attempt"))),
            "@@AIR_NEXT@@": escape(_show(air.get("next_retry_in_s"))),
            "@@AIR_PAUSED@@": escape(_show(air.get("paused_reason"))),
            "@@AIR_ERROR@@": escape(_show(air.get("last_error"))),
            "@@AIR_STEPS@@": escape(_show(air.get("steps"))),
        }
        html = _PAGE
        for key, value in replacements.items():
            html = html.replace(key, value)
        extra = {"Set-Cookie": f"sp_uploader={token}; Path=/; HttpOnly; SameSite=Strict"}
        self._bytes(200, html.encode("utf-8"), "text/html; charset=utf-8", extra)

    def _host_ok(self) -> bool:
        host = self.headers.get("Host", "")
        port = self.server.server_address[1]
        return host in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _token_ok(self, *, header_required: bool) -> bool:
        expected = self.server.uploader.run_token
        supplied = self.headers.get("X-Uploader-Token", "")
        cookie = _cookie(self.headers.get("Cookie", ""), "sp_uploader")
        if header_required:
            return _same(supplied, expected)
        return _same(supplied, expected) or _same(cookie, expected)

    def _body(self) -> object:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 65536:
            return None
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    def _json(self, status: int, payload: dict) -> None:
        self._bytes(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

    def _bytes(self, status: int, payload: bytes, content_type: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra:
            for key, value in extra.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(payload)


def _show(value: object) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, (list, dict)):
        return json.dumps(value, separators=(",", ":"))
    return str(value)


def _cookie(header: str, name: str) -> str:
    for part in header.split(";"):
        if "=" not in part:
            continue
        key, value = part.strip().split("=", 1)
        if key == name:
            return value
    return ""


def _same(supplied: str, expected: str) -> bool:
    if not supplied or len(supplied) != len(expected):
        return False
    import secrets
    return secrets.compare_digest(supplied, expected)
