"""Mock Star Party host API and host page (DESIGN.md section 3.6).

Stdlib only. Binds 127.0.0.1. The host page under /host/ is the real static
files. Scenarios are switched with ``POST /__mock/scenario``.

The fixture host key is a published test value, not a credential.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import secrets
import struct
import sys
import threading
import time
import urllib.parse
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

FIXTURE_KEY = "hk_test_fixture_not_a_secret"
ADVERTISED_PORT = 8741
API_VERSION = 1
APP_VERSION = "0.1.0"
TUNNEL_FIXTURE_URL = "https://abc-def.trycloudflare.com"
COOKIE = "sp_host"
STATIC = Path(__file__).resolve().parents[1] / "static"

SCENARIOS = (
    "idle",
    "searching",
    "connected",
    "frames_ticking",
    "reconnecting",
    "error",
    "disk_full",
    "invite_revoked",
    "cpu_fallback",
    "metal",
    "tunnel_error",
    "status_error",
    "no_party",
    "no_addresses",
)

ASIAIR_KEYS = (
    "state",
    "address",
    "via",
    "share",
    "shares",
    "frames_seen_new",
    "frames_pulled",
    "frames_skipped_calibration",
    "frames_skipped_duplicate",
    "last_frame_at",
    "current_file",
    "current_bytes",
    "current_total",
    "reconnect_attempt",
    "next_retry_in_s",
    "paused_reason",
    "last_error",
    "steps",
)

PLAIN_UNREACHABLE = (
    "Cannot see an ASIAIR on this network. Join its Wi-Fi (ASIAIR_...) or check the address."
)
PLAIN_DISK = (
    "The host's disk is full. Free some space and new frames will pull again. Nothing was deleted."
)
PLAIN_DISK_PULL = (
    "Paused because the disk is full. Frames stay on the ASIAIR until there is space."
)
PLAIN_CPU = "CUDA is not available, so stacking is using the CPU."
WINDOWS_HINT = (
    "Windows may ask to allow Star Party Host on private networks. Click Allow access."
)
MAC_FIREWALL = (
    "macOS may ask to allow incoming connections. Allow Star Party Host if you want guests to connect."
)
MAC_LOCAL = (
    "macOS may ask for Local Network permission. Allow Star Party Host under "
    "Privacy and Security, Local Network."
)
TUNNEL_FAIL = "The tunnel did not start. Check that cloudflared is installed, then try again."

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}


class MockProblem(Exception):
    """A contract error the page can show in plain words."""

    def __init__(self, status: int, detail: str, retry_after: int | None = None) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.retry_after = retry_after


@dataclass
class Response:
    status: int
    content_type: str
    body: bytes
    set_cookie: str | None = None
    clear_cookie: bool = False
    retry_after: int | None = None


def json_response(status: int, payload: dict[str, Any], **kwargs: Any) -> Response:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return Response(status, "application/json; charset=utf-8", body, **kwargs)


def problem_response(exc: MockProblem) -> Response:
    return json_response(
        exc.status,
        {"detail": exc.detail},
        retry_after=exc.retry_after,
    )


def blank_asiair() -> dict[str, Any]:
    return {
        "state": "idle",
        "address": None,
        "via": None,
        "share": None,
        "shares": [],
        "frames_seen_new": 0,
        "frames_pulled": 0,
        "frames_skipped_calibration": 0,
        "frames_skipped_duplicate": 0,
        "last_frame_at": None,
        "current_file": None,
        "current_bytes": 0,
        "current_total": 0,
        "reconnect_attempt": 0,
        "next_retry_in_s": None,
        "paused_reason": None,
        "last_error": None,
        "steps": [],
    }


def _party() -> dict[str, Any]:
    return {
        "id": 1,
        "name": "Friday party",
        "stack_id": "ab12cd34ef56",
        "target": "M42",
        "status": "open",
        "members": 3,
    }


def _stack(subs: int) -> dict[str, Any]:
    return {
        "stack_id": "ab12cd34ef56",
        "party_id": 1,
        "subs": subs,
        "preview_url": "/api/stacks/ab12cd34ef56/live/preview.jpg",
    }


def _connected_asiair(now: float) -> dict[str, Any]:
    asiair = blank_asiair()
    asiair.update(
        {
            "state": "connected",
            "address": "10.0.0.1",
            "via": "hotspot",
            "share": "EMMC Images",
            "shares": ["EMMC Images", "Udisk Images"],
            "frames_seen_new": 48,
            "frames_pulled": 40,
            "frames_skipped_calibration": 6,
            "frames_skipped_duplicate": 2,
            "last_frame_at": now - 12,
            "current_file": "Light_0040.fit",
            "current_bytes": 30_000_000,
            "current_total": 52_188_480,
            "steps": [
                {
                    "method": "hotspot",
                    "host": "10.0.0.1",
                    "ok": True,
                    "detail": "SMB guest login succeeded.",
                },
                {
                    "method": "mdns",
                    "host": "asiair.local",
                    "ok": True,
                    "detail": "Same host as the hotspot.",
                },
            ],
        }
    )
    return asiair


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def preview_png() -> bytes:
    width, height = 240, 180
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            glow = max(0, 180 - int(((x - 120) ** 2 + (y - 90) ** 2) ** 0.5))
            raw.extend((40 + glow // 3, 12, 18, 255))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    compressed = zlib.compress(bytes(raw), 9)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", compressed) + _png_chunk(b"IEND", b"")


PREVIEW_PNG = preview_png()


def qr_svg(text: str) -> str:
    n = 29
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    blob = digest
    while len(blob) < 160:
        blob += hashlib.sha256(blob).digest()

    def finder(x: int, y: int) -> bool | None:
        for origin_x, origin_y in ((0, 0), (n - 7, 0), (0, n - 7)):
            if origin_x <= x < origin_x + 7 and origin_y <= y < origin_y + 7:
                local_x, local_y = x - origin_x, y - origin_y
                edge = local_x in (0, 6) or local_y in (0, 6)
                core = 2 <= local_x <= 4 and 2 <= local_y <= 4
                return edge or core
        return None

    cell = 6
    quiet = 2
    span = (n + quiet * 2) * cell
    rects: list[str] = []
    for y in range(n):
        for x in range(n):
            found = finder(x, y)
            if found is None:
                bit_index = (y * n + x) % (len(blob) * 8)
                on = (blob[bit_index // 8] >> (bit_index % 8)) & 1
            else:
                on = found
            if not on:
                continue
            left = (x + quiet) * cell
            top = (y + quiet) * cell
            rects.append(f'<rect x="{left}" y="{top}" width="{cell}" height="{cell}"/>')
    body = "".join(rects)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {span} {span}" '
        f'width="{span}" height="{span}" role="img">'
        f'<rect width="{span}" height="{span}" fill="#ffffff"/>'
        f'<g fill="#161616">{body}</g></svg>'
    )


def iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_invite_token() -> str:
    encoded = base64.urlsafe_b64encode(secrets.token_bytes(24)).decode("ascii")
    return "spi_" + encoded.rstrip("=")


def cookie_value(header: str | None, name: str) -> str | None:
    if not header:
        return None
    for part in header.split(";"):
        piece = part.strip()
        if piece.startswith(name + "="):
            return piece[len(name) + 1 :]
    return None


def _int_in(value: Any, low: int, high: int, message: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise MockProblem(422, message)
    if value < low or value > high:
        raise MockProblem(422, message)
    return value


class MockApp:
    """In-memory host API. Methods lock themselves."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.log: list[dict[str, Any]] = []
        self.qr_texts: list[str] = []
        self.sessions: dict[str, float] = {}
        self.failures: list[float] = []
        self.started = time.time()
        self.scenario = "idle"
        self.fail_status = False
        self.retry_deadline: float | None = None
        self.party: dict[str, Any] | None = None
        self.backend: dict[str, Any] = {}
        self.storage: dict[str, Any] = {}
        self.lan_enabled = False
        self.lan_addresses: list[str] = []
        self.lan_chosen: str | None = None
        self.tunnel_state = "off"
        self.tunnel_url: str | None = None
        self.tunnel_error: str | None = None
        self.tunnel_restarts = 0
        self.hints: dict[str, str | None] = {}
        self.asiair: dict[str, Any] = blank_asiair()
        self.ingest: dict[str, Any] = {}
        self.stacks: list[dict[str, Any]] = []
        self.invites: list[dict[str, Any]] = []
        self._reset()
        self._apply("idle")

    def __repr__(self) -> str:
        return f"MockApp(scenario={self.scenario!r})"

    def set_scenario(self, name: str, keep: bool = False) -> None:
        if name not in SCENARIOS:
            raise MockProblem(400, "Unknown scenario.")
        with self.lock:
            if keep:
                self.scenario = name
                self.fail_status = name == "status_error"
                return
            sessions = dict(self.sessions)
            failures = list(self.failures)
            self._reset()
            self.sessions = sessions
            self.failures = failures
            self._apply(name)

    def record(self, method: str, path: str, body: Any, status: int) -> None:
        stored = body
        if isinstance(body, dict):
            stored = {}
            for key, value in body.items():
                if key in {"key", "token"}:
                    stored[key] = "<redacted>"
                else:
                    stored[key] = value
        with self.lock:
            self.log.append(
                {
                    "method": method,
                    "path": path,
                    "body": stored,
                    "status": status,
                    "at": time.time(),
                }
            )
            if len(self.log) > 500:
                del self.log[:100]

    def dispatch(
        self,
        method: str,
        path: str,
        query: str,
        body: dict[str, Any] | None,
        headers: Any,
    ) -> Response:
        if path.startswith("/__mock"):
            return self._control(method, path, body)
        if method == "GET" and path.startswith("/api/stacks/") and path.endswith("/live/preview.jpg"):
            return Response(200, "image/png", PREVIEW_PNG)
        if path == "/host" or path.startswith("/host/"):
            if path.startswith("/host/api/"):
                return self._api(method, path, query, body, headers)
            if method != "GET":
                raise MockProblem(405, "That action is not available.")
            return self._static(path)
        raise MockProblem(404, "That page is not available.")

    def _control(self, method: str, path: str, body: dict[str, Any] | None) -> Response:
        if method == "POST" and path == "/__mock/scenario":
            payload = body or {}
            name = payload.get("scenario")
            if not isinstance(name, str):
                raise MockProblem(400, "Name a scenario.")
            self.set_scenario(name, keep=bool(payload.get("keep")))
            return json_response(200, {"ok": True, "scenario": name})
        if method == "GET" and path == "/__mock/requests":
            with self.lock:
                logged = list(self.log)
            return json_response(200, {"requests": logged})
        raise MockProblem(404, "That page is not available.")

    def _api(
        self,
        method: str,
        path: str,
        query: str,
        body: dict[str, Any] | None,
        headers: Any,
    ) -> Response:
        public = (method == "GET" and path == "/host/api/health") or (
            method == "POST" and path == "/host/api/session"
        )
        if not public:
            self._require(headers)
        if method == "GET" and path == "/host/api/health":
            return json_response(200, self.health())
        if method == "POST" and path == "/host/api/session":
            token = self.login((body or {}).get("key"))
            return json_response(200, {"ok": True}, set_cookie=self._cookie(token))
        if method == "POST" and path == "/host/api/logout":
            self.logout(headers)
            return json_response(200, {"ok": True}, clear_cookie=True)
        if method == "GET" and path == "/host/api/status":
            return json_response(200, self.status())
        if method == "GET" and path == "/host/api/readiness":
            return json_response(200, self._readiness_dict())
        if method == "GET" and path == "/host/api/party":
            return json_response(200, {"party": self.get_party()})
        if method == "PUT" and path == "/host/api/party":
            return json_response(200, {"party": self.put_party(body or {})})
        if method == "POST" and path == "/host/api/party/end":
            return json_response(200, self.end_party())
        if method == "POST" and path == "/host/api/asiair/connect":
            return json_response(202, self.connect((body or {}).get("manual_host", None)))
        if method == "POST" and path == "/host/api/asiair/disconnect":
            return json_response(200, self.disconnect())
        if method == "GET" and path == "/host/api/asiair":
            return json_response(200, self.asiair_status())
        if method == "POST" and path == "/host/api/network/lan":
            payload = body or {}
            enabled = payload.get("enabled")
            if not isinstance(enabled, bool):
                raise MockProblem(422, "Say whether LAN sharing is on.")
            try:
                info = self.set_lan(enabled, payload.get("address"))
            except MockProblem as exc:
                if exc.status == 409:
                    raise
                raise
            return json_response(200, {"lan": info})
        if method == "POST" and path == "/host/api/network/tunnel":
            payload = body or {}
            enabled = payload.get("enabled")
            if not isinstance(enabled, bool):
                raise MockProblem(422, "Say whether the tunnel is on.")
            status, info = self.set_tunnel(enabled)
            return json_response(status, {"tunnel": info})
        if method == "GET" and path == "/host/api/qr":
            params = urllib.parse.parse_qs(query, keep_blank_values=True)
            text = params.get("text", [""])[0]
            svg = self.make_qr(text)
            return Response(200, "image/svg+xml", svg.encode("utf-8"))
        if method == "POST" and path == "/host/api/invites":
            return json_response(201, self.create_invite(body or {}))
        if method == "GET" and path == "/host/api/invites":
            return json_response(200, {"invites": self.list_invites()})
        if method == "DELETE" and path.startswith("/host/api/invites/"):
            invite_id = urllib.parse.unquote(path.removeprefix("/host/api/invites/"))
            self.revoke(invite_id)
            return json_response(200, {"ok": True})
        raise MockProblem(404, "That page is not available.")

    def _require(self, headers: Any) -> None:
        auth = headers.get("Authorization") or ""
        if auth.startswith("Bearer "):
            if auth[7:].strip() == FIXTURE_KEY:
                return
            raise MockProblem(401, "Sign in with the host key.")
        token = cookie_value(headers.get("Cookie"), COOKIE)
        if token and self._session_ok(token):
            return
        raise MockProblem(401, "Sign in with the host key.")

    def _session_ok(self, token: str) -> bool:
        with self.lock:
            expiry = self.sessions.get(token)
            if expiry is None:
                return False
            if expiry < time.time():
                self.sessions.pop(token, None)
                return False
            return True

    def _cookie(self, token: str) -> str:
        return f"{COOKIE}={token}; HttpOnly; SameSite=Strict; Path=/host; Max-Age=43200"

    def health(self) -> dict[str, Any]:
        return {
            "ok": True,
            "app": "starparty-host",
            "version": APP_VERSION,
            "api_version": API_VERSION,
            "mode": "host",
        }

    def login(self, key: Any) -> str:
        now = time.time()
        with self.lock:
            self.failures = [stamp for stamp in self.failures if now - stamp < 60]
            if isinstance(key, str) and key == FIXTURE_KEY:
                self.failures.clear()
                token = "sess_" + secrets.token_urlsafe(18)
                self.sessions[token] = now + 12 * 3600
                return token
            if len(self.failures) >= 3:
                raise MockProblem(
                    429,
                    "Too many sign-in attempts. Wait a minute and try again.",
                    retry_after=60,
                )
            self.failures.append(now)
        raise MockProblem(401, "That key was not recognized. Paste the key the console printed.")

    def logout(self, headers: Any) -> None:
        token = cookie_value(headers.get("Cookie"), COOKIE)
        if not token:
            return
        with self.lock:
            self.sessions.pop(token, None)

    def status(self) -> dict[str, Any]:
        with self.lock:
            if self.fail_status:
                raise MockProblem(500, "Status is temporarily unavailable.")
            self._maybe_bump()
            return self._status_dict()

    def asiair_status(self) -> dict[str, Any]:
        with self.lock:
            return self._asiair_public()

    def get_party(self) -> dict[str, Any] | None:
        with self.lock:
            return dict(self.party) if self.party else None

    def put_party(self, body: dict[str, Any]) -> dict[str, Any]:
        name = body.get("name")
        target = body.get("target", "")
        if not isinstance(name, str) or not name.strip():
            raise MockProblem(422, "Enter a party name.")
        if target is not None and not isinstance(target, str):
            raise MockProblem(422, "Enter a target name.")
        name = name.strip()
        if len(name) > 80:
            raise MockProblem(422, "That party name is too long.")
        target_text = target.strip() if isinstance(target, str) else ""
        if len(target_text) > 80:
            raise MockProblem(422, "That target name is too long.")
        with self.lock:
            if self.party is None:
                self.party = {
                    "id": 1,
                    "name": name,
                    "stack_id": "ab12cd34ef56",
                    "target": target_text or None,
                    "status": "open",
                    "members": 1,
                }
                self.stacks = [_stack(0)]
            else:
                self.party["name"] = name
                self.party["target"] = target_text or None
            return dict(self.party)

    def end_party(self) -> dict[str, bool]:
        with self.lock:
            if self.party:
                self.party["status"] = "closed"
            for invite in self.invites:
                invite["revoked"] = True
        return {"ok": True}

    def connect(self, manual_host: Any) -> dict[str, Any]:
        if manual_host is not None and not isinstance(manual_host, str):
            raise MockProblem(422, "Enter an address like 10.0.0.1.")
        cleaned: str | None
        if isinstance(manual_host, str):
            cleaned = manual_host.strip() or None
        else:
            cleaned = None
        if cleaned is not None and (
            any(char in cleaned for char in "/\\ ?#:") or len(cleaned) > 64
        ):
            raise MockProblem(422, "Enter an address like 10.0.0.1, without a share path.")
        with self.lock:
            if cleaned is not None:
                self.asiair["address"] = cleaned
                self.asiair["via"] = "manual"
            self.asiair["state"] = "searching"
            self.asiair["last_error"] = None
            self.asiair["paused_reason"] = None
            self.scenario = "searching"
            self.retry_deadline = None
            self.asiair["next_retry_in_s"] = None
            return self._asiair_public()

    def disconnect(self) -> dict[str, Any]:
        with self.lock:
            kept = {
                "frames_seen_new": self.asiair["frames_seen_new"],
                "frames_pulled": self.asiair["frames_pulled"],
                "frames_skipped_calibration": self.asiair["frames_skipped_calibration"],
                "frames_skipped_duplicate": self.asiair["frames_skipped_duplicate"],
                "last_frame_at": self.asiair["last_frame_at"],
            }
            self.asiair = blank_asiair()
            self.asiair.update(kept)
            self.scenario = "idle"
            self.retry_deadline = None
            return self._asiair_public()

    def set_lan(self, enabled: bool, address: Any) -> dict[str, Any]:
        with self.lock:
            if enabled:
                chosen = address if address else None
                if chosen is not None and not isinstance(chosen, str):
                    raise MockProblem(422, "Choose a private network address.")
                if chosen is not None and chosen not in self.lan_addresses:
                    raise MockProblem(409, "That address is not a private network address on this computer.")
                if chosen is None:
                    if not self.lan_addresses:
                        raise MockProblem(409, "No private network address is available.")
                    chosen = self.lan_addresses[0]
                self.lan_enabled = True
                self.lan_chosen = chosen
            else:
                self.lan_enabled = False
                self.lan_chosen = None
            return self._lan_info()

    def set_tunnel(self, enabled: bool) -> tuple[int, dict[str, Any]]:
        with self.lock:
            if enabled:
                self.tunnel_state = "starting"
                self.tunnel_url = None
                self.tunnel_error = None
                return 202, self._tunnel_info()
            self.tunnel_state = "off"
            self.tunnel_url = None
            self.tunnel_error = None
            return 200, self._tunnel_info()

    def make_qr(self, text: str) -> str:
        if len(text) > 512:
            raise MockProblem(422, "That text is too long for a QR code.")
        if text == "":
            raise MockProblem(422, "Enter the text to encode.")
        with self.lock:
            self.qr_texts.append(text)
            if len(self.qr_texts) > 100:
                del self.qr_texts[:20]
        return qr_svg(text)

    def create_invite(self, body: dict[str, Any]) -> dict[str, Any]:
        label = body.get("label", "")
        if not isinstance(label, str):
            raise MockProblem(422, "The label must be text.")
        if len(label) > 80:
            raise MockProblem(422, "The label is too long.")
        ttl = _int_in(
            body.get("ttl_minutes", 240),
            5,
            10080,
            "Expiry must be between 5 and 10080 minutes.",
        )
        uses = _int_in(
            body.get("max_uses", 10),
            1,
            100,
            "Max uses must be between 1 and 100.",
        )
        now = time.time()
        token = new_invite_token()
        invite = {
            "id": "inv_" + secrets.token_urlsafe(6),
            "label": label,
            "created": now,
            "expires": now + ttl * 60,
            "max_uses": uses,
            "uses": 0,
            "revoked": False,
        }
        with self.lock:
            self.invites.append(invite)
            links = self._links(token)
            view = self._invite_view(invite, now)
        view.pop("created_at", None)
        view.pop("revoked", None)
        view.pop("state", None)
        return {
            "id": invite["id"],
            "token": token,
            "label": invite["label"],
            "expires_at": iso(invite["expires"]),
            "max_uses": uses,
            "uses": 0,
            "links": links,
        }

    def list_invites(self) -> list[dict[str, Any]]:
        now = time.time()
        with self.lock:
            return [self._invite_view(invite, now) for invite in self.invites]

    def revoke(self, invite_id: str) -> None:
        with self.lock:
            for invite in self.invites:
                if invite["id"] == invite_id:
                    invite["revoked"] = True
                    return
        raise MockProblem(404, "Unknown invite.")

    def _reset(self) -> None:
        self.started = time.time()
        self.scenario = "idle"
        self.fail_status = False
        self.retry_deadline = None
        self.party = _party()
        self.backend = {
            "requested": "auto",
            "active": "cuda",
            "gpu_name": "NVIDIA GeForce RTX 4060 Laptop GPU",
            "reason": None,
            "max_concurrent_stacks": 2,
        }
        self.storage = {
            "data_dir": "C:\\StarPartyHost\\data",
            "used_bytes": 12 * 2**30,
            "cap_bytes": 100 * 2**30,
            "free_bytes": 400 * 2**30,
            "full": False,
            "full_reason": None,
        }
        self.lan_enabled = False
        self.lan_addresses = ["192.168.1.20", "10.0.0.5"]
        self.lan_chosen = None
        self.tunnel_state = "off"
        self.tunnel_url = None
        self.tunnel_error = None
        self.tunnel_restarts = 0
        self.hints = {"firewall": WINDOWS_HINT, "local_network": None}
        self.asiair = blank_asiair()
        self.ingest = {
            "frames_pulled": 0,
            "frames_uploaded": 0,
            "frames_received_from_guests": 0,
            "last_frame_at": None,
            "queue": 0,
            "paused_reason": None,
            "last_error": None,
        }
        self.stacks = []
        self.invites = []
        self.log.clear()
        self.qr_texts.clear()

    def _apply_connected(self, now: float) -> None:
        self.asiair = _connected_asiair(now)
        self.ingest = {
            "frames_pulled": 40,
            "frames_uploaded": 38,
            "frames_received_from_guests": 4,
            "last_frame_at": now - 12,
            "queue": 1,
            "paused_reason": None,
            "last_error": None,
        }
        self.stacks = [_stack(42)]
        self.lan_enabled = True
        self.lan_chosen = "192.168.1.20"
        self.tunnel_state = "up"
        self.tunnel_url = TUNNEL_FIXTURE_URL
        self.tunnel_error = None

    def _apply(self, name: str) -> None:
        now = time.time()
        self.scenario = name
        self.fail_status = False
        self.retry_deadline = None
        if name == "idle":
            return
        if name == "searching":
            self.asiair["state"] = "searching"
            self.asiair["steps"] = [
                {"method": "hotspot", "host": "10.0.0.1", "ok": False, "detail": "No reply yet."},
                {"method": "bonjour", "host": "", "ok": False, "detail": "Looking for ASIAIR services."},
            ]
            return
        if name in {"connected", "frames_ticking", "cpu_fallback", "metal", "disk_full", "invite_revoked", "status_error"}:
            self._apply_connected(now)
        if name == "frames_ticking":
            self.scenario = "frames_ticking"
        if name == "cpu_fallback":
            self.backend = {
                "requested": "auto",
                "active": "cpu",
                "gpu_name": None,
                "reason": PLAIN_CPU,
                "max_concurrent_stacks": 2,
            }
        if name == "metal":
            self.backend = {
                "requested": "auto",
                "active": "metal",
                "gpu_name": "Apple M1",
                "reason": None,
                "max_concurrent_stacks": 1,
            }
            self.hints = {"firewall": MAC_FIREWALL, "local_network": MAC_LOCAL}
        if name == "disk_full":
            cap = 100 * 2**30
            self.storage = {
                "data_dir": "C:\\StarPartyHost\\data",
                "used_bytes": cap,
                "cap_bytes": cap,
                "free_bytes": 1 * 2**30,
                "full": True,
                "full_reason": PLAIN_DISK,
            }
            self.asiair["paused_reason"] = "disk_full"
            self.asiair["last_error"] = PLAIN_DISK_PULL
            self.ingest["paused_reason"] = "disk_full"
            self.ingest["last_error"] = "Paused because the disk is full. Ask the host to free space."
        if name == "invite_revoked":
            self.invites.append(
                {
                    "id": "inv_samrevoked",
                    "label": "Sam",
                    "created": now - 3600,
                    "expires": now + 240 * 60,
                    "max_uses": 10,
                    "uses": 2,
                    "revoked": True,
                }
            )
        if name == "reconnecting":
            self.asiair = _connected_asiair(now)
            self.asiair["state"] = "reconnecting"
            self.asiair["reconnect_attempt"] = 3
            self.asiair["last_error"] = "The link to the ASIAIR dropped. Trying again."
            self.retry_deadline = now + 18
            self.stacks = [_stack(42)]
            self.ingest["frames_pulled"] = 40
            self.ingest["frames_uploaded"] = 38
            self.ingest["last_frame_at"] = now - 30
        if name == "error":
            self.asiair = blank_asiair()
            self.asiair["state"] = "error"
            self.asiair["last_error"] = PLAIN_UNREACHABLE
            self.asiair["steps"] = [
                {"method": "hotspot", "host": "10.0.0.1", "ok": False, "detail": "No reply."},
                {
                    "method": "gateway",
                    "host": "192.168.1.1",
                    "ok": False,
                    "detail": "SMB guest login failed.",
                },
                {
                    "method": "subnet",
                    "host": "192.168.1.0/24",
                    "ok": False,
                    "detail": "No ASIAIR share answered.",
                },
            ]
        if name == "tunnel_error":
            self._apply_connected(now)
            self.tunnel_state = "error"
            self.tunnel_url = None
            self.tunnel_error = TUNNEL_FAIL
            self.tunnel_restarts = 2
        if name == "status_error":
            self.fail_status = True
        if name == "no_party":
            self.party = None
            self.stacks = []
            self.asiair = blank_asiair()
        if name == "no_addresses":
            self.lan_addresses = []
            self.lan_enabled = False
            self.lan_chosen = None

    def _maybe_bump(self) -> None:
        if self.scenario != "frames_ticking":
            return
        self.asiair["frames_pulled"] += 1
        self.asiair["frames_seen_new"] += 1
        self.ingest["frames_pulled"] += 1
        self.ingest["frames_uploaded"] += 1
        now = time.time()
        self.asiair["last_frame_at"] = now
        self.ingest["last_frame_at"] = now
        pulled = self.asiair["frames_pulled"]
        self.asiair["current_file"] = f"Light_{pulled:04d}.fit"
        if self.stacks:
            self.stacks[0]["subs"] += 1

    def _readiness(self) -> dict[str, Any]:
        active = str(self.backend.get("active") or "cpu")
        gpu_name = self.backend.get("gpu_name")
        disk_full = bool(self.storage.get("full"))
        if disk_full:
            return {
                "kind": "incapable",
                "capable": False,
                "gpu": False,
                "backend": active,
                "gpu_name": gpu_name,
                "show_warning": True,
                "blocks_hosting": False,
                "title": "This computer is not ready to stack",
                "body": "A stacking-capable computer, preferably with a GPU for fast live stacking, is recommended before hosting a Star Party.",
            }
        if active in {"cuda", "metal"}:
            return {
                "kind": "gpu_ready",
                "capable": True,
                "gpu": True,
                "backend": active,
                "gpu_name": gpu_name,
                "show_warning": False,
                "blocks_hosting": False,
                "title": "GPU ready for live stacking",
                "body": "This computer has a GPU available for fast live stacking.",
            }
        return {
            "kind": "cpu_only",
            "capable": True,
            "gpu": False,
            "backend": "cpu",
            "gpu_name": None,
            "show_warning": True,
            "blocks_hosting": False,
            "title": "CPU-only stacking on this computer",
            "body": "A stacking-capable computer with a GPU is recommended for fast live stacking. This host can still stack frames on the CPU.",
        }

    def _readiness_dict(self) -> dict[str, Any]:
        active = str(self.backend.get("active") or "cpu")
        requested = str(self.backend.get("requested") or "auto")
        fallback = requested in {"auto", "cuda", "metal"} and active == "cpu"
        gpu_name = self.backend.get("gpu_name")
        return {
            "requirements": {
                "minimum": {
                    "ram_gb": 8,
                    "cpu_cores": 4,
                    "free_disk_gb": 20,
                    "vram_gb": 0,
                    "gpu": "Optional. CPU stacking works, but live updates are slower.",
                },
                "recommended": {
                    "ram_gb": 16,
                    "cpu_cores": 6,
                    "free_disk_gb": 80,
                    "vram_gb": 6,
                    "gpu": "NVIDIA GPU with 6 GB VRAM or more (RTX 2060 class), with CUDA/CuPy installed.",
                },
            },
            "hardware": {
                "gpu_model": gpu_name,
                "vram_bytes": 8 * 2**30 if gpu_name else None,
                "ram_bytes": 16 * 2**30,
                "cpu_cores": 8,
                "free_disk_bytes": 400 * 2**30,
                "stack_backend_requested": requested,
                "stack_backend_active": active,
                "gpu_stacking_active": active in {"cuda", "metal"},
            },
            "gpu_fallback": {
                "show": fallback,
                "title": "GPU stacking is not active" if fallback else None,
                "body": (
                    "STACK_BACKEND=auto fell back to the CPU. This host is not using the GPU, "
                    "so live stacking will be slower than a CUDA or Metal machine."
                ) if fallback else None,
            },
            "tier": "medium" if fallback else "large",
            "tier_label": "Medium" if fallback else "Large",
            "max_party_size": 8 if fallback else 12,
            "meets_minimum": True,
            "meets_recommended": not fallback,
        }

    def _status_dict(self) -> dict[str, Any]:
        party = dict(self.party) if self.party else None
        return {
            "version": APP_VERSION,
            "api_version": API_VERSION,
            "uptime_s": int(time.time() - self.started),
            "mode": "host",
            "party": party,
            "backend": dict(self.backend),
            "readiness": {**self._readiness_dict(), **self._readiness()},
            "storage": dict(self.storage),
            "network": {
                "port": ADVERTISED_PORT,
                "lan": self._lan_info(),
                "tunnel": self._tunnel_info(),
                "hints": dict(self.hints),
            },
            "asiair": self._asiair_public(),
            "ingest": dict(self.ingest),
            "stacks": [dict(stack) for stack in self.stacks],
        }

    def _asiair_public(self) -> dict[str, Any]:
        data = dict(self.asiair)
        data["shares"] = list(self.asiair["shares"])
        data["steps"] = [dict(step) for step in self.asiair["steps"]]
        if self.retry_deadline is not None and data["state"] == "reconnecting":
            data["next_retry_in_s"] = max(0.0, round(self.retry_deadline - time.time(), 1))
        for key in ASIAIR_KEYS:
            data.setdefault(key, None)
        return {key: data[key] for key in ASIAIR_KEYS}

    def _lan_info(self) -> dict[str, Any]:
        url = None
        if self.lan_enabled and self.lan_chosen:
            url = f"http://{self.lan_chosen}:{ADVERTISED_PORT}"
        return {
            "enabled": self.lan_enabled,
            "addresses": list(self.lan_addresses),
            "chosen": self.lan_chosen,
            "url": url,
        }

    def _tunnel_info(self) -> dict[str, Any]:
        return {
            "state": self.tunnel_state,
            "url": self.tunnel_url,
            "error": self.tunnel_error,
            "restarts": self.tunnel_restarts,
        }

    def _links(self, token: str) -> dict[str, str | None]:
        lan = None
        if self.lan_enabled and self.lan_chosen:
            lan = f"http://{self.lan_chosen}:{ADVERTISED_PORT}/join?invite={token}"
        tunnel = None
        if self.tunnel_state == "up" and self.tunnel_url:
            tunnel = f"{self.tunnel_url}/join?invite={token}"
        return {"lan": lan, "tunnel": tunnel}

    def _invite_state(self, invite: dict[str, Any], now: float) -> str:
        if invite["revoked"]:
            return "revoked"
        if now >= invite["expires"]:
            return "expired"
        if invite["uses"] >= invite["max_uses"]:
            return "exhausted"
        return "active"

    def _invite_view(self, invite: dict[str, Any], now: float) -> dict[str, Any]:
        return {
            "id": invite["id"],
            "label": invite["label"],
            "created_at": iso(invite["created"]),
            "expires_at": iso(invite["expires"]),
            "max_uses": invite["max_uses"],
            "uses": invite["uses"],
            "revoked": invite["revoked"],
            "state": self._invite_state(invite, now),
        }

    def _static(self, path: str) -> Response:
        rel = "index.html" if path in {"/host", "/host/"} else path[len("/host/") :]
        rel = urllib.parse.unquote(rel)
        if rel.startswith("/") or "\\" in rel or "\x00" in rel or ".." in rel.split("/"):
            raise MockProblem(404, "That page is not available.")
        root = STATIC.resolve()
        candidate = (root / rel).resolve()
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise MockProblem(404, "That page is not available.") from exc
        if not candidate.is_file():
            raise MockProblem(404, "That page is not available.")
        mime = MIME.get(candidate.suffix.lower(), "application/octet-stream")
        payload = candidate.read_bytes()
        if candidate.name == "index.html":
            payload = payload.replace(b"__STARPARTY_PORT__", str(ADVERTISED_PORT).encode("ascii"))
        return Response(200, mime, payload)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "StarPartyHostMock"

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        self._handle()

    def do_POST(self) -> None:  # noqa: N802
        self._handle()

    def do_PUT(self) -> None:  # noqa: N802
        self._handle()

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle()

    def _handle(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        length = 0
        raw_length = self.headers.get("Content-Length", "0") or "0"
        try:
            length = int(raw_length)
        except ValueError:
            length = -1
        if length < 0 or length > 1_000_000:
            self._send(problem_response(MockProblem(413, "That request is too large.")))
            return
        raw = self.rfile.read(length) if length else b""
        body: dict[str, Any] | None = None
        if raw:
            try:
                parsed_body = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                response = problem_response(MockProblem(400, "The request body was not valid JSON."))
                self.server.app.record(self.command, parsed.path, None, response.status)  # type: ignore[attr-defined]
                self._send(response)
                return
            if not isinstance(parsed_body, dict):
                response = problem_response(MockProblem(400, "The request body was not a JSON object."))
                self.server.app.record(self.command, parsed.path, None, response.status)  # type: ignore[attr-defined]
                self._send(response)
                return
            body = parsed_body
        try:
            response = self.server.app.dispatch(  # type: ignore[attr-defined]
                self.command, parsed.path, parsed.query, body, self.headers
            )
        except MockProblem as exc:
            response = problem_response(exc)
        except Exception as exc:
            print(f"mock error: {type(exc).__name__}", file=sys.stderr)
            response = problem_response(MockProblem(500, "The mock hit an unexpected error."))
        logged_path = parsed.path
        self.server.app.record(self.command, logged_path, body, response.status)  # type: ignore[attr-defined]
        self._send(response)

    def _send(self, response: Response) -> None:
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(response.body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if response.retry_after is not None:
            self.send_header("Retry-After", str(response.retry_after))
        if response.set_cookie:
            self.send_header("Set-Cookie", response.set_cookie)
        if response.clear_cookie:
            self.send_header(
                "Set-Cookie",
                f"{COOKIE}=; HttpOnly; SameSite=Strict; Path=/host; Max-Age=0",
            )
        self.end_headers()
        self.wfile.write(response.body)


class RunningMock:
    """A mock bound to 127.0.0.1. ``close`` stops the thread and the port."""

    def __init__(self, httpd: ThreadingHTTPServer, thread: threading.Thread, app: MockApp) -> None:
        self.httpd = httpd
        self.thread = thread
        self.app = app
        host, port = httpd.server_address[:2]
        self.base = f"http://{host}:{port}"
        self.fixture_key = FIXTURE_KEY

    def __repr__(self) -> str:
        return f"RunningMock(base={self.base!r})"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def set_scenario(self, name: str, keep: bool = False) -> None:
        self.app.set_scenario(name, keep=keep)

    def requests(self) -> list[dict[str, Any]]:
        with self.app.lock:
            return list(self.app.log)

    def qr_texts(self) -> list[str]:
        with self.app.lock:
            return list(self.app.qr_texts)


def serve(host: str = "127.0.0.1", port: int = 0, scenario: str = "idle") -> RunningMock:
    """Start the mock. ``port`` 0 picks a free port. Only 127.0.0.1 is accepted."""
    if host != "127.0.0.1":
        raise ValueError("The mock binds to 127.0.0.1 only.")
    app = MockApp()
    if scenario != "idle":
        app.set_scenario(scenario)
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.app = app  # type: ignore[attr-defined]
    ready = threading.Event()

    def run() -> None:
        ready.set()
        httpd.serve_forever(poll_interval=0.1)

    thread = threading.Thread(target=run, name="host-web-mock", daemon=True)
    thread.start()
    ready.wait(timeout=2)
    return RunningMock(httpd, thread, app)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mock Star Party host API and host page")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8755)
    parser.add_argument("--scenario", default="connected", choices=SCENARIOS)
    args = parser.parse_args(argv)
    if args.host != "127.0.0.1":
        print("The mock binds to 127.0.0.1 only.", file=sys.stderr)
        return 2
    running = serve(args.host, args.port, scenario=args.scenario)
    print(f"Host page: {running.base}/host/", flush=True)
    print("Paste the fixture host key from FIXTURE_KEY in this file.", flush=True)
    try:
        running.thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        running.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
