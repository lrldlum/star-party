"""Host HTTP API. Routes from DESIGN.md 3.6, backed by stubs until each area lands."""

from __future__ import annotations

import errno
import hashlib
import hmac
import ipaddress
import logging
import os
import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from host import __version__
from host.contracts import API_VERSION
from host.core.disk import DiskMonitor, install_monitor
from host.core.local_paths import local_path
from host.core.limits import GuestBuckets
from host.core.ports import resolve_metrics_port
from host.core.factories import load_asiair, load_network, load_uploader
from host.core.invites import GENERIC, InviteBook, InviteError
from host.core.stubs import NoPrivateAddress

TUNNEL_HEADERS = (
    "cf-connecting-ip",
    "cf-ray",
    "cf-visitor",
    "x-forwarded-for",
    "forwarded",
    "x-real-ip",
    "via",
    "true-client-ip",
)
_STATIC = Path(__file__).resolve().parent / "static"


class SessionBody(BaseModel):
    key: str = ""


class DesktopAuthBody(BaseModel):
    key: str = ""


class PartyBody(BaseModel):
    name: str = "Star Party"
    target: Optional[str] = None


class InviteBody(BaseModel):
    label: Optional[str] = None
    ttl_minutes: Optional[int] = None
    max_uses: Optional[int] = None


class PreviewPauseBody(BaseModel):
    paused: bool = True


class RedeemBody(BaseModel):
    token: str
    device_name: str = Field(default="Guest", max_length=80)
    client_id: Optional[str] = Field(default=None, max_length=64)


class LanBody(BaseModel):
    enabled: bool
    address: Optional[str] = None


class TunnelBody(BaseModel):
    enabled: bool


class AsiairBody(BaseModel):
    manual_host: Optional[str] = None


class EquipmentAddress(BaseModel):
    address: str = Field(default="", max_length=260)


class AsiairImportBody(BaseModel):
    drive: Optional[str] = None
    folder: Optional[str] = None


_DRIVE_IDS = {"onboard", "usb", "sd"}


@dataclass
class HostState:
    root: Path
    data_dir: Path
    config_path: Path
    config: dict
    config_mtime: float
    secrets: dict
    port: int
    started_at: float
    platform: object
    asiair: object
    network: object
    uploader: object
    invites: InviteBook
    party: Optional[dict] = None
    tunnel_origin_port: Optional[int] = None
    desktop_port: Optional[int] = None
    sessions: dict = field(default_factory=dict)
    guest_frames: int = 0
    version: str = __version__


_RFC1918 = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)
_ULA = ipaddress.ip_network("fc00::/7")


def _coarse_rate_key(key: str) -> str:
    """Key a failure.

    Public addresses share an IPv4 /24 or an IPv6 /64. Private addresses
    (RFC 1918 and IPv6 ULA), link-local, and loopback, including ::1, are
    counted exactly so one LAN or phone hotspot does not share a typo
    counter. An IPv4-mapped IPv6 address is unmapped before that choice.
    Other keys stay as written.
    """
    prefix = ""
    body = key
    if key.startswith("ip:"):
        prefix = "ip:"
        body = key[3:]
    try:
        parsed: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(body)
    except ValueError:
        return key
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        parsed = parsed.ipv4_mapped
    exact = parsed.is_loopback or parsed.is_link_local
    if isinstance(parsed, ipaddress.IPv4Address):
        exact = exact or any(parsed in network for network in _RFC1918)
    else:
        exact = exact or parsed in _ULA
    if exact:
        return prefix + str(parsed)
    if parsed.version == 4:
        network = ipaddress.ip_network(f"{parsed}/24", strict=False)
    else:
        network = ipaddress.ip_network(f"{parsed}/64", strict=False)
    return f"{prefix}{network.network_address}/{network.prefixlen}"


class _Pace:
    """A burst, then a few per minute. Used for new redeems, not a repeat from the same phone."""

    def __init__(self, burst: int = 32, per_minute: float = 4.0) -> None:
        self.burst = burst
        self.per_minute = per_minute
        self._have: dict[str, tuple[float, float]] = {}

    def allow(self, key: str) -> Optional[float]:
        now = time.monotonic()
        have, updated = self._have.get(key, (float(self.burst), now))
        have = min(float(self.burst), have + (now - updated) * (self.per_minute / 60.0))
        if have < 1.0:
            self._have[key] = (have, now)
            return max(1.0, (1.0 - have) / (self.per_minute / 60.0))
        self._have[key] = (have - 1.0, now)
        return None


class _Gate:
    """A small failure limiter.

    Recent misses stay in ``_hits`` (capped). A key that crosses the limit
    moves to ``_locked``, an insertion-ordered table. Expired locks leave
    from the front in O(1). A live lock is never evicted. When every slot
    is a live lock, further failures share one overflow lock (still a 429)
    instead of dropping a victim. Public IP keys share an IPv4 /24 or an
    IPv6 /64. Private, link-local, and loopback addresses stay exact.
    A hit never scans the lock table.
    """

    max_keys = 4096

    def __init__(self, limit: int, window_s: float = 60.0) -> None:
        self.limit = limit
        self.window_s = window_s
        self._hits: dict[str, list[float]] = {}
        self._locked: OrderedDict[str, float] = OrderedDict()
        self._overflow_expiry: Optional[float] = None

    def hit(self, key: str) -> Optional[float]:
        key = _coarse_rate_key(key)
        now = time.monotonic()
        self._expire_locks(now)
        if self._overflow_expiry is not None and self._overflow_expiry <= now:
            self._overflow_expiry = None
        expiry = self._locked.get(key)
        if expiry is not None:
            if expiry > now:
                return max(1.0, expiry - now)
            self._locked.pop(key, None)
        if len(self._locked) >= self.max_keys:
            self._overflow_expiry = now + self.window_s
            return max(1.0, self.window_s)
        hits = [stamp for stamp in self._hits.get(key, []) if now - stamp < self.window_s]
        if len(hits) >= self.limit:
            expiry = (hits[0] if hits else now) + self.window_s
            self._hits.pop(key, None)
            self._remember_lock(key, expiry)
            return max(1.0, expiry - now)
        hits.append(now)
        self._hits[key] = hits
        self._trim_hits(now, keep=key)
        return None

    def _remember_lock(self, key: str, expiry: float) -> None:
        if key in self._locked:
            self._locked.pop(key)
            self._locked[key] = expiry
            return
        if len(self._locked) >= self.max_keys:
            if self._overflow_expiry is None or expiry > self._overflow_expiry:
                self._overflow_expiry = expiry
            return
        self._locked[key] = expiry

    def _expire_locks(self, now: float) -> None:
        while self._locked:
            _name, expiry = next(iter(self._locked.items()))
            if expiry > now:
                return
            self._locked.popitem(last=False)

    def _trim_hits(self, now: float, keep: str) -> None:
        stale = [
            name
            for name, stamps in self._hits.items()
            if name != keep and (not stamps or now - stamps[-1] >= self.window_s)
        ]
        for name in stale:
            del self._hits[name]
        while len(self._hits) > self.max_keys:
            oldest = min(
                (name for name in self._hits if name != keep),
                key=lambda name: self._hits[name][-1] if self._hits[name] else 0,
                default=None,
            )
            if oldest is None:
                return
            del self._hits[oldest]


def build_state(
    *,
    root: Path,
    config: dict,
    secrets_data: dict,
    port: int,
    platform,
    stubs: bool,
    data_dir: Optional[Path] = None,
) -> HostState:
    root = Path(root)
    data = local_path(data_dir or config.get("data_dir") or (root / "data"))
    for sub in ("db", "objects", "stacks", "spool/asiair", "cache"):
        (data / sub).mkdir(parents=True, exist_ok=True)
    (root / "uploader").mkdir(parents=True, exist_ok=True)
    config_path = root / "config.json"
    try:
        mtime = config_path.stat().st_mtime
    except OSError:
        mtime = 0.0
    from host.core.invite_store import open_sqlite_invite_store
    store = open_sqlite_invite_store()
    invites = InviteBook(
        guest_session_days=int((config.get("limits") or {}).get("guest_session_days") or 7),
        store=store,
    )
    state = HostState(
        root=root,
        data_dir=data,
        config_path=config_path,
        config=config,
        config_mtime=mtime,
        secrets=secrets_data,
        port=int(port),
        started_at=time.time(),
        platform=platform,
        asiair=load_asiair(config, platform, data, root, stubs=stubs),
        network=load_network(config, platform, int(port), stubs=stubs),
        uploader=load_uploader(root / "uploader", platform, config, stubs=stubs),
        invites=invites,
    )
    origin = getattr(state.network, "origin_port", None)
    if not isinstance(origin, int) or isinstance(origin, bool):
        origin = (config.get("tunnel") or {}).get("origin_port")
    if isinstance(origin, int) and not isinstance(origin, bool):
        state.tunnel_origin_port = origin
    if store is not None:
        from host.core.invite_store import KEEP
        resolved = store.resolve_feed(None)
        state.party = None if resolved is KEEP else resolved
        party = state.party if isinstance(state.party, dict) else None
        if party and not party.get("stack_id") and party.get("status") != "closed":
            from host.core.ingest import _ensure_party_stack

            stack_id = _ensure_party_stack(party)
            if stack_id:
                party["stack_id"] = stack_id
    _hydrate_import(state)
    monitor = DiskMonitor(data, lambda: state.config, platform.free_disk_bytes, state.asiair)
    monitor.before_recheck = lambda: _reload(state)
    install_monitor(monitor)
    state.disk = monitor  # type: ignore[attr-defined]
    from host.core.ingest import HostIngest
    state.frame_sink = HostIngest(state)  # type: ignore[attr-defined]
    state.frame_sink.start()
    return state


def _desktop_user_token() -> str:
    """A user session for the person at this computer. The host key never leaves the machine."""
    from sqlalchemy import select

    from app.db import session
    from app.models import User
    from app.security import user_token

    db = session()
    try:
        host = db.scalar(select(User).where(User.email == "host@localhost"))
        if host is None:
            host = User(
                email="host@localhost",
                password_hash="!",
                display_name="Host",
                share_consent=True,
            )
            db.add(host)
            db.commit()
            db.refresh(host)
        return user_token(host.id)
    finally:
        db.close()


def _same(left: str, right: str) -> bool:
    if len(left) != len(right):
        return False
    return hmac.compare_digest(left, right)


def _client_ip(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "local"


def _on_tunnel_origin(state: HostState, request: Request) -> bool:
    """Cf-Connecting-IP is trusted only on cloudflared's own loopback port."""
    server = request.scope.get("server") or (None, None)
    try:
        port = int(server[1])
    except (TypeError, ValueError):
        return False
    origin = state.tunnel_origin_port
    return origin is not None and port == int(origin)


def _global_unicast(text: str) -> str | None:
    """A Cf-Connecting-IP we will trust: global unicast, after IPv4-mapped unmap."""
    try:
        parsed: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(text.strip())
    except ValueError:
        return None
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        parsed = parsed.ipv4_mapped
    if not parsed.is_global or parsed.is_multicast or parsed.is_unspecified:
        return None
    return str(parsed)


def _ip_rate_key(state: HostState, request: Request) -> str:
    if _on_tunnel_origin(state, request):
        connecting = (request.headers.get("cf-connecting-ip") or "").split(",")[0].strip()
        trusted = _global_unicast(connecting) if connecting else None
        if trusted:
            return "ip:" + trusted
    return "ip:" + _client_ip(request)


def _known_invite(state: HostState, token: str) -> bool:
    return bool(token) and state.invites._row_for(token) is not None


def _known_device(state: HostState, token: str) -> bool:
    if not token:
        return False
    if _same(token, state.secrets.get("host_key") or ""):
        return True
    return state.invites.token_usable(token)


def _public_rate_key(state: HostState, request: Request, invite_token: str | None = None) -> str:
    """A per-token bucket only when the token is one this host issued.

    Anything else, including a random bearer, shares the client IP bucket.
    Cf-Connecting-IP is used only on the tunnel origin, and only when it is a
    global unicast address. Anything else shares the no-header origin counter.
    """
    if invite_token and _known_invite(state, invite_token):
        return "invite:" + invite_token
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
        if _known_device(state, token):
            return "device:" + token
    cookie = request.cookies.get("st_session") or ""
    if _known_device(state, cookie):
        return "device:" + cookie
    query = request.query_params.get("invite") or ""
    if _known_invite(state, query):
        return "invite:" + query
    return _ip_rate_key(state, request)


_REVOKE_HOOK = """
<script>
window.starpartyHost = window.starpartyHost || {
  revokeInvite: function (id) {
    return fetch("/host/api/invites/" + encodeURIComponent(id), {
      method: "DELETE",
      credentials: "same-origin"
    });
  }
};
</script>
"""


def _with_port(html: str, port: int) -> str:
    page = html.replace("__STARPARTY_PORT__", str(port))
    if "revokeInvite" not in page:
        if "</body>" in page:
            page = page.replace("</body>", _REVOKE_HOOK + "</body>", 1)
        else:
            page += _REVOKE_HOOK
    return page


def _static_index() -> str:
    web = Path("host/web/static/index.html")
    repo_web = Path(__file__).resolve().parents[2] / "host" / "web" / "static" / "index.html"
    for candidate in (repo_web, web):
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8")
    return (_STATIC / "index.html").read_text(encoding="utf-8")


def _party_view(state: HostState) -> Optional[dict]:
    party = state.party
    if not party:
        return None
    return {
        "id": party["id"],
        "name": party["name"],
        "stack_id": party["stack_id"],
        "target": party.get("target"),
        "status": party["status"],
        "members": party["members"],
        "created_at": party.get("created_at"),
        "asiair_drive": party.get("asiair_drive"),
        "asiair_folder": party.get("asiair_folder"),
    }


def _stacking_readiness(active: str, gpu_name: object, reason: str | None, disk: dict) -> dict:
    """GPU / CPU / incapable warning used when hosting or creating a Star Party."""
    try:
        from app.stacking_readiness import classify_stacking_readiness, probe_stacking_readiness

        disk_full = bool(disk.get("full"))
        disk_reason = disk.get("full_reason")
        probed = probe_stacking_readiness(disk_full=disk_full, disk_reason=disk_reason)
        # Prefer the live status backend so the host page and the create screen agree.
        return classify_stacking_readiness(
            capable=probed.get("capable", True) and not disk_full,
            backend=active,
            gpu_name=str(gpu_name) if gpu_name else probed.get("gpu_name"),
            reason=reason or probed.get("reason"),
            disk_full=disk_full,
            disk_reason=disk_reason,
        )
    except Exception:
        from app.stacking_readiness import classify_stacking_readiness

        return classify_stacking_readiness(
            capable=False,
            backend=active or "cpu",
            gpu_name=str(gpu_name) if gpu_name else None,
            reason=reason,
            disk_full=bool(disk.get("full")),
            disk_reason=disk.get("full_reason"),
        )


def _active_backend() -> tuple[str, object]:
    """The stacker that is actually running. Status used to report cpu even when CUDA was in use."""
    try:
        from app.engine import gpu as gpu_mod

        active = gpu_mod.backend_name()
        if active == "cuda":
            mods = gpu_mod.get_cupy()
            if mods:
                return "cuda", gpu_mod.device_name(mods[0])
        if active == "mps":
            mods = gpu_mod.get_mps()
            if mods:
                from app.engine.gpu_mps import device_name as mps_name
                return "mps", mps_name(mods[0])
        if active == "metal":
            mods = gpu_mod.get_metal()
            if mods:
                from app.engine.gpu_metal import device_name as metal_name
                return "metal", metal_name(mods[0])
        return active if active in {"cpu", "cuda", "mps", "metal"} else "cpu", None
    except Exception:
        return "cpu", None


def _preview_stamp(stack_id: str) -> tuple[object, int]:
    """When the live picture last changed, and the version clients put in the preview URL.

    Guest frames count; an ASIAIR pull time does not. The version is what Live View uses to refetch.
    """
    try:
        from app.engine.session import StackSession
        from app.engine_routes import stacks_root

        root = stacks_root() / stack_id
        if not (root / "manifest.json").is_file():
            return None, 0
        manifest = StackSession(root).m
        live = manifest.get("live_preview") or {}
        last = manifest.get("last_render") or {}
        version = int(last.get("version") or live.get("version") or 0)
        return live.get("at") or last.get("at"), version
    except Exception:
        return None, 0


def _ingest_status(asiair: dict, sink, sink_obj) -> dict:
    """Pulled is this session. Recovered lights keep their own count and the last-frame time."""
    from host.core.ingest import guest_frame_count

    recovered = int(getattr(sink_obj, "recovered", 0) or 0)
    recovered_at = getattr(sink_obj, "recovered_at", None)
    last = asiair.get("last_frame_at")
    if last is None and recovered_at:
        last = recovered_at
    paused = asiair.get("paused_reason") or sink.paused_reason
    return {
        "frames_pulled": asiair.get("frames_pulled", 0),
        "frames_recovered": recovered,
        "frames_uploaded": sink.uploaded,
        "frames_received_from_guests": guest_frame_count(),
        "last_frame_at": last,
        "queue": sink.queued,
        "paused_reason": paused,
        "last_error": asiair.get("last_error") or sink.last_error,
        "preupload": getattr(sink_obj, "preupload").status() if getattr(sink_obj, "preupload", None) is not None else None,
        "preupload_skipped": len(getattr(sink_obj, "_skipped", {}) or {}),
    }


def _readiness_payload(state: HostState) -> dict:
    try:
        from app.host_hardware import host_readiness

        payload = host_readiness(disk_path=str(state.data_dir) if getattr(state, "data_dir", None) else None)
    except Exception:
        payload = {
            "tier": "small",
            "max_party_size": 4,
            "gpu_fallback": {"show": False},
            "hardware": {},
            "requirements": {},
        }
    requested = state.config.get("stack_backend") or "auto"
    active, _gpu_name = _active_backend()
    fallback = payload.get("gpu_fallback") or {}
    if (
        not os.environ.get("STARPARTY_HARDWARE_JSON")
        and requested in {"auto", "cuda", "metal"}
        and active == "cpu"
    ):
        fallback = {
            **fallback,
            "show": True,
            "requested": requested,
            "active": active,
            "title": fallback.get("title") or "GPU stacking is not active",
            "body": fallback.get("body")
            or "STACK_BACKEND=auto fell back to the CPU. This host is not using the GPU, so live stacking will be slower than a CUDA or Metal machine.",
        }
        payload["gpu_fallback"] = fallback
    return payload
def _ecosystem_status(state: HostState) -> dict:
    from host.ingest.select import current_ecosystem_id, ecosystem_status

    return ecosystem_status(current_ecosystem_id(state))


def _status(state: HostState) -> dict:
    _reload(state)
    party = _party_view(state)
    disk = state.disk.snapshot()  # type: ignore[attr-defined]
    requested = state.config.get("stack_backend") or "auto"
    active, gpu_name = _active_backend()
    if active == "cpu" and requested != "cpu":
        reason = "No GPU is available on this computer, so stacking uses the CPU."
    else:
        reason = None
    slots = state.config.get("max_concurrent_stacks")
    if slots is None:
        slots = state.platform.default_max_concurrent_stacks()
    asiair = _asiair_body(state)
    asiair["pulling_enabled"] = (state.config.get("asiair") or {}).get("enabled") is not False
    sink_obj = getattr(state, "frame_sink", None) or state.uploader
    sink = sink_obj.status()
    lan = asdict(state.network.lan_info())
    tunnel = asdict(state.network.tunnel_info())
    tunnel["metrics_port"] = resolve_metrics_port(state.config)
    tunnel["origin_port"] = getattr(state.network, "origin_port", None)
    from host.core.ingest import stack_accepted
    stacks = []
    if party and party.get("stack_id"):
        from app.engine_routes import live_preview_token
        stack_id = str(party["stack_id"])
        accepted = stack_accepted(stack_id)
        if isinstance(state.party, dict):
            state.party["subs"] = accepted
        updated_at, version = _preview_stamp(stack_id)
        stacks.append({
            "stack_id": stack_id,
            "party_id": party["id"],
            "subs": accepted,
            "preview_url": (
                f"/api/stacks/{stack_id}/live/preview.jpg?v={version}&t={live_preview_token(stack_id)}"
            ),
            "preview_updated_at": updated_at,
        })
    return {
        "version": state.version,
        "api_version": API_VERSION,
        "uptime_s": int(time.time() - state.started_at),
        "mode": "host",
        "party": party,
        "backend": {
            "requested": requested,
            "active": active,
            "gpu_name": gpu_name,
            "reason": reason,
            "max_concurrent_stacks": int(slots),
        },
        # #104 stacking warning (kind/show_warning/title/body) and #120 hardware tier
        # probe share the "readiness" object; their keys do not overlap.
        "readiness": {**_readiness_payload(state), **_stacking_readiness(active, gpu_name, reason, disk)},
        "storage": disk,
        "network": {
            "port": state.port,
            "lan": lan,
            "tunnel": tunnel,
            "hints": {
                "firewall": state.platform.firewall_hint(state.port),
                "local_network": state.platform.local_network_hint(),
            },
        },
        "asiair": asiair,
        "ecosystem": _ecosystem_status(state),
        "ingest": _ingest_status(asiair, sink, sink_obj),
        "stacks": stacks,
    }


def _reload(state: HostState) -> None:
    try:
        mtime = state.config_path.stat().st_mtime
    except OSError:
        return
    if mtime != state.config_mtime:
        from host.core.config import load_config
        state.config = load_config(state.config_path)
        state.config_mtime = mtime


def _host_names(state: HostState) -> set[str]:
    allowed = {f"127.0.0.1:{state.port}", f"localhost:{state.port}"}
    lan = state.network.lan_info()
    if lan.enabled and lan.chosen:
        allowed.add(f"{lan.chosen.lower()}:{state.port}")
    if state.tunnel_origin_port:
        allowed.add(f"127.0.0.1:{state.tunnel_origin_port}")
        allowed.add(f"localhost:{state.tunnel_origin_port}")
    desktop = getattr(state, "desktop_port", None)
    if isinstance(desktop, int) and desktop > 0:
        allowed.add(f"127.0.0.1:{desktop}")
        allowed.add(f"localhost:{desktop}")
    return allowed


def _browser_is_on_this_computer(state: HostState, request: Request) -> bool:
    """Loopback, and not a tunnel hop. cloudflared connects from 127.0.0.1."""
    if _on_tunnel_origin(state, request):
        return False
    for name in TUNNEL_HEADERS:
        if request.headers.get(name):
            return False
    host = request.client.host if request.client else ""
    return host in {"127.0.0.1", "::1", "localhost", "testclient"}


def _canonical_ip(text: str) -> str:
    """Unwrap IPv4-mapped IPv6 so ::ffff:192.168.1.50 is the same address as 192.168.1.50."""
    raw = (text or "").strip().lower()
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    try:
        parsed = ipaddress.ip_address(raw)
    except ValueError:
        return raw
    mapped = getattr(parsed, "ipv4_mapped", None)
    if mapped is not None:
        return str(mapped)
    return str(parsed)


def _interface_addresses(state: HostState) -> set[str]:
    """This machine's own interface addresses. A LAN guest's address is not in this set."""
    found: set[str] = set()
    try:
        rows = state.platform.lan_addresses() or []
    except Exception:
        rows = []
    for row in rows:
        ip = getattr(row, "ip", None)
        if ip is None and isinstance(row, dict):
            ip = row.get("ip")
        if ip:
            found.add(_canonical_ip(str(ip)))
    return found


def _on_host_machine(state: HostState, request: Request) -> bool:
    """The browser is on this computer when its TCP address is loopback or one of our interfaces.

    The Host header and X-Forwarded-* / CF headers are ignored. uvicorn does not trust proxy headers,
    so request.client.host is the address that connected. A phone on the LAN uses our LAN address as
    Host and must not see the host page link. cloudflared's own loopback hop is not this computer.
    The upload guard uses this same rule for /host/api/*.
    """
    from host.core.upload_guard import client_is_this_computer
    client = request.client.host if request.client else ""
    return client_is_this_computer(
        client,
        on_tunnel=_on_tunnel_origin(state, request),
        interfaces=_interface_addresses(state),
    )


def _request_is_https(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    forwarded = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if forwarded == "https":
        return True
    visitor = (request.headers.get("cf-visitor") or "").lower()
    return "https" in visitor


def _refuse_off_machine(state: HostState, request: Request) -> None:
    """Tunnel headers and a foreign Host never reach the host page or its login."""
    for name in TUNNEL_HEADERS:
        if request.headers.get(name):
            raise HTTPException(status_code=403, detail="The host page is only available on this computer.")
    host = (request.headers.get("host") or "").split(",")[0].strip().lower()
    if host not in _host_names(state):
        raise HTTPException(status_code=403, detail="The host page is only available on this computer.")


def _require_same_origin_json(state: HostState, request: Request) -> None:
    """A form on another local port must not change host state."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    if request.method in {"POST", "PUT", "PATCH"}:
        ctype = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            raise HTTPException(status_code=415, detail="Send application/json.")
    origin = (request.headers.get("origin") or "").rstrip("/")
    if origin:
        allowed = {f"http://{name}" for name in _host_names(state)}
        if origin not in allowed:
            raise HTTPException(status_code=403, detail="That page cannot change the host.")
    site = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if site and site != "same-origin":
        raise HTTPException(status_code=403, detail="That page cannot change the host.")


def _arrived_port(request: Request) -> int | None:
    server = request.scope.get("server") or (None, None)
    try:
        return int(server[1])
    except (TypeError, ValueError):
        return None


def _on_desktop_listener(state: HostState, request: Request) -> bool:
    """True only when the TCP accept was the desktop socket, not the main or tunnel port.

    cloudflared connects to 127.0.0.1 on the main port or its own origin. The Host
    header is not the boundary: a proxy can send Host: 127.0.0.1:<desktop port>
    while the accept was somewhere else. Proxy headers are a backstop.
    """
    expected = getattr(state, "desktop_port", None)
    if not isinstance(expected, int) or expected <= 0:
        return False
    if _arrived_port(request) != expected:
        return False
    if _on_tunnel_origin(state, request):
        return False
    for name in TUNNEL_HEADERS:
        if request.headers.get(name):
            return False
    peer = request.client.host if request.client else ""
    return peer in {"127.0.0.1", "::1", "localhost", "testclient"}


def _loopback_install_secret(state: HostState, request: Request) -> bool:
    """Per-install desktop secret. The child receives it in the environment.

    It is accepted only on the desktop listener. The main port and the tunnel
    origin ignore it and keep the host-key check. An empty secret matches nothing.
    """
    if not _on_desktop_listener(state, request):
        return False
    expected = os.environ.get("STARPARTY_DESKTOP_SECRET") or ""
    supplied = request.headers.get("x-starparty-desktop-secret") or ""
    if not expected or not supplied:
        return False
    return _same(supplied, expected)


def _party_stack_root(state: HostState) -> Path:
    party = state.party if isinstance(state.party, dict) else None
    if not party or not party.get("stack_id"):
        raise HTTPException(status_code=409, detail="Open a party first.")
    from app.engine_routes import stacks_root
    return Path(stacks_root()) / str(party["stack_id"])


def _require_dashboard_operator(state: HostState, request: Request) -> None:
    """Host key, host cookie, or the install secret.

    ``X-StarParty-Desktop: 1`` is not a credential. The main port must not treat
    that header as a session, including when a proxy adds Forwarded or X-Real-IP.
    A later private listener may accept the desktop secret; this route does not
    invent that path.
    """
    _refuse_off_machine(state, request)
    _require_same_origin_json(state, request)
    if request.headers.get("forwarded") or request.headers.get("x-real-ip"):
        if request.headers.get("x-starparty-desktop") == "1" and not _host_session(state, request):
            raise HTTPException(status_code=401, detail="Sign in with the host key.")
    if _loopback_install_secret(state, request):
        return
    if _host_session(state, request):
        return
    raise HTTPException(status_code=401, detail="Sign in with the host key.")


def _host_session(state: HostState, request: Request) -> bool:
    header = request.headers.get("authorization") or ""
    bearer = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if bearer and _same(bearer, state.secrets["host_key"]):
        return True
    cookie = request.cookies.get("sp_host") or ""
    expiry = state.sessions.get(cookie)
    return bool(cookie and expiry and expiry > time.time())


def _require_admin(state: HostState, request: Request) -> None:
    _refuse_off_machine(state, request)
    _require_same_origin_json(state, request)
    if _loopback_install_secret(state, request):
        return
    header = request.headers.get("authorization") or ""
    bearer = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if bearer and _same(bearer, state.secrets["host_key"]):
        return
    cookie = request.cookies.get("sp_host") or ""
    expiry = state.sessions.get(cookie)
    if cookie and expiry and expiry > time.time():
        return
    raise HTTPException(status_code=401, detail="Sign in with the host key.")


def _too_many(retry: float) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail="Too many requests. Wait and try again.",
        headers={"Retry-After": str(max(1, int(retry)))},
    )


def _fresh_backend_app() -> FastAPI:
    """Backend routes on a new FastAPI. Never mutates the process-wide app.main.app.

    A second create_app (the uploader stream test, after another test has already
    started the singleton) cannot add middleware to an app that has started.
    """
    import app.main as backend

    if not hasattr(backend, "_pristine_routes"):
        backend._pristine_routes = tuple(backend.app.router.routes)
        backend._pristine_middleware = tuple(backend.app.user_middleware)
        backend._pristine_handlers = dict(backend.app.exception_handlers)
    fresh = FastAPI(title="StackTogether", docs_url=None, redoc_url=None, openapi_url=None)
    fresh.router.routes.extend(backend._pristine_routes)
    fresh.user_middleware = list(backend._pristine_middleware)
    fresh.exception_handlers.update(backend._pristine_handlers)
    return fresh


def _bind_party_hooks(state: HostState) -> None:
    """A close updates the in-memory feed now. Held frames get a one-line notice."""
    from app.party_logic import set_frames_held_reader, set_party_closed_hook, set_party_live_hook
    from host.core.ingest import FEED_HOLD_NOTICE

    def closed(_party_id: int) -> None:
        sink = getattr(state, "frame_sink", None)
        refresh = getattr(sink, "refresh_feed", None)
        if callable(refresh):
            refresh()

    def live(_party_id: int) -> None:
        _reload_party(state)
        _stamp_party_start(state)
        _push_import(state)
        sink = getattr(state, "frame_sink", None)
        drain = getattr(sink, "_drain", None)
        if callable(drain):
            drain()

    def held() -> str | None:
        sink = getattr(state, "frame_sink", None)
        waiting = getattr(sink, "_waiting", None) if sink is not None else None
        if not waiting:
            return None
        party = state.party if isinstance(getattr(state, "party", None), dict) else None
        if party and party.get("status") not in (None, "closed") and party.get("stack_id"):
            return None
        return FEED_HOLD_NOTICE

    set_party_closed_hook(closed)
    set_party_live_hook(live)
    set_frames_held_reader(held)


def create_app(state: HostState, *, mount_backend: bool = False) -> FastAPI:
    _bind_party_hooks(state)
    if mount_backend:
        from app.config import get_settings
        get_settings.cache_clear()
        app = _fresh_backend_app()
        try:
            from app.party_logic import start_idle_sweep
            start_idle_sweep()
        except Exception:
            pass
    else:
        app = FastAPI(title="Star Party Host", docs_url=None, redoc_url=None, openapi_url=None)

        @app.get("/api/health")
        def api_health():
            return {"ok": True, "service": "stacktogether"}

    public = GuestBuckets(
        int(os.environ.get("STARPARTY_PUBLIC_PER_TOKEN", "30")),
        int(os.environ.get("STARPARTY_PUBLIC_GLOBAL", "300")),
    )
    failures = _Gate(3)
    redeem_gate = GuestBuckets(
        int(os.environ.get("STARPARTY_REDEEM_PER_TOKEN", "10")),
        int(os.environ.get("STARPARTY_REDEEM_GLOBAL", "100")),
    )

    @app.get("/health")
    @app.get("/host/api/health")
    def host_health(request: Request):
        retry = public.hit(_public_rate_key(state, request))
        if retry is not None:
            raise _too_many(retry)
        body = {
            "ok": True,
            "app": "starparty-host",
            "version": state.version,
            "api_version": API_VERSION,
            "mode": "host",
            "network": {"port": state.port},
        }
        nonce = getattr(state, "desktop_nonce", None)
        desk_secret = os.environ.get("STARPARTY_DESKTOP_SECRET") or ""
        challenge = (request.query_params.get("challenge") or "").strip()
        if _on_desktop_listener(state, request) and challenge and nonce and desk_secret:
            listener = int(getattr(state, "desktop_port", 0) or 0)
            body["desktop_nonce"] = nonce
            body["desktop_port"] = listener
            material = challenge + str(nonce) + str(listener)
            body["desktop_mac"] = hmac.new(desk_secret.encode(), material.encode(), hashlib.sha256).hexdigest()
        return body

    @app.post("/api/auth/desktop")
    def desktop_session(body: DesktopAuthBody, request: Request, response: Response):
        """Loopback only. The desktop shell reads secrets.json and posts the key once.

        Tunnel headers are refused, same as the host page. The key is not written
        into a URL or into the HTML. The returned token is the host user's session.

        The host key on the tunnel origin (cloudflared's own loopback port) is
        403. That hop is not this computer, so the key does not open a session there.
        """
        if request.headers.get("x-starparty-desktop") != "1":
            raise HTTPException(status_code=404, detail="Not found")
        _refuse_off_machine(state, request)
        if not _browser_is_on_this_computer(state, request):
            raise HTTPException(status_code=403, detail="The host page is only available on this computer.")
        ip = _client_ip(request)
        install = _loopback_install_secret(state, request)
        # A wrong install secret must not spend the host-key lockout. Three bad
        # guesses from 127.0.0.1 would otherwise lock the person at this computer.
        if _on_desktop_listener(state, request) and request.headers.get("x-starparty-desktop-secret"):
            if not install:
                raise HTTPException(status_code=401, detail="That install secret does not match.")
        elif not install and (not body.key or not _same(body.key, state.secrets["host_key"])):
            retry = failures.hit(ip)
            if retry is not None:
                raise _too_many(retry)
            raise HTTPException(status_code=401, detail="That host key does not match.")
        token = _desktop_user_token()
        response.set_cookie(
            "st_session",
            token,
            httponly=True,
            samesite="lax",
            path="/",
            max_age=30 * 86400,
        )
        return {"ok": True, "token": token}

    @app.post("/host/api/session")
    def session(body: SessionBody, request: Request, response: Response):
        _refuse_off_machine(state, request)
        ip = _client_ip(request)
        if not _same(body.key, state.secrets["host_key"]):
            retry = failures.hit(ip)
            if retry is not None:
                raise _too_many(retry)
            raise HTTPException(status_code=401, detail="That host key does not match.")
        token = secrets.token_urlsafe(32)
        state.sessions[token] = time.time() + 12 * 3600
        response.set_cookie(
            "sp_host",
            token,
            httponly=True,
            samesite="strict",
            path="/host",
            max_age=12 * 3600,
        )
        response.set_cookie(
            "sp_host",
            token,
            httponly=True,
            samesite="strict",
            path="/dashboard",
            max_age=12 * 3600,
        )
        return {"ok": True}

    @app.post("/host/api/logout")
    def logout(request: Request, response: Response):
        _require_admin(state, request)
        cookie = request.cookies.get("sp_host")
        if cookie:
            state.sessions.pop(cookie, None)
        response.delete_cookie("sp_host", path="/host")
        response.delete_cookie("sp_host", path="/dashboard")
        return {"ok": True}

    @app.get("/host/api/status")
    def status(request: Request):
        _require_admin(state, request)
        return _status(state)

    @app.get("/host/api/readiness")
    def readiness(request: Request):
        _require_admin(state, request)
        return _readiness_payload(state)

    @app.get("/host/api/party")
    def get_party(request: Request):
        _require_admin(state, request)
        return {"party": _party_view(state)}

    @app.get("/host/api/party/telemetry")
    def party_telemetry(request: Request):
        """Live array, per-member hours, and party totals for the host dashboard."""
        _require_admin(state, request)
        from host.core.telemetry import host_payload
        return host_payload(state)

    @app.post("/host/api/party/preview")
    def pause_preview(body: PreviewPauseBody, request: Request):
        """Pause or resume the live preview. The last good image stays on screen."""
        _require_dashboard_operator(state, request)
        from app.preview_control import set_paused
        root = _party_stack_root(state)
        saved = set_paused(root, body.paused)
        return {"paused": saved["paused"], "at": saved["at"]}

    @app.post("/host/api/party/invite", status_code=201)
    def party_invite(body: InviteBody, request: Request):
        """Invite button on the live dashboard. Same token as POST /host/api/invites."""
        _require_dashboard_operator(state, request)
        if not state.party or state.party.get("status") != "open":
            raise HTTPException(status_code=409, detail="Open a party before creating an invite.")
        try:
            created = state.invites.create(
                party_id=state.party["id"],
                label=body.label,
                ttl_minutes=body.ttl_minutes,
                max_uses=body.max_uses,
            )
        except InviteError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
        created["links"] = state.network.invite_links(created["token"])
        return created

    @app.get("/host/dashboard")
    def dashboard_page(request: Request):
        """Windows host dashboard, or the phone layout with ?layout=phone.

        The desktop window sends X-StarParty-Desktop. A bare browser on this
        computer still needs the host session, same as the other host routes.
        """
        _require_dashboard_operator(state, request)
        from app.dashboard_page import render_dashboard
        from app.party_telemetry import joiner_storage
        from host.core.telemetry import host_payload
        payload = host_payload(state)
        kind = "phone" if request.query_params.get("layout") == "phone" else "windows"
        if kind == "phone":
            payload = {**payload, "storage": joiner_storage(payload.get("storage"))}
        red = request.query_params.get("night") == "1"
        page = render_dashboard(payload, kind=kind, red=red, asset_prefix="/dashboard-assets")
        return HTMLResponse(page)

    def _phase2(request: Request, screen: str):
        _require_dashboard_operator(state, request)
        from app.phase2_pages import render_sample

        kind = "phone" if request.query_params.get("layout") == "phone" else "windows"
        return HTMLResponse(render_sample(screen, kind))

    @app.get("/host/vote")
    def host_vote(request: Request):
        return _phase2(request, "vote")

    @app.get("/host/party-settings")
    def host_party_settings(request: Request):
        return _phase2(request, "settings")

    @app.get("/host/tonight")
    def host_tonight(request: Request):
        """Framing lock lives on Tonight. Suggested settings, never a mount command."""
        return _phase2(request, "framing")

    if not mount_backend:
        app.add_api_route("/dashboard", dashboard_page, methods=["GET"])

    @app.put("/host/api/party")
    def put_party(body: PartyBody, request: Request):
        _require_admin(state, request)
        if state.party is None or state.party.get("status") == "closed":
            if state.invites.store is not None:
                state.party = state.invites.store.ensure_party(body.name, body.target)
            else:
                state.party = {
                    "id": 1 if state.party is None else state.party["id"] + 1,
                    "name": body.name,
                    "target": body.target,
                    "stack_id": secrets.token_hex(6),
                    "status": "open",
                    "members": 1,
                    "subs": 0,
                }
            state.invites.open_party()
        else:
            state.party["name"] = body.name
            state.party["target"] = body.target
            if state.party.get("created_at") is None:
                state.party["created_at"] = time.time()
        _stamp_party_start(state)
        _save_party_config(state, body.name, body.target)
        _push_import(state)
        sink = getattr(state, "frame_sink", None)
        drain = getattr(sink, "_drain", None)
        if callable(drain):
            drain()
        return {"party": _party_view(state)}

    @app.post("/host/api/party/end")
    def end_party(request: Request):
        _require_admin(state, request)
        if state.party:
            state.party["status"] = "closed"
        state.invites.end_party()
        return {"ok": True}

    @app.post("/host/api/asiair/connect")
    def asiair_connect(request: Request, body: AsiairBody | None = None):
        _require_admin(state, request)
        if (state.config.get("asiair") or {}).get("enabled") is False:
            raise HTTPException(
                status_code=409,
                detail="ASIAIR pulling is turned off in config.json (asiair.enabled).",
            )
        manual = body.manual_host if body else None
        from host.core.ingest import HostIngest
        if not isinstance(getattr(state, "frame_sink", None), HostIngest):
            state.frame_sink = HostIngest(state)  # type: ignore[attr-defined]
        state.frame_sink.start()
        from host.core.factories import ensure_ingest_source

        ensure_ingest_source(state)
        state.asiair.start(state.frame_sink, manual_host=manual)
        _push_import(state)
        return JSONResponse(_asiair_body(state), status_code=202)

    @app.post("/host/api/asiair/disconnect")
    def asiair_disconnect(request: Request):
        _require_admin(state, request)
        state.asiair.stop()
        return _asiair_body(state)

    from host.core.smb_bridge import desktop_host_ok, register as _register_smb_bridge

    def smb_bridge_gate(ws) -> bool:
        # Only the installed Windows window: desktop listener, its own Host, the per-install secret,
        # and no proxy headers (Caddy and cloudflared also arrive from loopback). Off with asiair.smb_bridge=false.
        if (state.config.get("asiair") or {}).get("smb_bridge") is False:
            return False
        if not desktop_host_ok(ws.headers.get("host"), getattr(state, "desktop_port", None)):
            return False
        # Host header is not the boundary: require the TCP accept to be the desktop listener.
        if not _on_desktop_listener(state, ws):
            return False
        return _loopback_install_secret(state, ws)

    _register_smb_bridge(app, smb_bridge_gate)

    @app.get("/host/api/asiair")
    def asiair_status(request: Request):
        _require_admin(state, request)
        return _asiair_body(state)

    # The desktop window uses these routes on Windows and on macOS. Other
    # platforms still 404 so a browser or the tunnel cannot probe the LAN.
    def require_windows_equipment(request: Request) -> None:
        if (state.platform.name not in {"windows", "macos"} or not _loopback_install_secret(state, request)
                or request.headers.get("sec-fetch-site") not in {None, "same-origin"}):
            raise HTTPException(status_code=404, detail="Not found")
        _require_same_origin_json(state, request)

    def equipment_probe(action: str, address: str | None = None, saved=None):
        if state.platform.name == "macos":
            from host.asiair.macos_equipment import request as mac_probe

            return mac_probe(action, address, saved=saved)
        from host.asiair.windows_equipment import request as probe

        if action == "discover":
            return probe("discover", saved=saved)
        return probe(action, address)

    @app.get("/host/api/windows-equipment")
    def windows_equipment_preferences(request: Request):
        require_windows_equipment(request)
        from host.asiair.windows_equipment import last_device

        return {"device": last_device(state.root)}

    @app.post("/host/api/windows-equipment/discover")
    def windows_equipment_discover(request: Request):
        require_windows_equipment(request)
        from host.asiair.windows_equipment import last_device

        return equipment_probe("discover", saved=last_device(state.root))

    @app.post("/host/api/windows-equipment/connect")
    def windows_equipment_connect(body: EquipmentAddress, request: Request):
        require_windows_equipment(request)
        from host.asiair.windows_equipment import remember_device

        result = equipment_probe("connect", body.address)
        if "host" in result:
            remember_device(state.root, result)
            from host.core.factories import point_puller_at

            try:
                result = {**result, "puller": point_puller_at(state, result["host"])}
            except Exception:
                state.log.exception("could not point the ASIAIR puller at the verified device")
        return result

    @app.get("/host/api/windows-equipment/status")
    def windows_equipment_status(request: Request):
        require_windows_equipment(request)
        from host.asiair.windows_equipment import ProbeGate, last_device, status_report

        device = last_device(state.root)
        puller = state.asiair.status()
        gate = getattr(state, "equipment_probe", None)
        if not isinstance(gate, ProbeGate):
            gate = ProbeGate()
            state.equipment_probe = gate

        def start_probe(host: str) -> None:
            def run() -> None:
                try:
                    gate.body = equipment_probe("connect", host)
                except Exception:
                    gate.body = {"error": "not_found"}
                finally:
                    gate.running = False

            threading.Thread(target=run, name="equipment-status", daemon=True).start()

        # Connected: never open a second SMB session. Otherwise at most one probe every 30 s,
        # and this response does not wait for it.
        return status_report(puller, device, gate, time.monotonic(), start_probe)

    @app.post("/host/api/windows-equipment/cancel")
    def windows_equipment_cancel(_body: EquipmentAddress, request: Request):
        require_windows_equipment(request)
        from host.asiair.windows_equipment import cancel_probe

        return {"ok": cancel_probe()}

    @app.get("/host/api/windows-equipment/firewall")
    def windows_equipment_firewall(request: Request):
        require_windows_equipment(request)
        if state.platform.name != "windows":
            return {"error": None}
        from host.platform.windows_firewall import status

        return {"error": status()}

    @app.post("/host/api/windows-equipment/firewall")
    def windows_equipment_repair(_body: EquipmentAddress, request: Request):
        require_windows_equipment(request)
        if state.platform.name != "windows":
            return {"ok": False}
        from host.platform.windows_firewall import repair

        return {"ok": repair()}

    @app.get("/host/api/asiair/calibration")
    def asiair_calibration(request: Request, kind: str, drive: str = ""):
        _require_admin(state, request)
        from host.asiair.manual_calibration import list_frames
        try:
            return {"frames": list_frames(state.asiair.calibration_share(drive), kind)}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except (OSError, RuntimeError, AttributeError) as exc:
            raise HTTPException(409, "Connect to the ASIAIR to read its calibration folders.") from exc

    @app.get("/host/api/asiair/calibration/frame")
    def asiair_calibration_frame(request: Request, kind: str, root: str, folder: str, path: str, drive: str = ""):
        _require_admin(state, request)
        from host.asiair.manual_calibration import frame_reader, roots_for
        from app.manual_calibration import require_under
        try:
            if root not in roots_for(kind):
                raise ValueError("Choose a listed ASIAIR calibration folder.")
            if folder != root:
                require_under(folder, root)
            require_under(path, folder)
            if path.rpartition("/")[0] != folder:
                raise ValueError("Choose a file directly inside the selected folder.")
            stream, size = frame_reader(state.asiair.calibration_share(drive), kind, root, path)
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(422, "Choose a listed frame inside the selected calibration folder.") from exc
        except (OSError, RuntimeError, AttributeError) as exc:
            raise HTTPException(409, "Reconnect to the ASIAIR and try again.") from exc

        def chunks():
            with stream:
                remaining = size
                while remaining:
                    data = stream.read(min(remaining, 1024 * 1024))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        return StreamingResponse(chunks(), media_type="application/octet-stream",
                                 headers={"Content-Length": str(size), "Cache-Control": "no-store"})

    @app.put("/host/api/asiair")
    def asiair_import(body: AsiairImportBody, request: Request):
        _require_admin(state, request)
        if not state.party or state.party.get("status") == "closed":
            raise HTTPException(status_code=409, detail="Open a party before choosing a drive.")
        if body.drive is not None:
            drive = body.drive.strip().lower()
            if drive and drive not in _DRIVE_IDS:
                raise HTTPException(status_code=422, detail="Choose onboard, USB, or SD.")
            state.party["asiair_drive"] = drive or None
        if body.folder is not None:
            folder = body.folder.strip()
            if len(folder) > 160:
                raise HTTPException(status_code=422, detail="That folder name is too long.")
            state.party["asiair_folder"] = folder or None
        _save_party_config(state, str(state.party.get("name") or "Star Party"), state.party.get("target"))
        _push_import(state)
        return _asiair_body(state)

    @app.post("/host/api/network/lan")
    def lan(body: LanBody, request: Request):
        _require_admin(state, request)
        try:
            info = state.network.set_lan_mode(body.enabled, body.address)
        except NoPrivateAddress as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        _save_lan(state, info.enabled, info.chosen)
        return {"lan": asdict(info)}

    @app.post("/host/api/network/tunnel")
    def tunnel(body: TunnelBody, request: Request):
        _require_admin(state, request)
        info = state.network.start_tunnel() if body.enabled else state.network.stop_tunnel()
        state.tunnel_origin_port = getattr(state.network, "origin_port", None)
        if body.enabled:
            from host.core.run import publish_tunnel_origin_port

            publish_tunnel_origin_port(state)
        code = 202 if info.state == "starting" else 200
        return JSONResponse({"tunnel": asdict(info)}, status_code=code)

    @app.get("/host/api/qr")
    def qr(request: Request, text: str = ""):
        _require_admin(state, request)
        if len(text) > 512:
            raise HTTPException(status_code=422, detail="text must be 512 characters or fewer.")
        svg = state.network.qr_svg(text)
        return Response(content=svg, media_type="image/svg+xml")

    @app.post("/host/api/invites", status_code=201)
    def create_invite(body: InviteBody, request: Request):
        _require_admin(state, request)
        if not state.party or state.party.get("status") != "open":
            raise HTTPException(status_code=409, detail="Open a party before creating an invite.")
        try:
            created = state.invites.create(
                party_id=state.party["id"],
                label=body.label,
                ttl_minutes=body.ttl_minutes,
                max_uses=body.max_uses,
            )
        except InviteError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
        created["links"] = state.network.invite_links(created["token"])
        return created

    @app.get("/host/api/invites")
    def list_invites(request: Request):
        _require_admin(state, request)
        return {"invites": state.invites.list_public()}

    def _revoke_invite(invite_id: str, request: Request):
        _require_admin(state, request)
        if not state.invites.revoke(invite_id):
            raise HTTPException(status_code=404, detail="Unknown invite")
        return {"ok": True}

    @app.delete("/host/api/invites/{invite_id}")
    def delete_invite(invite_id: str, request: Request):
        return _revoke_invite(invite_id, request)

    @app.post("/host/api/invites/{invite_id}/restore")
    def restore_invite(invite_id: str, request: Request):
        _require_admin(state, request)
        if not state.invites.restore(invite_id):
            raise HTTPException(status_code=404, detail="Unknown invite")
        return {"ok": True}

    @app.delete("/api/host/invites/{invite_id}")
    def delete_invite_for_webui(invite_id: str, request: Request):
        """Admin revoke the host page button calls. Same host-key check as the other admin routes."""
        return _revoke_invite(invite_id, request)

    def _party_line(invite: str) -> str | None:
        """Party name only when this token is known and still usable. Otherwise None."""
        if not _known_invite(state, invite):
            return None
        row = state.invites._row_for(invite)
        if row is None or state.invites._reason(row) is not None:
            return None
        party = state.party or {}
        if party.get("status") == "closed":
            return None
        name = str(party.get("name") or "Star Party")
        target = str(party.get("target") or "").strip()
        members = int(party.get("members") or 1)
        guest_word = "guest" if members == 1 else "guests"
        line = name
        if target:
            line += f" · imaging {target}"
        line += f" · {members} {guest_word} here"
        return line

    def _guest_page(invite: str, *, headline: str, lede: str, offer_join: bool, show_host_link: bool, status_code: int = 200) -> HTMLResponse:
        from html import escape
        safe = escape(invite or "", quote=True)
        title = escape(headline)
        detail = escape(lede)
        button = ""
        if offer_join:
            button = (
                "<form method=\"post\" action=\"/join\">"
                f"<input type=\"hidden\" name=\"invite\" value=\"{safe}\">"
                "<button type=\"submit\">Join the party</button></form>"
            )
        body = (
            "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            "<meta name=\"color-scheme\" content=\"dark\">"
            f"<title>{title}</title>"
            "<link rel=\"stylesheet\" href=\"/host/css/host.css\">"
            "<script>(function(){try{var n=localStorage.getItem('sp-night');"
            "if(n==='1')document.documentElement.classList.add('night');"
            "}catch(e){}})();</script></head><body class=\"join-page\">"
            "<main class=\"join-card\">"
            f"<h1>{title}</h1><p>{detail}</p>{button}"
            + ("<p class=\"muted\">No account needed. Your phone joins as a guest.</p>" if offer_join else
               "<p><a href=\"/host/\">Open the host page</a></p>" if show_host_link else
               "" if "new QR" in lede else
               "<p class=\"muted\">Ask the host for a new QR code.</p>")
            + "</main></body></html>"
        )
        return HTMLResponse(body, status_code=status_code)

    def _join_page(invite: str, request: Request) -> HTMLResponse:
        line = _party_line(invite)
        if line:
            return _guest_page(
                invite, headline=line, lede="Join this star party on this device.",
                offer_join=True, show_host_link=False,
            )
        return _join_unusable(request)

    def _join_unusable(request: Request) -> HTMLResponse:
        return _guest_page(
            "",
            headline="This invite can't be used",
            lede="This invite can't be used. It may have expired or been used up. Ask the host for a new QR.",
            offer_join=False,
            show_host_link=_on_host_machine(state, request),
        )

    @app.get("/join")
    def join_page(request: Request, invite: str = ""):
        """A link preview must not redeem. The page posts to redeem."""
        retry = public.hit(_public_rate_key(state, request, invite))
        if retry is not None:
            raise _too_many(retry)
        return _join_page(invite, request)

    @app.post("/join")
    async def join_submit(request: Request):
        form = await request.form()
        invite = str(form.get("invite") or request.query_params.get("invite") or "")
        retry = public.hit(_public_rate_key(state, request, invite))
        if retry is not None:
            raise _too_many(retry)
        try:
            redeemed = _redeem(
                state, invite, "Browser guest", presented=request.cookies.get("st_session"),
            )
        except InviteError as exc:
            status = 404 if exc.status == 404 else 410
            return HTMLResponse(_join_unusable(request).body, status_code=status, media_type="text/html")
        response = RedirectResponse(url=f"/party/{redeemed['party_id']}", status_code=302)
        response.set_cookie(
            "st_session",
            redeemed["token"],
            httponly=True,
            samesite="lax",
            path="/",
            max_age=7 * 86400,
            secure=_request_is_https(request),
        )
        return response

    # Junk and other unknown tokens share the client IP. They do not spend a
    # real invite's bucket or the global ceiling that valid redeems use.
    redeem_failures = _Gate(int(os.environ.get("STARPARTY_REDEEM_PER_TOKEN", "10")))
    redeem_pace = _Pace(
        int(os.environ.get("STARPARTY_REDEEM_BURST", "32")),
        float(os.environ.get("STARPARTY_REDEEM_PER_MINUTE", "4")),
    )

    @app.post("/host/api/public/redeem")
    def redeem(body: RedeemBody, request: Request):
        presented = _presented_device(request)
        client_id = (body.client_id or request.headers.get("x-sp-client") or "").strip()[:64] or None
        repeat = _known_invite(state, body.token) and state.invites.same_client(body.token, presented, client_id)
        if _known_invite(state, body.token):
            retry = None if repeat else _pace_redeem(redeem_pace, state, request, body.token)
        else:
            retry = redeem_failures.hit(_ip_rate_key(state, request))
        if retry is not None:
            raise _too_many(retry)
        try:
            return _redeem(state, body.token, body.device_name, presented=presented, client_id=client_id)
        except InviteError as exc:
            body_out = {"detail": exc.detail}
            if exc.reason:
                body_out["reason"] = exc.reason
            return JSONResponse(body_out, status_code=exc.status)
        except Exception:
            # pythonw has no console, and uvicorn's traceback does not go to host.log.
            logging.getLogger("starparty.host").exception("guest redeem failed")
            raise

    # FastAPI's HTTPException detail is a string. Attach reason via a handler below.
    @app.exception_handler(InviteError)
    async def invite_error(_request: Request, exc: InviteError):
        body = {"detail": exc.detail}
        if exc.reason:
            body["reason"] = exc.reason
        return JSONResponse(body, status_code=exc.status)

    @app.get("/host")
    @app.get("/host/")
    def host_page(request: Request):
        _refuse_off_machine(state, request)
        return HTMLResponse(_with_port(_static_index(), state.port))

    @app.get("/host/{asset_path:path}")
    def host_asset(asset_path: str, request: Request):
        # The join page links these. They are static and hold no secrets.
        if not (asset_path.startswith("css/") or asset_path.startswith("js/")):
            _refuse_off_machine(state, request)
        if asset_path in {"", "index.html"}:
            return HTMLResponse(_with_port(_static_index(), state.port))
        root = _static_root().resolve()
        target = (root / asset_path).resolve()
        if target != root and root not in target.parents:
            raise HTTPException(status_code=404, detail="Not found")
        if not target.is_file():
            raise HTTPException(status_code=404, detail="Not found")
        return FileResponse(target)

    def _upload_authorized(token: str) -> bool:
        """A member device token or a user JWT this server signed.

        The device check is one hash lookup in memory. A JWT is one local HMAC
        check. A junk bearer is neither, and it does not open the database.
        The route still calls resolve_user before it keeps an upload.
        """
        if not token or _same(token, state.secrets.get("host_key") or ""):
            return False
        if state.invites.token_usable(token):
            return True
        if token.count(".") != 2:
            return False
        try:
            import jwt
            from app.config import get_settings
            payload = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
        except Exception:
            return False
        return isinstance(payload, dict) and payload.get("typ") == "user" and payload.get("uid") is not None

    @app.middleware("http")
    async def _host_front_door(request: Request, call_next):
        if request.method == "GET" and request.url.path == "/":
            # The native window sends this header. A normal browser on this PC still
            # opens the host page, which is what start_host.bat does.
            if (request.headers.get("x-starparty-desktop") == "1"
                    and _browser_is_on_this_computer(state, request)):
                from app.webapp import available, index_html
                if not available():
                    return HTMLResponse(
                        "<!doctype html><title>Star Party</title>"
                        "<p>The iPhone app files are not in this host folder.</p>",
                        status_code=503,
                    )
                return HTMLResponse(index_html(desktop=True), headers={"Cache-Control": "no-cache"})
            if _browser_is_on_this_computer(state, request):
                return RedirectResponse("/host/", status_code=302)
            return _guest_page(
                "",
                headline="Ask the host to show you the invite QR",
                lede="This address is the party's computer. A guest joins with the invite QR, not this page.",
                offer_join=False,
                show_host_link=_on_host_machine(state, request),
            )
        return await call_next(request)

    from starlette.exceptions import HTTPException as StarletteHTTPException

    @app.exception_handler(StarletteHTTPException)
    async def _browser_error_page(request: Request, exc: StarletteHTTPException):
        accept = (request.headers.get("accept") or "").lower()
        headers = exc.headers
        # A browser navigation sends text/html. API clients send application/json or */*.
        wants_html = "text/html" in accept and "application/json" not in accept
        detail = exc.detail if isinstance(exc.detail, str) else "Something went wrong."
        if not wants_html:
            return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=headers)
        friendly = {
            401: "You need to sign in again.",
            403: "That page is only for the host.",
            404: "That page isn't here.",
        }.get(exc.status_code, "Something went wrong. Try the host page.")
        page = _guest_page(
            "", headline="Something went wrong", lede=friendly, offer_join=False,
            show_host_link=_on_host_machine(state, request), status_code=exc.status_code,
        )
        if headers:
            page.headers.update(headers)
        return page

    @app.exception_handler(OSError)
    async def capacity_error(_request: Request, exc: OSError):
        if getattr(exc, "errno", None) not in {errno.EMFILE, errno.ENFILE, errno.ENOMEM, errno.ENOSPC}:
            raise exc
        from host.core.busy_log import log_busy
        log_busy(f"{exc.errno} {exc}", path=str(_request.url.path))
        return JSONResponse(
            {"detail": "The host is busy. Retrying."},
            status_code=503,
            headers={"Retry-After": "2"},
        )

    from app.db import DbBusyMiddleware
    app.add_middleware(DbBusyMiddleware)

    from host.core.http_limits import bind_connection_limits
    from host.core.upload_guard import install_upload_guard
    bind_connection_limits(state, authorize=_upload_authorized)
    from host.core.upload_guard import set_guest_identity, set_guest_invite
    set_guest_identity(state.invites.guest_identity)
    set_guest_invite(state.invites.guest_invite)
    install_upload_guard(
        app,
        authorize=_upload_authorized,
        denial=lambda token: state.invites.denial_detail(token),
        tunnel_port=lambda: getattr(state, "tunnel_origin_port", None),
        host_port=lambda: getattr(state, "port", None),
        desktop_port=lambda: getattr(state, "desktop_port", None),
        interfaces=lambda: _interface_addresses(state),
    )
    from app.dashboard_page import asset_dir
    folder = asset_dir()
    if folder.is_dir():
        from fastapi.staticfiles import StaticFiles
        app.mount("/dashboard-assets", StaticFiles(directory=str(folder)), name="dashboard-assets")

    return app


def _static_root() -> Path:
    repo_web = Path(__file__).resolve().parents[2] / "host" / "web" / "static"
    if repo_web.is_dir():
        return repo_web
    return _STATIC


def _presented_device(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
        if token:
            return token
    cookie = request.cookies.get("st_session")
    return cookie or None


def _pace_redeem(pace: _Pace, state: HostState, request: Request, invite: str) -> float | None:
    """New redeems: a burst, then a few per minute, per address and per invite."""
    from host.core.upload_guard import body_client_ip

    address = body_client_ip(request.scope, getattr(state, "tunnel_origin_port", None))
    for key in (f"ip:{address}", f"invite:{invite}"):
        wait = pace.allow(key)
        if wait is not None:
            return wait
    return None


def _party_is_open(party) -> bool:
    """Host memory says "open". The database says "live" for the same party."""
    return isinstance(party, dict) and party.get("status") in {"open", "live"}


def _reload_party(state: HostState) -> None:
    """Read the feed now. A reopen or a new party must not wait for the next frame."""
    store = getattr(getattr(state, "invites", None), "store", None)
    resolve = getattr(store, "resolve_feed", None)
    if not callable(resolve):
        return
    try:
        memory = state.party if isinstance(state.party, dict) else None
        resolved = resolve(memory)
    except Exception:
        logging.getLogger("starparty.host").exception("could not read the party feed")
        return
    from host.core.invite_store import KEEP
    if resolved is KEEP:
        return
    state.party = resolved if isinstance(resolved, dict) else None


def _redeem(state: HostState, token: str, device_name: str, *, presented: str | None = None, client_id: str | None = None) -> dict:
    if not _party_is_open(state.party):
        _reload_party(state)
    if not _party_is_open(state.party):
        if state.invites._row_for(token) is None:
            raise InviteError(404, "Unknown invite")
        raise InviteError(410, GENERIC, "party_ended")
    redeemed = state.invites.redeem(
        token, device_name, state.party["id"], state.party.get("stack_id"),
        presented=presented, client_id=client_id,
    )
    live = sum(1 for device in state.invites.devices.values() if not device["revoked"])
    state.party["members"] = 1 + live
    return redeemed


def _party_epoch(value) -> float | None:
    """Party start as a UTC epoch. Naive database values are UTC, not local time."""
    from app.utc_time import epoch

    return epoch(value)


def _stamp_party_start(state: HostState) -> None:
    party = state.party
    if not party or party.get("created_at") is not None:
        return
    party["created_at"] = time.time()


def _hydrate_import(state: HostState) -> None:
    """Restore the per-party drive and folder, then tell the puller."""
    saved = state.config.get("party") if isinstance(state.config.get("party"), dict) else {}
    party = state.party
    if party is not None:
        if not party.get("asiair_drive") and saved.get("asiair_drive"):
            party["asiair_drive"] = saved.get("asiair_drive")
        if not party.get("asiair_folder") and saved.get("asiair_folder"):
            party["asiair_folder"] = saved.get("asiair_folder")
        if party.get("created_at") is None and saved.get("created_at") is not None:
            party["created_at"] = saved.get("created_at")
    _push_import(state)


def _push_import(state: HostState) -> None:
    fn = getattr(state.asiair, "set_import", None)
    if not callable(fn):
        return
    party = state.party or {}
    if party.get("status") == "closed":
        party = {}
    fn(
        drive=party.get("asiair_drive"),
        folder=party.get("asiair_folder"),
        target=party.get("target"),
        party_start=_party_epoch(party.get("created_at")),
    )


def _asiair_body(state: HostState) -> dict:
    body = asdict(state.asiair.status())
    view = getattr(state.asiair, "import_view", None)
    if callable(view):
        body.update(view())
    party = state.party or {}
    drives = body.get("drives") or []
    saved = party.get("asiair_drive")
    if saved and (not drives or any(item.get("id") == saved for item in drives if isinstance(item, dict))):
        body["drive"] = saved
    if party.get("asiair_folder"):
        body["folder"] = party.get("asiair_folder")
    body.setdefault("drives", [])
    body.setdefault("folders", [])
    body.setdefault("drive", None)
    body.setdefault("folder", None)
    if party.get("created_at") is not None and body.get("party_start") is None:
        body["party_start"] = _party_epoch(party.get("created_at"))
    return body


def _save_party_config(state: HostState, name: str, target: Optional[str]) -> None:
    from host.core.config import save_config
    party = dict(state.config.get("party") or {})
    party["name"] = name
    party["target"] = target
    live = state.party or {}
    if live.get("created_at") is not None:
        party["created_at"] = live.get("created_at")
    if "asiair_drive" in live:
        party["asiair_drive"] = live.get("asiair_drive")
    if "asiair_folder" in live:
        party["asiair_folder"] = live.get("asiair_folder")
    state.config["party"] = party
    save_config(state.config_path, state.config)
    try:
        state.config_mtime = state.config_path.stat().st_mtime
    except OSError:
        pass


def _save_lan(state: HostState, enabled: bool, chosen: Optional[str]) -> None:
    from host.core.config import save_config
    state.config["lan_mode"] = enabled
    state.config["lan_address"] = chosen
    save_config(state.config_path, state.config)
    try:
        state.config_mtime = state.config_path.stat().st_mtime
    except OSError:
        pass
