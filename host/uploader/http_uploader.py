"""Guest uploader: redeem an invite, queue lights, stream them, never send one twice.

`create_uploader(root, platform, config)` is the factory in DESIGN.md 3.13.
`root` is `<STARPARTY_HOME>/uploader`. State stays in that directory.
"""

from __future__ import annotations

import json
import os
import random
import socket
import sys
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlsplit

from host.contracts.asiair import AsiairStatus
from host.contracts.types import (
    PulledFrame,
    SinkRejected,
    SinkRetryable,
    SinkStatus,
)
from host.contracts.uploader import UploadTarget
from host.uploader.retry import (
    MSG_ACCESS_ENDED,
    MSG_BAD_LINK,
    MSG_BUSY,
    MSG_DISK_FULL,
    MSG_INVITE_DEAD,
    MSG_OFFLINE,
    MSG_PASTE,
    MSG_UNKNOWN_INVITE,
    MSG_UNREACHABLE,
    backoff_seconds,
    parse_retry_after,
)
from host.uploader.sent_store import SentStore
from host.uploader.stream import StreamOutcome, probe_health, upload_stream
from host.uploader.transport import TransportError, http_exchange
from host.preupload_gate import PreuploadGate

UPLOADER_PORT = 8742


class UploaderCrash(BaseException):
    """Injected by tests to kill the worker between complete and the sent-store."""


@dataclass
class _Item:
    sha256: str
    local_path: str
    name: str
    size: int
    frame_type: str
    rig: str
    remote_key: str
    state: str = "queued"
    attempts: int = 0
    next_at: float = 0.0
    error: Optional[str] = None
    permanent: bool = False
    added_at: float = 0.0
    host: str = ""
    party_id: str = ""

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, raw: dict) -> "_Item":
        return cls(
            sha256=str(raw["sha256"]).lower(),
            local_path=str(raw.get("local_path") or ""),
            name=str(raw.get("name") or "frame.fits"),
            size=int(raw.get("size") or 0),
            frame_type=str(raw.get("frame_type") or "light"),
            rig=str(raw.get("rig") or "default"),
            remote_key=str(raw.get("remote_key") or ""),
            state=str(raw.get("state") or "queued"),
            attempts=int(raw.get("attempts") or 0),
            next_at=float(raw.get("next_at") or 0),
            error=raw.get("error"),
            permanent=bool(raw.get("permanent")),
            added_at=float(raw.get("added_at") or 0),
            host=str(raw.get("host") or ""),
            party_id=str(raw.get("party_id") or ""),
        )


@dataclass
class _Session:
    base_url: str
    invite_token: str
    device_token: str
    party_id: int
    stack_id: str
    expires_at: str
    party_name: str
    device_name: str
    revoked: bool = False


def _rank(frame_type: str) -> int:
    if not frame_type or frame_type == "light":
        return 0
    return {"bias": 1, "dark": 2, "flat": 3, "darkflat": 4}.get(frame_type, 5)


def _expired(expires_at: str, now: float) -> bool:
    from app.utc_time import epoch

    stamp = epoch(expires_at)
    if stamp is None:
        return False
    return stamp <= now


def _netloc(base_url: str) -> str:
    return urlsplit(base_url).netloc or base_url


def _via(base_url: str) -> str:
    host = (urlsplit(base_url).hostname or "").lower()
    if host.endswith(".trycloudflare.com") or host == "trycloudflare.com":
        return "tunnel"
    return "lan"


def _windows_lock(handle) -> None:
    """Lock byte 0. The file is not opened for append, so the position is not already at EOF."""
    import msvcrt

    handle.seek(0)
    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)


def _windows_unlock(handle) -> None:
    import msvcrt

    handle.seek(0)
    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def _acquire_instance_lock(root: Path):
    """One uploader per root. Held until stop(). A second launch exits before the spool sweep."""
    path = root / "uploader.lock"
    if sys.platform == "win32":
        if not path.is_file() or path.stat().st_size < 1:
            path.write_bytes(b"\0")
        handle = open(path, "r+b")
    else:
        handle = open(path, "a+", encoding="utf-8")
    try:
        if sys.platform == "win32":
            _windows_lock(handle)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise SystemExit("Star Party uploader is already running.") from None
    return handle


class HttpUploader:
    """FrameSink that uploads to a host. `accept` copies into the spool, then enqueues."""

    def __init__(self, root: Path, platform: object, config: Optional[dict] = None) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._instance_lock = _acquire_instance_lock(self.root)
        self.platform = platform
        self.config = dict(config or {})
        self.home = self.root.parent
        data_dir = self.config.get("data_dir")
        self.data_dir = Path(data_dir) if data_dir else self.home / "data"
        self.sent = SentStore(self.root / "sent-sha256.txt")
        self._items: list[_Item] = []
        self._session: Optional[_Session] = None
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._source = None
        self.source_factory: Optional[Callable] = None
        self._asiair_error: Optional[str] = None
        self._message = MSG_PASTE
        self._halted = False
        self._needs_probe = False
        self._fail_streak = 0
        self._paused_reason: Optional[str] = None
        self._last_error: Optional[str] = None
        self._last_ok_at: Optional[float] = None
        self._bytes_sent = 0
        self._bytes_total = 0
        self._now_fn: Callable[[], float] = time.time
        self._sleeper: Optional[Callable[[float], None]] = None
        self._random: Callable[[], float] = random.random
        self.io_timeout = 120.0
        self.before_sent_flush: Optional[Callable[[str], None]] = None
        self.after_sent_flush: Optional[Callable[[str], None]] = None
        self.run_token = __import__("secrets").token_urlsafe(32)
        self._httpd = None
        self._page_thread: Optional[threading.Thread] = None
        self.page_url = ""
        self.port = UPLOADER_PORT
        self.last_wait_s = 0.0
        self.pause_log: list[Optional[str]] = []
        self.stats: dict = {
            "body_bytes_sent": 0,
            "failed_body_bytes": 0,
            "resume_offsets": [],
            "restart_flags": [],
        }
        self._device_name = _device_name(self.config)
        self.preupload = PreuploadGate.from_config(self.config)
        self._skipped: list[dict] = []
        self._load_session()
        self._migrate_sent_store()
        self._load_queue()
        self._load_skipped()
        self._sweep_partials()

    def set_clock(self, now: Callable[[], float], sleep: Callable[[float], None], random_fn: Optional[Callable[[], float]] = None) -> None:
        """Test hook. `sleep` should advance `now` by the same amount."""
        self._now_fn = now
        self._sleeper = sleep
        if random_fn is not None:
            self._random = random_fn

    def configure(self, target: UploadTarget) -> None:
        """Redeem the invite and store the device token under this uploader root."""
        try:
            result = http_exchange(
                target.base_url,
                "POST",
                "/host/api/public/redeem",
                headers={"Content-Type": "application/json"},
                body=json.dumps({"token": target.invite_token, "device_name": self._device_name}).encode("utf-8"),
                timeout=self.io_timeout,
            )
        except TransportError as exc:
            self._set_banner(MSG_OFFLINE, MSG_OFFLINE, "server_unreachable")
            raise SinkRetryable(MSG_OFFLINE) from exc
        payload = result.json()
        if result.status == 404:
            self._set_banner(MSG_UNKNOWN_INVITE, MSG_UNKNOWN_INVITE, "invite_invalid")
            raise SinkRejected(MSG_UNKNOWN_INVITE)
        if result.status == 410:
            self._set_banner(MSG_INVITE_DEAD, MSG_INVITE_DEAD, "invite_invalid")
            raise SinkRejected(MSG_INVITE_DEAD)
        if result.status == 401:
            self._set_banner(MSG_ACCESS_ENDED, MSG_ACCESS_ENDED, "invite_invalid")
            raise SinkRejected(MSG_ACCESS_ENDED)
        if result.status == 429 or result.status >= 500:
            message = MSG_BUSY if result.status == 429 else MSG_UNREACHABLE
            self._set_banner(message, message, "server_unreachable")
            raise SinkRetryable(message, parse_retry_after(result.headers.get("retry-after")))
        if not (200 <= result.status < 300):
            self._set_banner(MSG_BAD_LINK, MSG_BAD_LINK, None)
            raise SinkRejected(MSG_BAD_LINK)
        device = str(payload.get("token") or "")
        stack_id = str(payload.get("stack_id") or "")
        if payload.get("party_id") is None or not device or not stack_id:
            self._set_banner(MSG_BAD_LINK, MSG_BAD_LINK, None)
            raise SinkRejected(MSG_BAD_LINK)
        party_id = int(payload["party_id"])
        party_name = self._lookup_party_name(target.base_url, device, party_id, payload)
        session = _Session(
            base_url=target.base_url.rstrip("/"),
            invite_token=target.invite_token,
            device_token=device,
            party_id=party_id,
            stack_id=stack_id,
            expires_at=str(payload.get("expires_at") or ""),
            party_name=party_name,
            device_name=self._device_name,
            revoked=False,
        )
        with self._lock:
            self._session = session
            self._halted = False
            self._paused_reason = None
            self._message = f"Connected to {_netloc(session.base_url)}, party {party_name}"
            self._write_secrets_locked(session)
            self._write_public_config_locked(session.base_url)
        self._wake.set()

    def target(self) -> Optional[UploadTarget]:
        session = self._session
        if session is None:
            return None
        return UploadTarget(session.base_url, session.invite_token)

    def set_preupload_gate(self, enabled: bool) -> None:
        self.preupload.set_enabled(enabled)

    def force_skipped(self, sha256: str | None = None) -> int:
        """Queue previously skipped lights for upload. Source files stay where they are."""
        queued = 0
        with self._lock:
            pending = list(self._skipped)
        for row in pending:
            digest = str(row.get("sha256") or "")
            if sha256 and digest != str(sha256).lower():
                continue
            path = Path(row.get("path") or "")
            if not path.is_file():
                continue
            self.preupload.allow_force(digest)
            frame = PulledFrame(
                local_path=path,
                name=str(row.get("name") or path.name),
                size=path.stat().st_size,
                sha256=digest,
                frame_type=row.get("frame_type") or "light",
                remote_key=str(row.get("remote_key") or ""),
                mtime=path.stat().st_mtime,
                rig=str(row.get("rig") or "default"),
            )
            self.accept(frame)
            queued += 1
            with self._lock:
                self._skipped = [item for item in self._skipped if item.get("sha256") != digest]
                self._save_skipped_locked()
        if queued:
            self._wake.set()
        return queued

    def retry_failed(self) -> None:
        if self._halted:
            return
        with self._lock:
            for item in self._items:
                if item.state == "failed":
                    item.state = "queued"
                    item.permanent = False
                    item.next_at = 0.0
                    item.error = None
            self._save_queue_locked()
        self._wake.set()

    def accept(self, frame: PulledFrame) -> None:
        digest = (frame.sha256 or "").lower()
        if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            raise SinkRejected("This frame has no checksum. It was not sent.")
        with self._lock:
            host, party = self._scope_locked()
            if host and self.sent.contains(host, party, digest):
                return
            if any(item.sha256 == digest and item.host == host and item.party_id == party for item in self._items):
                return
        try:
            stored = self._retain(frame)
        except SinkRetryable:
            raise
        except OSError as exc:
            raise SinkRetryable("The frame could not be read. It will be tried again.") from exc
        size = stored.stat().st_size
        if size != int(frame.size):
            self._unlink_spool(str(stored))
            raise SinkRejected("The frame size changed. It was not sent.")
        decision = self.preupload.evaluate_path(
            stored,
            frame_type=frame.frame_type or "light",
            rig=frame.rig or "default",
            sha256=digest,
            name=frame.name or "frame.fits",
        )
        if not decision.accept:
            self._record_skip(frame, stored, decision)
            return
        with self._lock:
            host, party = self._scope_locked()
            if host and self.sent.contains(host, party, digest):
                return
            if any(item.sha256 == digest and item.host == host and item.party_id == party for item in self._items):
                return
            item = _Item(
                sha256=digest,
                local_path=str(stored),
                name=frame.name or "frame.fits",
                size=size,
                frame_type=frame.frame_type or "light",
                rig=frame.rig or "default",
                remote_key=frame.remote_key or "",
                state="queued",
                added_at=self._now(),
                host=host,
                party_id=party,
            )
            self._items.append(item)
            self._save_queue_locked()
        self._wake.set()

    def status(self) -> SinkStatus:
        with self._lock:
            return self._status_locked()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="uploader-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        source = self._source
        if source is not None:
            try:
                source.stop()
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5)
        httpd = self._httpd
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
            self._httpd = None
        page = self._page_thread
        if page is not None and page is not threading.current_thread():
            page.join(timeout=2)
        self._save_queue()
        self._release_instance_lock()

    def connect_asiair(self, manual_host: Optional[str] = None) -> None:
        """Start the read-only ASIAIR source (or the folder fallback) with this uploader as the sink."""
        try:
            source = self._make_source()
        except ImportError:
            self._asiair_error = "ASIAIR connect is not ready in this build yet."
            return
        except Exception:
            self._asiair_error = "Cannot see an ASIAIR on this network. Join its Wi-Fi (ASIAIR_...) or check the address."
            return
        self._source = source
        self._asiair_error = None
        source.start(self, manual_host)

    def open_page(self, port: int | None = None) -> str:
        """Bind the status page to 127.0.0.1 only. Returns the local URL.

        With no port, precedence is STARPARTY_UPLOADER_PORT, then
        uploader.status_port, then 8742. A taken port exits within 5 seconds.
        """
        if self._httpd is not None:
            return self.page_url
        from host.uploader.ports import PortError, bind_status_socket, resolve_status_port
        from host.uploader.status_page import UploaderServer

        try:
            chosen = resolve_status_port(self.config) if port is None else int(port)
            sock = bind_status_socket(chosen)
            server = UploaderServer(("127.0.0.1", int(sock.getsockname()[1])), self, bound=sock)
        except PortError as exc:
            raise SystemExit(str(exc)) from exc
        except OSError as exc:
            failed = chosen if "chosen" in locals() else port
            raise SystemExit(
                f"Port {failed} is in use. Set STARPARTY_UPLOADER_PORT or change status_port in config.json."
            ) from exc
        server.daemon_threads = True
        self._httpd = server
        self.port = int(server.server_address[1])
        self.page_url = f"http://127.0.0.1:{self.port}/"
        self._page_thread = threading.Thread(target=server.serve_forever, name="uploader-page", daemon=True)
        self._page_thread.start()
        return self.page_url

    def public_status(self) -> dict:
        """JSON for GET /uploader/status. Never includes a token."""
        with self._lock:
            sink = asdict(self._status_locked())
            session = self._session
            message = self._message
        asiair = self._asiair_block()
        host = _netloc(session.base_url) if session else None
        return {
            "message": message,
            "host": host,
            "via": _via(session.base_url) if session else None,
            "party_name": session.party_name if session else None,
            "party_id": session.party_id if session else None,
            "stack_id": session.stack_id if session else None,
            "connected": bool(session) and not self._halted,
            "sink": sink,
            "asiair": asiair,
            "preupload": self.preupload.status(),
        }

    def _asiair_block(self) -> dict:
        source = self._source
        if source is None:
            block = AsiairStatus()
            if self._asiair_error:
                block.last_error = self._asiair_error
                block.state = "error"
            return asdict(block)
        raw = source.status()
        if hasattr(raw, "__dataclass_fields__"):
            return asdict(raw)
        return dict(raw)

    def _status_locked(self) -> SinkStatus:
        queued = sum(1 for item in self._items if item.state == "queued")
        uploading = sum(1 for item in self._items if item.state == "uploading")
        failed = sum(1 for item in self._items if item.state == "failed")
        return SinkStatus(
            queued=queued,
            uploading=uploading,
            uploaded=len(self.sent),
            failed=failed,
            bytes_sent_current=self._bytes_sent if uploading else 0,
            bytes_total_current=self._bytes_total if uploading else 0,
            last_ok_at=self._last_ok_at,
            last_error=self._last_error,
            paused_reason=self._paused_reason,  # type: ignore[arg-type]
        )

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._iteration()
            except UploaderCrash:
                return
            except Exception:
                if self._stop.is_set():
                    return
                self._defer_current_error(MSG_UNREACHABLE, "server_unreachable", None)

    def _iteration(self) -> None:
        if self._halted or self._session is None:
            self._idle()
            return
        session = self._session
        if session is None or session.revoked or _expired(session.expires_at, self._now()):
            if session is not None and (_expired(session.expires_at, self._now()) or session.revoked):
                self._halt(MSG_ACCESS_ENDED)
            else:
                self._idle()
            return
        item, soonest = self._take_due()
        if item is None:
            if soonest is None:
                self._idle()
            else:
                self._wait(max(0.0, soonest - self._now()), backoff=True)
            return
        if self._needs_probe:
            self._run_probe(session)
            if self._needs_probe or self._stop.is_set():
                return
        self._send_one(session, item)

    def _take_due(self) -> tuple[Optional[_Item], Optional[float]]:
        now = self._now()
        due: list[_Item] = []
        soonest: Optional[float] = None
        drop: list[_Item] = []
        with self._lock:
            host, party = self._scope_locked()
            for item in self._items:
                if item.state != "queued":
                    continue
                item_host = item.host or host
                item_party = item.party_id or party
                if item.host and (item.host != host or item.party_id != party):
                    continue
                if item_host and self.sent.contains(item_host, item_party, item.sha256):
                    drop.append(item)
                    continue
                if item.next_at > now:
                    soonest = item.next_at if soonest is None else min(soonest, item.next_at)
                    continue
                due.append(item)
            for item in drop:
                self._discard_locked(item)
            if drop:
                self._save_queue_locked()
        if not due:
            return None, soonest
        due.sort(key=lambda item: (_rank(item.frame_type), item.added_at))
        return due[0], None

    def _run_probe(self, session: _Session) -> None:
        try:
            ok, retry_after = probe_health(session.base_url, self.io_timeout)
        except Exception:
            ok, retry_after = False, None
        if ok:
            self._needs_probe = False
            return
        message = MSG_BUSY if retry_after else MSG_OFFLINE
        reason = "server_unreachable"
        self._fail_streak += 1
        delay = backoff_seconds(self._fail_streak, self._random)
        if retry_after:
            delay = max(delay, retry_after)
            message = MSG_BUSY if retry_after else MSG_UNREACHABLE
        self._push_wait(delay, message, reason)

    def _send_one(self, session: _Session, item: _Item) -> None:
        path = Path(item.local_path)
        if not path.is_file():
            self._fail_item(item, "The frame file is missing. It was not sent.", permanent=True)
            return
        with self._lock:
            item.state = "uploading"
            item.attempts += 1
            self._bytes_sent = 0
            self._bytes_total = item.size
            self._save_queue_locked()

        def on_progress(sent: int, total: int) -> None:
            with self._lock:
                self._bytes_sent = sent
                self._bytes_total = total

        outcome = upload_stream(
            base_url=session.base_url,
            device_token=session.device_token,
            stack_id=session.stack_id,
            upload_id=item.sha256,
            filename=item.name,
            frame_type=item.frame_type,
            rig=item.rig,
            path=path,
            size=item.size,
            timeout=self.io_timeout,
            on_progress=on_progress,
        )
        self._note_outcome(outcome)
        if outcome.kind == "done":
            self._commit_sent(item)
            return
        if outcome.kind == "rejected":
            self._fail_item(item, outcome.message or "The host rejected this frame.", permanent=True)
            return
        if outcome.kind == "halt":
            with self._lock:
                item.state = "queued"
                item.error = outcome.message
                self._save_queue_locked()
            self._halt(outcome.message or MSG_ACCESS_ENDED)
            return
        if outcome.kind == "disk_full":
            self._fail_streak += 1
            with self._lock:
                item.state = "queued"
                item.error = MSG_DISK_FULL
                item.next_at = self._now() + 60.0
                self._apply_pause_locked(MSG_DISK_FULL, "disk_full")
                self._needs_probe = True
                self._save_queue_locked()
            self._wait(60.0, backoff=True)
            return
        self._fail_streak += 1
        delay = backoff_seconds(self._fail_streak, self._random)
        if outcome.retry_after_s:
            delay = max(delay, outcome.retry_after_s)
        message = outcome.message or MSG_UNREACHABLE
        reason = "server_unreachable"
        with self._lock:
            item.state = "queued"
            item.error = message
            item.next_at = self._now() + delay
            self._apply_pause_locked(message, reason)
            self._needs_probe = True
            self._save_queue_locked()
        self._wait(delay, backoff=True)

    def _commit_sent(self, item: _Item) -> None:
        """2xx is in. The sent-store is written next, and only then the queue forgets the frame."""
        hook = self.before_sent_flush
        if hook is not None:
            hook(item.sha256)
        with self._lock:
            scope_host, scope_party = self._scope_locked()
        host = item.host or scope_host
        party = item.party_id or scope_party
        self.sent.add(host, party, item.sha256)
        after = self.after_sent_flush
        if after is not None:
            after(item.sha256)
        with self._lock:
            self._fail_streak = 0
            self._needs_probe = False
            self._paused_reason = None
            self._last_error = None
            self._last_ok_at = self._now()
            self._bytes_sent = 0
            self._bytes_total = 0
            self._discard_locked(item)
            self._save_queue_locked()

    def _note_outcome(self, outcome: StreamOutcome) -> None:
        with self._lock:
            self.stats["body_bytes_sent"] += outcome.body_bytes_sent
            self.stats["failed_body_bytes"] += outcome.failed_body_bytes
            self.stats["restart_flags"].extend(outcome.restart_flags)
            if outcome.resume_offset:
                self.stats["resume_offsets"].append(outcome.resume_offset)

    def _fail_item(self, item: _Item, message: str, *, permanent: bool) -> None:
        with self._lock:
            item.state = "failed"
            item.permanent = permanent
            item.error = message
            self._last_error = message
            self._bytes_sent = 0
            self._bytes_total = 0
            self._save_queue_locked()

    def _halt(self, message: str) -> None:
        with self._lock:
            self._halted = True
            if self._session is not None:
                self._session.revoked = True
                self._write_secrets_locked(self._session)
            self._apply_pause_locked(message, "invite_invalid")
            self._message = message

    def _push_wait(self, delay: float, message: str, reason: str) -> None:
        with self._lock:
            now = self._now()
            for item in self._items:
                if item.state == "queued":
                    item.next_at = max(item.next_at, now + delay)
                    item.error = message
            self._apply_pause_locked(message, reason)
            self._needs_probe = True
            self._save_queue_locked()
        self._wait(delay, backoff=True)

    def _apply_pause_locked(self, message: str, reason: Optional[str]) -> None:
        self._last_error = message
        self._paused_reason = reason
        self.pause_log.append(reason)

    def _defer_current_error(self, message: str, reason: str, retry_after: Optional[float]) -> None:
        self._fail_streak += 1
        delay = backoff_seconds(self._fail_streak, self._random)
        if retry_after:
            delay = max(delay, retry_after)
        with self._lock:
            for item in self._items:
                if item.state == "uploading":
                    item.state = "queued"
                    item.error = message
                    item.next_at = self._now() + delay
            self._apply_pause_locked(message, reason)
            self._needs_probe = True
            self._save_queue_locked()
        self._wait(delay, backoff=True)

    def _wait(self, seconds: float, *, backoff: bool) -> None:
        if seconds < 0:
            seconds = 0
        self.last_wait_s = seconds
        if backoff and self._sleeper is not None:
            self._sleeper(seconds)
            return
        deadline = time.monotonic() + seconds
        while not self._stop.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            self._wake.wait(timeout=min(remaining, 0.2))
            self._wake.clear()

    def _idle(self) -> None:
        self._wake.wait(timeout=0.05 if self._sleeper is not None else 0.5)
        self._wake.clear()

    def _now(self) -> float:
        return float(self._now_fn())

    def _record_skip(self, frame: PulledFrame, stored: Path, decision) -> None:
        row = {
            "sha256": (frame.sha256 or "").lower(),
            "name": frame.name or stored.name,
            "path": str(stored),
            "frame_type": frame.frame_type or "light",
            "rig": frame.rig or "default",
            "remote_key": frame.remote_key or "",
            "code": decision.code,
            "reason": decision.reason,
            "skip_message": decision.skip_message,
        }
        with self._lock:
            self._skipped = [item for item in self._skipped if item.get("sha256") != row["sha256"]]
            self._skipped.append(row)
            self._save_skipped_locked()
            self._last_error = decision.skip_message
            self._message = decision.skip_message or self._message

    def _load_skipped(self) -> None:
        path = self.root / "skipped.json"
        if not path.is_file():
            return
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(rows, list):
            self._skipped = [row for row in rows if isinstance(row, dict)]
            self.preupload.skipped = [
                {"name": row.get("name"), "sha256": row.get("sha256"), "code": row.get("code"),
                 "reason": row.get("reason"), "skip_message": row.get("skip_message")}
                for row in self._skipped
            ]

    def _save_skipped_locked(self) -> None:
        path = self.root / "skipped.json"
        tmp = path.with_suffix(".json.partial")
        tmp.write_text(json.dumps(self._skipped, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def _retain(self, frame: PulledFrame) -> Path:
        """Copy into our spool before the frame is queued.

        The file appears via a hard link, or via a temp file in the spool directory
        that is fsynced and then ``os.replace``d onto the destination. Nothing is
        queued until that returns, so the upload thread cannot observe a missing path.
        The ASIAIR source may delete its own file as soon as accept returns.
        """
        spool = self.root / "spool"
        spool.mkdir(parents=True, exist_ok=True)
        dest = spool / frame.sha256.lower()
        src = Path(frame.local_path)
        if not src.is_file():
            raise SinkRetryable("The frame file is missing. It will be tried again.")
        if dest.exists() and dest.stat().st_size == src.stat().st_size and dest.stat().st_ino == src.stat().st_ino:
            return dest
        if not dest.exists() and not src.is_symlink():
            try:
                os.link(src, dest)
                return dest
            except OSError:
                pass
        tmp = spool / f".{frame.sha256.lower()}.partial"
        try:
            with open(src, "rb") as incoming, open(tmp, "wb") as outgoing:
                while True:
                    block = incoming.read(1024 * 1024)
                    if not block:
                        break
                    outgoing.write(block)
                outgoing.flush()
                os.fsync(outgoing.fileno())
            os.replace(tmp, dest)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return dest

    def _discard_locked(self, item: _Item) -> None:
        self._items = [existing for existing in self._items if existing is not item]
        self._unlink_spool(item.local_path)

    def _unlink_spool(self, local_path: str) -> None:
        if not local_path:
            return
        path = Path(local_path)
        spool = (self.root / "spool").resolve()
        try:
            resolved = path.resolve()
        except OSError:
            return
        if resolved == spool or spool not in resolved.parents:
            return
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    def _lookup_party_name(self, base_url: str, device: str, party_id: int, payload: dict) -> str:
        for key in ("party_name",):
            if payload.get(key):
                return str(payload[key])[:80]
        party = payload.get("party")
        if isinstance(party, dict) and party.get("name"):
            return str(party["name"])[:80]
        try:
            result = http_exchange(
                base_url,
                "GET",
                f"/api/parties/{party_id}",
                headers={"Authorization": f"Bearer {device}"},
                timeout=self.io_timeout,
            )
        except TransportError:
            return str(party_id)
        if result.status != 200:
            return str(party_id)
        body = result.json()
        nested = body.get("party") if isinstance(body.get("party"), dict) else body
        name = nested.get("name") if isinstance(nested, dict) else None
        return str(name)[:80] if name else str(party_id)

    def _make_source(self):
        """The ASIAIR source is host.asiair. This package does not copy that code."""
        cfg = dict(self.config.get("asiair") or {})
        uploader_cfg = self.config.get("uploader") or {}
        if uploader_cfg.get("source") == "folder":
            cfg["folder_fallback"] = uploader_cfg.get("folder")
            cfg["enabled"] = True
        if self.source_factory is not None:
            return self.source_factory(cfg, self.platform, self.data_dir, self.home)
        from host.asiair import create_source
        from host.asiair.locate_live import attach_locator

        source = create_source(cfg, self.platform, self.data_dir, self.home)
        attach_locator(source)
        return source

    def _set_banner(self, message: str, error: str, reason: Optional[str]) -> None:
        with self._lock:
            self._message = message
            self._last_error = error
            self._paused_reason = reason
            self.pause_log.append(reason)

    def _release_instance_lock(self) -> None:
        handle = getattr(self, "_instance_lock", None)
        self._instance_lock = None
        if handle is None:
            return
        try:
            if sys.platform == "win32":
                try:
                    _windows_unlock(handle)
                except OSError:
                    pass
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()

    def _sweep_partials(self) -> None:
        """Drop leftover spool copies from a crash. Queued frames are not .partial files."""
        spool = self.root / "spool"
        if not spool.is_dir():
            return
        kept: set[Path] = set()
        for item in self._items:
            if item.local_path:
                try:
                    kept.add(Path(item.local_path).resolve())
                except OSError:
                    continue
        for path in spool.iterdir():
            if not path.is_file() or not path.name.endswith(".partial"):
                continue
            try:
                if path.resolve() in kept:
                    continue
                path.unlink()
            except OSError:
                continue

    def _load_queue(self) -> None:
        path = self.root / "queue.json"
        if not path.exists():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, TypeError, KeyError):
            return
        items = []
        for entry in raw.get("items") or []:
            try:
                item = _Item.from_json(entry)
            except (KeyError, TypeError, ValueError):
                continue
            host, party = self._scope_locked()
            item_host = item.host or host
            item_party = item.party_id or party
            if item_host and self.sent.contains(item_host, item_party, item.sha256):
                self._unlink_spool(item.local_path)
                continue
            if item.state == "uploading":
                item.state = "queued"
            items.append(item)
        self._items = items

    def _migrate_sent_store(self) -> None:
        if self._session is None:
            return
        self.sent.migrate_legacy(self._session.base_url, self._session.party_id)

    def _scope_locked(self) -> tuple[str, str]:
        if self._session is None:
            return "", ""
        return self._session.base_url.rstrip("/"), str(self._session.party_id)

    def _load_session(self) -> None:
        path = self.root / "secrets.json"
        if not path.exists():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, TypeError):
            return
        if not raw.get("device_token") or not raw.get("base_url") or not raw.get("stack_id"):
            return
        session = _Session(
            base_url=str(raw["base_url"]),
            invite_token=str(raw.get("invite_token") or ""),
            device_token=str(raw["device_token"]),
            party_id=int(raw.get("party_id") or 0),
            stack_id=str(raw["stack_id"]),
            expires_at=str(raw.get("expires_at") or ""),
            party_name=str(raw.get("party_name") or raw.get("party_id") or ""),
            device_name=str(raw.get("device_name") or self._device_name),
            revoked=bool(raw.get("revoked")),
        )
        self._session = session
        if session.revoked:
            self._halted = True
            self._message = MSG_ACCESS_ENDED
            self._last_error = MSG_ACCESS_ENDED
            self._paused_reason = "invite_invalid"
        else:
            self._message = f"Connected to {_netloc(session.base_url)}, party {session.party_name}"

    def _save_queue(self) -> None:
        with self._lock:
            self._save_queue_locked()

    def _save_queue_locked(self) -> None:
        payload = {"version": 1, "items": [item.to_json() for item in self._items]}
        _atomic_json(self.root / "queue.json", payload, self.platform, secret=False)

    def _write_secrets_locked(self, session: _Session) -> None:
        payload = {
            "base_url": session.base_url,
            "invite_token": session.invite_token,
            "device_token": session.device_token,
            "party_id": session.party_id,
            "stack_id": session.stack_id,
            "expires_at": session.expires_at,
            "party_name": session.party_name,
            "device_name": session.device_name,
            "revoked": session.revoked,
        }
        _atomic_json(self.root / "secrets.json", payload, self.platform, secret=True)

    def _write_public_config_locked(self, base_url: str) -> None:
        uploader_cfg = dict(self.config.get("uploader") or {})
        payload = {
            "target": base_url,
            "source": uploader_cfg.get("source") or "asiair",
            "folder": uploader_cfg.get("folder"),
        }
        _atomic_json(self.root / "config.json", payload, self.platform, secret=False)


def _atomic_json(path: Path, payload: dict, platform: object, *, secret: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    data = json.dumps(payload, indent=2).encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    mode = 0o600 if secret else 0o644
    fd = os.open(tmp, flags, mode)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    replacer = getattr(platform, "atomic_replace", None)
    if replacer is None:
        os.replace(tmp, path)
    else:
        replacer(tmp, path)
    if secret:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _device_name(config: dict) -> str:
    raw = ((config.get("uploader") or {}).get("device_name")) if isinstance(config, dict) else None
    if not raw:
        raw = socket.gethostname()
    cleaned = "".join(ch for ch in str(raw) if ch.isprintable()).strip()
    return (cleaned or "guest")[:80]


def create_uploader(root: Path, platform: object, config: dict) -> HttpUploader:
    """Factory: `host.uploader.create_uploader(root, platform, config) -> Uploader`."""
    return HttpUploader(Path(root), platform, config)
