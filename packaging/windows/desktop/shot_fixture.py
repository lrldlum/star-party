"""Local pages for desktop-window screenshots. Not part of the host."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WEB = ROOT / "backend" / "app" / "static" / "webapp"

import sys
sys.path.insert(0, str(ROOT / "backend"))
from app.webapp import index_html  # noqa: E402

PARTY = {
    "id": 1,
    "name": "Orion",
    "name_is_default": False,
    "state": "active",
    "status": "live",
    "night_label": "Dec 2",
    "vote_closes_at": "2026-12-02T08:00:00+00:00",
    "closed_at": None,
    "host": {"id": 1, "display_name": "Host"},
    "is_host": True,
    "is_member": True,
    "viewer_signed_in": True,
    "nominations": [],
    "leading_id": None,
    "target_id": 1,
    "viewer_location": None,
    "target": {"name": "M42 · Orion Nebula", "ra": 83.822, "dec": -5.391, "target_id": 1, "visibility": None},
    "member_count": 1,
    "members": [{"id": 1, "display_name": "Host", "is_host": True, "shooting": True}],
    "rigs_shooting": 1,
    "previous_stacks": [],
    "stack": {
        "name": "M42",
        "accepted_count": 12,
        "received_count": 12,
        "total_exposure": 3600,
        "status": "integrating",
        "preview_url": "/preview.png",
        "stack_version": 3,
        "engine_stack_id": "abc123abc123",
        "masters": [
            {"channel": "color", "subs": 8, "exposure_s": 2400, "members": ["Host"], "has_master": True, "empty": False},
            {"channel": "Ha", "subs": 4, "exposure_s": 1200, "members": ["Host"], "has_master": True, "empty": False},
        ],
    },
}
RIG = {
    "id": 1,
    "name": "Backyard Newt",
    "is_default": True,
    "camera": {"model": "ZWO ASI2600MC Pro", "color": "osc", "pixel_um": 3.76, "width_px": 6248, "height_px": 4176},
    "telescope": {"model": "600 mm Newtonian", "aperture_mm": 150, "focal_mm": 600},
    "mount": {"model": "ZWO AM5"},
    "reducer": {"model": "None", "factor": 1},
    "binning": 1,
    "computed": {
        "effective_focal_mm": 600, "f_ratio": 4, "image_scale_arcsec_px": 1.29,
        "fov_deg": [2.1, 1.4], "fov_arcmin": [126.0, 84.0], "binned_px": [6248, 4176], "label": "1.29\"/px",
    },
}
ME = {"user": {"id": 1, "display_name": "Host", "email": "host@localhost"}, "stats": {"sub_count": 12, "exposure_s": 3600, "target_count": 1}}


def _preview() -> bytes:
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (1200, 800), (6, 12, 22))
    draw = ImageDraw.Draw(im)
    cx, cy = 600, 400
    for r, color in ((220, (40, 70, 110)), (140, (90, 140, 170)), (70, (210, 230, 245))):
        draw.ellipse((cx - r, cy - int(r * 0.72), cx + r, cy + int(r * 0.72)), fill=color)
    draw.ellipse((cx - 18, cy - 18, cx + 18, cy + 18), fill=(255, 255, 255))
    import io
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


PREVIEW = _preview()


def body_for(path: str, query: str) -> bytes:
    if path == "/api/health":
        return json.dumps({"ok": True, "service": "stacktogether"}).encode()
    if path == "/api/me":
        return json.dumps(ME).encode()
    if path == "/api/me/rigs":
        return json.dumps({"rigs": [RIG]}).encode()
    if path.startswith("/api/me/subs"):
        return json.dumps({"subs": []}).encode()
    if path.startswith("/api/me/notifications"):
        return json.dumps({"notifications": []}).encode()
    if path == "/api/parties" or path.startswith("/api/parties"):
        if path in {"/api/parties", "/api/parties/"} or query.startswith("status="):
            return json.dumps({"parties": [PARTY]}).encode()
    if path == "/api/parties/1":
        return json.dumps({
            "viewer_id": 1,
            "sync": {"last_message_id": 1, "member_count": 1},
            "party": PARTY,
            "members": PARTY["members"],
            "leaderboard": [],
            "messages": [{"id": 1, "user_id": 1, "display_name": "Host", "body": "M42 is up.", "kind": "chat"}],
            "chat_unread": 0,
        }).encode()
    if path.startswith("/api/parties/1/messages"):
        return json.dumps({"messages": [{"id": 1, "user_id": 1, "display_name": "Host", "body": "M42 is up.", "kind": "chat"}], "deleted_ids": []}).encode()
    if path.startswith("/api/stacks") and "masters" in path and path.endswith("/preview"):
        return PREVIEW
    if path.startswith("/api/stacks") and path.endswith("/masters"):
        return json.dumps({"masters": PARTY["stack"]["masters"], "primary": "color"}).encode()
    if path.startswith("/api/stacks"):
        if "party_id" in query or path == "/api/stacks":
            return json.dumps({"stacks": [{"id": "abc123abc123", "name": "M42"}]}).encode()
        return json.dumps({"raw": None, "counts": {"accepted": 12}}).encode()
    if "/masters/downloads" in path:
        return json.dumps({"items": [], "target": "M42"}).encode()
    if "/leaderboard" in path:
        return json.dumps({"rows": []}).encode()
    return b"{}"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _send(self, code: int, payload: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        query = self.path.split("?", 1)[1] if "?" in self.path else ""
        if path == "/preview.png" or (path.startswith("/api/") and path.endswith("/preview")):
            self._send(200, PREVIEW, "image/png")
            return
        if path.startswith("/api/"):
            payload = body_for(path, query)
            kind = "image/png" if payload.startswith(b"\x89PNG") else "application/json"
            self._send(200, payload, kind)
            return
        rel = path.lstrip("/")
        file = WEB / rel
        if rel and file.is_file():
            data = file.read_bytes()
            ext = file.suffix.lower()
            ctype = {".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".ico": "image/x-icon",
                     ".ttf": "font/ttf", ".json": "application/json", ".woff2": "font/woff2"}.get(ext, "application/octet-stream")
            self._send(200, data, ctype)
            return
        desktop = self.headers.get("x-starparty-desktop") == "1"
        html = index_html(desktop=desktop)
        # 8:30pm, and no saved choice, so a clock-based night mode would turn the page red.
        boot = (
            "<script>(function(){var R=Date;function F(){if(!(this instanceof F))return new R();"
            "if(arguments.length===0)return new R(2026,11,2,20,30,0);return new R(arguments[0]);}"
            "F.prototype=R.prototype;F.now=function(){return new R(2026,11,2,20,30,0).getTime();};"
            "F.parse=R.parse;F.UTC=R.UTC;window.Date=F;"
            "try{localStorage.removeItem('sp-night');localStorage.setItem('st_token','desktop-shot');}catch(e){}"
            "})();</script>"
        )
        html = html.replace("<head>", "<head>" + boot, 1)
        self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")

    def do_POST(self):  # noqa: N802
        self._send(200, b'{"ok":true}', "application/json")


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    server.serve_forever()
