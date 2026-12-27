"""Local manifest + payload server for web-installer tests. Binds to 127.0.0.1."""
from __future__ import annotations

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse


class MockDownloadServer:
    def __init__(
        self,
        payload: bytes,
        *,
        version: str = "1.2.3",
        platform_id: str = "linux-amd64",
        filename: str = "StarParty-payload.zip",
        kind: str = "zip",
        sha256: str | None = None,
        channel: str = "stable",
        manifest_failures: int = 0,
        payload_failures: int = 0,
        hang_manifest: bool = False,
        hang_payload: bool = False,
        manifest_status: int = 200,
    ) -> None:
        self.payload = payload
        self.version = version
        self.platform_id = platform_id
        self.filename = filename
        self.kind = kind
        self.sha256 = sha256 or hashlib.sha256(payload).hexdigest()
        self.channel = channel
        self.manifest_failures = manifest_failures
        self.payload_failures = payload_failures
        self.hang_manifest = hang_manifest
        self.hang_payload = hang_payload
        self.manifest_status = manifest_status
        self.manifest_hits = 0
        self.payload_hits = 0
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.url = ""

    def start(self) -> str:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                path = urlparse(self.path).path
                if path.endswith("/latest.json") or path.endswith("/manifest.json"):
                    server.manifest_hits += 1
                    if server.hang_manifest:
                        time.sleep(30)
                        return
                    if server.manifest_hits <= server.manifest_failures:
                        self.send_error(503, "temporary manifest failure")
                        return
                    if server.manifest_status != 200:
                        self.send_error(server.manifest_status, "manifest error")
                        return
                    body = json.dumps(server.manifest()).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if path.endswith("/" + server.filename) or path.endswith("/payload"):
                    server.payload_hits += 1
                    if server.hang_payload:
                        time.sleep(30)
                        return
                    if server.payload_hits <= server.payload_failures:
                        self.send_error(503, "temporary payload failure")
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(server.payload)))
                    self.end_headers()
                    self.wfile.write(server.payload)
                    return
                self.send_error(404, "not found")

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        host, port = self._httpd.server_address[:2]
        self.url = f"http://{host}:{port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.url

    def manifest(self) -> dict:
        return {
            "name": "Star Party",
            "version": self.version,
            "channel": self.channel,
            "platforms": {
                self.platform_id: {
                    "url": f"{self.url}/{self.filename}",
                    "sha256": self.sha256,
                    "size": len(self.payload),
                    "filename": self.filename,
                    "kind": self.kind,
                }
            },
        }

    @property
    def manifest_url(self) -> str:
        return self.url + "/downloads/latest.json"

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2)


def write_payload_zip(path: Path, marker: str = "ok") -> bytes:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        launcher = (
            "#!/bin/sh\n"
            f"echo launched-{marker} > \"$(dirname \"$0\")/launched.txt\"\n"
        )
        info = zipfile.ZipInfo("StarParty")
        info.external_attr = 0o755 << 16
        zf.writestr(info, launcher)
        zf.writestr("VERSION.txt", marker + "\n")
    data = buf.getvalue()
    path.write_bytes(data)
    return data
