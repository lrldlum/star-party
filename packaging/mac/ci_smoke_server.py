"""CPU smoke stand-in used only when host.core is not in this build.

Double-clicking the app does not start this server. The Mac CI job sets
STARPARTY_CI_SMOKE=1 so the packaged interpreter still has to serve health,
create a party, redeem an invite, accept two FITS over the stream API, stack
them on the CPU, and serve a preview. When host.core imports, the real app is
used instead and this module is not started.

Every file it writes stays under STARPARTY_HOME. It does not change the
firewall, launch agents, or any other system setting.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

Stacker = Callable[[list[Path], Path], str]

MIN_JPEG = b"\xff\xd8\xff\xd9"
STREAM_CAP = 8_000_000


def stack_with_astropy(paths: list[Path], dest: Path) -> str:
    """Mean-stack the frames with numpy and astropy and write a JPEG preview."""
    import numpy as np
    from astropy.io import fits
    from PIL import Image

    arrays = []
    for path in paths:
        with fits.open(path) as hdul:
            arrays.append(np.asarray(hdul[0].data, dtype=np.float32))
    stacked = np.mean(np.stack(arrays, axis=0), axis=0)
    finite = stacked[np.isfinite(stacked)]
    if finite.size:
        low, high = np.percentile(finite, [1, 99])
    else:
        low, high = 0.0, 1.0
    span = float(high - low) if high > low else 1.0
    scaled = np.clip((stacked - low) / span, 0, 1)
    dest.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray((scaled * 255).astype(np.uint8), mode="L").save(dest, format="JPEG")
    return "astropy"


class SmokeState:
    def __init__(self, root: Path, stacker: Stacker) -> None:
        self.root = root
        self.stacker = stacker
        self.lock = threading.Lock()
        self.log_path = root / "logs" / "host.log"
        self.host_key = secrets.token_urlsafe(32)
        self.session: Optional[str] = None
        self.party_name = "Star Party"
        self.target = ""
        self.stack_id = secrets.token_hex(6)
        self.party_open = False
        self.invites: dict[str, dict[str, object]] = {}
        self.devices: dict[str, str] = {}
        self.uploads: dict[str, dict[str, object]] = {}
        self.frames: list[Path] = []
        self.probe = _load_probe()
        self._prepare()

    def _prepare(self) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        (self.root / "data").mkdir(parents=True, exist_ok=True)
        secrets_path = self.root / "secrets.json"
        payload = {"host_key": self.host_key, "jwt_secret": secrets.token_urlsafe(32)}
        secrets_path.write_text(json.dumps(payload), encoding="utf-8")
        os.chmod(secrets_path, 0o600)
        config = {"schema_version": 1, "port": 8741, "stack_backend": "auto"}
        (self.root / "config.json").write_text(json.dumps(config), encoding="utf-8")
        self.log("CI smoke stand-in (host.core is not in this build).")
        self.log(_probe_line(self.probe))
        # Logged even when this machine's live probe finds Metal. Importing MLX
        # and finding no device must stay on the CPU, with a plain reason.
        self.log(_fallback_line())

    def log(self, message: str) -> None:
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(message.rstrip() + "\n")

    def preview_path(self) -> Path:
        return self.root / "data" / "stacks" / self.stack_id / "outputs" / "preview.jpg"


def _json_bytes(payload: object) -> bytes:
    return json.dumps(payload).encode("utf-8")


def make_handler(state: SmokeState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: object) -> None:
            state.log("http " + (fmt % args))

        def _send(self, status: int, body: bytes, content_type: str, extra: Optional[dict[str, str]] = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if extra:
                for key, value in extra.items():
                    self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload: object, extra: Optional[dict[str, str]] = None) -> None:
            self._send(status, _json_bytes(payload), "application/json", extra)

        def _error(self, status: int, detail: str) -> None:
            self._json(status, {"detail": detail})

        def _read_body(self) -> bytes:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length < 0 or length > STREAM_CAP:
                return b""
            if length == 0:
                return b""
            return self.rfile.read(length)

        def _admin(self) -> bool:
            cookie = self.headers.get("Cookie", "")
            if state.session and f"sp_host={state.session}" in cookie:
                return True
            auth = self.headers.get("Authorization", "")
            return auth == f"Bearer {state.host_key}"

        def _device(self) -> bool:
            auth = self.headers.get("Authorization", "")
            token = auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else ""
            return token in state.devices

        def do_GET(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path == "/host/api/health":
                self._json(
                    200,
                    {
                        "ok": True,
                        "app": "starparty-host",
                        "version": "0.1.0",
                        "api_version": 1,
                        "mode": "host",
                    },
                )
                return
            if path == "/host/api/status":
                if not self._admin():
                    self._error(401, "Sign in on this Mac first.")
                    return
                self._json(200, _status(state))
                return
            if path == "/host/api/party":
                if not self._admin():
                    self._error(401, "Sign in on this Mac first.")
                    return
                self._json(200, {"party": _party(state)})
                return
            prefix = f"/api/stacks/{state.stack_id}/live/preview.jpg"
            if path == prefix:
                preview = state.preview_path()
                if not preview.is_file():
                    self._error(404, "No preview yet.")
                    return
                if not self._device() and not self._admin():
                    self._error(401, "Sign in first.")
                    return
                self._send(200, preview.read_bytes(), "image/jpeg")
                return
            self._error(404, "Not found.")

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length > STREAM_CAP:
                self._error(413, "That upload is too large for this smoke run.")
                return
            raw = self._read_body()
            if path == "/host/api/session":
                self._session(raw)
                return
            if path == "/host/api/invites":
                self._invite(raw)
                return
            if path == "/host/api/public/redeem":
                self._redeem(raw)
                return
            if path == f"/api/stacks/{state.stack_id}/subs/stream":
                self._stream_start(raw)
                return
            if path.startswith(f"/api/stacks/{state.stack_id}/subs/stream/") and path.endswith("/complete"):
                token = path.split("/")[-2]
                self._stream_complete(token)
                return
            self._error(404, "Not found.")

        def do_PUT(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            prefix = f"/api/stacks/{state.stack_id}/subs/stream/"
            if not path.startswith(prefix):
                self._error(404, "Not found.")
                return
            token = path[len(prefix) :].strip("/")
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length > STREAM_CAP:
                self._error(413, "That upload is too large for this smoke run.")
                return
            body = self.rfile.read(length) if length else b""
            self._stream_put(token, body)

        def _session(self, raw: bytes) -> None:
            try:
                key = json.loads(raw.decode("utf-8")).get("key")
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._error(400, "Send the host key as JSON.")
                return
            if key != state.host_key:
                self._error(401, "That key does not match this Star Party Host.")
                return
            state.session = secrets.token_urlsafe(24)
            self._json(
                200,
                {"ok": True},
                {"Set-Cookie": f"sp_host={state.session}; HttpOnly; SameSite=Strict; Path=/host"},
            )

        def _invite(self, raw: bytes) -> None:
            if not self._admin():
                self._error(401, "Sign in on this Mac first.")
                return
            if not state.party_open:
                self._error(409, "Open a party first.")
                return
            label = "guest"
            try:
                if raw:
                    label = str(json.loads(raw.decode("utf-8")).get("label") or label)
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._error(400, "Invite JSON was not valid.")
                return
            token = "spi_" + secrets.token_urlsafe(18)
            state.invites[token] = {"label": label, "uses": 0}
            self._json(
                201,
                {
                    "id": "inv_" + secrets.token_hex(4),
                    "token": token,
                    "label": label,
                    "expires_at": "2026-12-31T00:00:00Z",
                    "max_uses": 10,
                    "uses": 0,
                    "links": {"lan": None, "tunnel": None},
                },
            )

        def _redeem(self, raw: bytes) -> None:
            try:
                body = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._error(400, "Redeem JSON was not valid.")
                return
            token = str(body.get("token") or "")
            invite = state.invites.get(token)
            if invite is None:
                self._error(404, "Unknown invite")
                return
            device = secrets.token_urlsafe(32)
            name = str(body.get("device_name") or "guest")
            state.devices[device] = name
            invite["uses"] = int(invite["uses"]) + 1
            self._json(
                200,
                {
                    "token": device,
                    "user": {"id": 2, "display_name": name},
                    "party_id": 1,
                    "stack_id": state.stack_id,
                    "expires_at": "2026-12-31T00:00:00Z",
                },
            )

        def _stream_start(self, raw: bytes) -> None:
            if not self._device():
                self._error(401, "Sign in first.")
                return
            try:
                body = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._error(400, "Upload JSON was not valid.")
                return
            size = int(body.get("size") or 0)
            if size <= 0 or size > STREAM_CAP:
                self._error(413, "That frame is too large for this smoke run.")
                return
            filename = str(body.get("filename") or "frame.fits")
            if not filename.lower().endswith((".fit", ".fits", ".fts")):
                self._error(415, "Send a FITS file.")
                return
            token = hashlib.sha256(f"{body.get('upload_id', '')}:{filename}:{size}".encode()).hexdigest()[:24]
            folder = state.root / "data" / "spool"
            folder.mkdir(parents=True, exist_ok=True)
            data = folder / f"stream-{token}.bin"
            if not data.exists():
                data.write_bytes(b"")
            state.uploads[token] = {"size": size, "filename": filename, "path": data}
            self._json(200, {"token": token, "offset": data.stat().st_size, "size": size})

        def _stream_put(self, token: str, body: bytes) -> None:
            if not self._device():
                self._error(401, "Sign in first.")
                return
            meta = state.uploads.get(token)
            if meta is None:
                self._error(404, "no such upload")
                return
            try:
                offset = int(self.headers.get("Upload-Offset", ""))
            except ValueError:
                self._error(400, "send the Upload-Offset header")
                return
            data = Path(meta["path"])
            have = data.stat().st_size
            if offset != have:
                self._json(409, {"detail": f"offset mismatch: the server has {have} bytes", "offset": have})
                return
            if have + len(body) > int(meta["size"]):
                self._error(422, "more bytes than the announced size")
                return
            with data.open("ab") as handle:
                handle.write(body)
            self._json(200, {"offset": have + len(body), "size": int(meta["size"])})

        def _stream_complete(self, token: str) -> None:
            if not self._device():
                self._error(401, "Sign in first.")
                return
            meta = state.uploads.get(token)
            if meta is None:
                self._error(404, "no such upload")
                return
            data = Path(meta["path"])
            have = data.stat().st_size if data.exists() else 0
            if have != int(meta["size"]):
                self._error(409, f"{meta['filename']}: {have} of {meta['size']} bytes arrived; send the rest first")
                return
            blob = data.read_bytes()
            if not blob.startswith(b"SIMPLE"):
                self._error(415, "That file is not a FITS image.")
                return
            frame = state.root / "data" / "spool" / f"frame-{len(state.frames)}.fits"
            frame.write_bytes(blob)
            state.frames.append(frame)
            data.unlink(missing_ok=True)
            try:
                library = state.stacker(list(state.frames), state.preview_path())
            except Exception as exc:  # noqa: BLE001 — surface a plain error, keep the process up
                detail = " ".join(str(exc).split())[:180]
                state.log(f"stack failed: {type(exc).__name__}: {detail}")
                self._error(500, "The CPU stack libraries are not in this build.")
                return
            state.log(f"stacked with {library}")
            state.log(f"subs {len(state.frames)}")
            self._json(200, {"ok": True, "subs": len(state.frames)})

    return Handler


def _party(state: SmokeState) -> Optional[dict[str, object]]:
    if not state.party_open:
        return None
    return {
        "id": 1,
        "name": state.party_name,
        "stack_id": state.stack_id,
        "target": state.target,
        "status": "open",
        "members": 1 + len(state.devices),
    }


def _load_probe() -> dict[str, object]:
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    from metal_probe import probe_auto

    return probe_auto()


def _fallback_line() -> str:
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    from metal_probe import classify_probe

    active, reason = classify_probe(True, False, False, "")
    return f"cpu fallback: active={active} reason={reason}"


def _probe_line(result: dict[str, object]) -> str:
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    from metal_probe import probe_log_line

    return probe_log_line(result)


def _status(state: SmokeState) -> dict[str, object]:
    from host.platform.macos import MacOSPlatform

    probe = state.probe
    return {
        "version": "0.1.0",
        "api_version": 1,
        "mode": "host",
        "backend": {
            "requested": probe["requested"],
            "active": probe["active"],
            "gpu_name": None,
            "reason": probe["reason"],
            "max_concurrent_stacks": MacOSPlatform().default_max_concurrent_stacks(),
        },
        "stacks": [
            {
                "stack_id": state.stack_id,
                "party_id": 1,
                "subs": len(state.frames),
                "preview_url": f"/api/stacks/{state.stack_id}/live/preview.jpg",
            }
        ]
        if state.party_open
        else [],
    }


def _install_party_route(handler_cls: type[BaseHTTPRequestHandler], state: SmokeState) -> None:
    """PUT /host/api/party is how the host opens the party. Bound after the class exists."""
    original = handler_cls.do_PUT

    def do_PUT(self: BaseHTTPRequestHandler) -> None:  # type: ignore[no-untyped-def]
        path = urlparse(self.path).path
        if path == "/host/api/party":
            if not self._admin():  # type: ignore[attr-defined]
                self._error(401, "Sign in on this Mac first.")  # type: ignore[attr-defined]
                return
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length) if length else b""
            try:
                body = json.loads(raw.decode("utf-8")) if raw else {}
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._error(400, "Party JSON was not valid.")  # type: ignore[attr-defined]
                return
            state.party_name = str(body.get("name") or "Star Party")
            state.target = str(body.get("target") or "")
            state.party_open = True
            state.log("party open")
            self._json(200, {"party": _party(state)})  # type: ignore[attr-defined]
            return
        original(self)

    handler_cls.do_PUT = do_PUT  # type: ignore[method-assign]


def serve(root: Path, port: int = 8741, stacker: Optional[Stacker] = None) -> ThreadingHTTPServer:
    state = SmokeState(root, stacker or stack_with_astropy)
    handler = make_handler(state)
    _install_party_route(handler, state)
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    except OSError as exc:
        if port == 8741:
            raise SystemExit(
                "Port 8741 is in use. Close the other Star Party or set port in config.json"
            ) from exc
        raise
    httpd.state = state  # type: ignore[attr-defined]
    return httpd


def serve_in_thread(
    root: Path, stacker: Optional[Stacker] = None, port: int = 0
) -> tuple[str, Callable[[], None]]:
    httpd = serve(root, port=port, stacker=stacker)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    bound = httpd.server_address[1]

    def stop() -> None:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)

    return f"http://127.0.0.1:{bound}", stop


def main() -> None:
    root = Path(os.environ["STARPARTY_HOME"]).expanduser()
    httpd = serve(root, port=8741)
    state: SmokeState = httpd.state  # type: ignore[attr-defined]

    def _stop(signum: int, _frame: object) -> None:
        state.log(f"signal {signum}")
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    state.log(f"listening on 127.0.0.1:{httpd.server_address[1]}")
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        state.log("stopped")
