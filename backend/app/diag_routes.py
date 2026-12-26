"""On-device telemetry from the phone app: what the ASIAIR copy, uploads and login actually did on a real phone.

POST /api/diag/events  batch of events. Auth optional (a valid token ties events to the user); always carries a
                       random per-install id. Rate-limited, size-capped. Stored as JSONL under the data volume.
GET  /api/diag/events  loopback only: refused for anything that came through Cloudflare (cf-* headers) or from a
                       non-loopback address, unless DIAG_ADMIN_KEY is set and sent as X-Diag-Key.
                       Private, RFC1918, and Docker-bridge addresses are not trusted.
Never stores token values: secret-looking keys are dropped and JWT/Bearer strings are redacted.
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import os
import re
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from .config import get_settings
from .db import session
from .security import resolve_user

router = APIRouter()

MAX_BODY = 256 * 1024
MAX_EVENTS = 100
MAX_FIELDS = 30
MAX_STR = 500
RATE_PER_MIN = 60  # batches per install id (and per client address) per minute
ROTATE_BYTES = 50 * 1024 * 1024
_SECRET_KEY = re.compile(r"token|authorization|password|secret|jwt|bearer|cookie", re.I)
_ALLOWED_SECRETISH = {"tokenSent", "token_sent"}
_JWT = re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
_BEARER = re.compile(r"(Bearer\s+|token=)[A-Za-z0-9._~+/=-]+", re.I)
_ID = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")

_lock = threading.Lock()
_hits: dict[str, deque] = defaultdict(deque)


def _path() -> Path:
    d = get_settings().data_dir / "diag"
    d.mkdir(parents=True, exist_ok=True)
    return d / "events.jsonl"


def _clean_str(v: str) -> str:
    return _BEARER.sub(r"\1[redacted]", _JWT.sub("[jwt]", v))[:MAX_STR]


def _clean_value(v):
    if isinstance(v, str):
        return _clean_str(v)
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return v if abs(v) < 1e15 else None
    if isinstance(v, (list, dict)):
        return _clean_str(json.dumps(v)[:MAX_STR])
    return _clean_str(str(v))


def clean_event(e: dict) -> dict | None:
    if not isinstance(e, dict) or not isinstance(e.get("stage"), str):
        return None
    out = {}
    for k, v in list(e.items())[:MAX_FIELDS]:
        if not isinstance(k, str) or len(k) > 40:
            continue
        if _SECRET_KEY.search(k) and k not in _ALLOWED_SECRETISH:
            continue
        out[k] = _clean_value(v)
    out["stage"] = out["stage"][:60]
    return out


def _rate_ok(key: str, now: float) -> bool:
    q = _hits[key]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= RATE_PER_MIN:
        return False
    q.append(now)
    return True


def _client(request: Request) -> str:
    return request.client.host if request.client else "?"


@router.post("/api/diag/events")
async def post_events(request: Request):
    # Count as the bytes arrive. A batch over MAX_BODY never sits whole in RAM.
    raw = bytearray()
    async for chunk in request.stream():
        room = MAX_BODY + 1 - len(raw)
        if room <= 0:
            raise HTTPException(413, "diag batch too large")
        raw.extend(chunk[:room])
        if len(raw) > MAX_BODY:
            raise HTTPException(413, "diag batch too large")
    declared = request.headers.get("content-length")
    if declared is not None and str(declared).strip():
        try:
            announced = int(str(declared).strip())
        except ValueError:
            raise HTTPException(400, "Content-Length is not a whole number of bytes.")
        if announced != len(raw):
            raise HTTPException(400, "Content-Length does not match the body.")
    try:
        body = json.loads(raw or b"{}")
    except ValueError:
        raise HTTPException(422, "diag batch must be JSON")
    if not isinstance(body, dict):
        raise HTTPException(422, "diag batch must be an object")
    install = str(body.get("install_id") or "")
    if not _ID.match(install):
        install = "unknown"
    events = body.get("events")
    if not isinstance(events, list):
        raise HTTPException(422, "events must be a list")
    now = time.time()
    ip = request.headers.get("cf-connecting-ip") or _client(request)
    with _lock:
        if not (_rate_ok(f"i:{install}", now) and _rate_ok(f"a:{ip}", now)):
            raise HTTPException(429, "slow down")
    user_id = None
    if request.headers.get("authorization"):
        db = session()
        try:
            user = resolve_user(db, request, required=False)
            user_id = user.id if user else None
        except Exception:
            user_id = None
        finally:
            db.close()
    received = datetime.now(timezone.utc).isoformat()
    lines = []
    for e in events[:MAX_EVENTS]:
        c = clean_event(e)
        if c is None:
            continue
        lines.append(json.dumps({"received_at": received, "install_id": install, "user_id": user_id, **c}, separators=(",", ":")))
    if lines:
        p = _path()
        with _lock:
            if p.exists() and p.stat().st_size > ROTATE_BYTES:
                p.replace(p.with_suffix(".jsonl.1"))
            with open(p, "a") as fh:
                fh.write("\n".join(lines) + "\n")
    return {"stored": len(lines), "dropped": max(0, len(events) - len(lines))}


def _box_only(request: Request) -> None:
    key = os.environ.get("DIAG_ADMIN_KEY")
    sent = request.headers.get("x-diag-key")
    if key and sent and hmac.compare_digest(key, sent):
        return
    if any(h in request.headers for h in ("cf-ray", "cf-connecting-ip", "cf-ipcountry", "cdn-loop", "x-forwarded-for")):
        raise HTTPException(403, "box only")
    try:
        addr = ipaddress.ip_address(_client(request))
    except ValueError:
        if _client(request) == "testclient":
            return
        raise HTTPException(403, "box only")
    mapped = addr.ipv4_mapped if getattr(addr, "ipv4_mapped", None) is not None else addr
    if not mapped.is_loopback:
        raise HTTPException(403, "box only")


@router.get("/api/diag/events")
def get_events(request: Request, since: str | None = None, install_id: str | None = None, user_id: int | None = None,
               stage: str | None = None, limit: int = 2000):
    _box_only(request)
    p = _path()
    out = []
    for fp in (p.with_suffix(".jsonl.1"), p):
        if not fp.exists():
            continue
        with open(fp) as fh:
            for line in fh:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if since and str(e.get("received_at", "")) < since and str(e.get("ts", "")) < since:
                    continue
                if install_id and e.get("install_id") != install_id:
                    continue
                if user_id is not None and e.get("user_id") != user_id:
                    continue
                if stage and e.get("stage") != stage:
                    continue
                out.append(e)
    return {"events": out[-max(1, min(limit, 20000)):], "count": len(out)}


@router.get("/api/diag/heavy")
def get_heavy(request: Request):
    """Box-local view of the heavy-job slot and memory deferrals (QA mem-fixes P3-4)."""
    _box_only(request)
    from .engine import heavy

    st = dict(heavy.stats)
    st["deferred_by_kind"] = dict(st.get("deferred_by_kind", {}))
    avail = heavy.available_mb()
    cg = heavy.cgroup_headroom_mb()
    return {
        "stats": st,
        "busy": heavy.busy(),
        "available_mb": None if avail == float("inf") else round(avail),
        "cgroup_headroom_mb": None if cg is None else round(cg),
        "min_avail_mb": heavy.MIN_AVAIL_MB,
        "defer_max_s": heavy.DEFER_MAX_S,
        "jobs_deferring": len(heavy._first_wait),
    }
