"""In-process FrameSink. Hands a PulledFrame to the same path as upload_sub."""

from __future__ import annotations

import os
import shutil
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Optional

from host.contracts.types import PulledFrame, SinkRejected, SinkRetryable, SinkStatus

_RETRY = {429, 500, 502, 503, 507}


class LocalIngest:
    def __init__(self, stack_id: str, member: dict, upload=None) -> None:
        self.stack_id = stack_id
        self.member = member
        self._upload = upload or _engine_upload
        self._status = SinkStatus()
        self._seen: set[str] = set()
        self._running = False

    def start(self) -> None:
        self._running = True

    def stop(self) -> None:
        self._running = False

    def status(self) -> SinkStatus:
        return self._status

    def accept(self, frame: PulledFrame) -> None:
        if frame.sha256 in self._seen:
            return
        self._status.uploading = 1
        self._status.bytes_total_current = frame.size
        try:
            self._upload(self.stack_id, self.member, frame)
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            detail = str(getattr(exc, "detail", exc))
            self._status.uploading = 0
            self._status.failed += 1
            self._status.last_error = detail
            if status in _RETRY or status is None and _retryable_text(detail):
                retry = 60.0 if status == 507 else None
                header = getattr(exc, "headers", None) or {}
                if header.get("Retry-After"):
                    try:
                        retry = float(header["Retry-After"])
                    except (TypeError, ValueError):
                        pass
                raise SinkRetryable(detail, retry_after_s=retry) from exc
            raise SinkRejected(detail) from exc
        self._seen.add(frame.sha256)
        self._status.uploading = 0
        self._status.uploaded += 1
        self._status.bytes_sent_current = frame.size
        self._status.last_ok_at = time.time()
        self._status.last_error = None


# Two lights register at once, matching the async ingest workers. The pull thread only queues.
_INGEST_WORKERS = 2


class HostIngest:
    """The sink the host's ASIAIR pull uses. Frames go straight into the open party's stack.

    With no party open, each distinct frame is held once. That does not raise, so the
    pull is still counted. Opening a party drains the held frames into the stack.
    The pull thread queues a frame and returns. Ingest runs on a worker, so the next
    file can be pulled while this one is still being registered.
    """

    def __init__(self, state) -> None:
        self._state = state
        self._inner: LocalIngest | None = None
        self._status = SinkStatus()
        self._waiting: dict[str, PulledFrame] = {}
        self._queue: list[PulledFrame] = []
        self._workers = 0
        self._drain_lock = threading.Lock()

    def start(self) -> None:
        return None

    def stop(self) -> None:
        if self._inner is not None:
            self._inner.stop()

    def status(self) -> SinkStatus:
        with self._drain_lock:
            self._enqueue_waiting_locked()
            self._ensure_workers_locked()
            queued = len(self._waiting) + len(self._queue)
        base = self._inner.status() if self._inner is not None else self._status
        error = self._status.last_error if queued else base.last_error
        return replace(base, queued=queued, last_error=error)

    def accept(self, frame: PulledFrame) -> None:
        """Queue one pulled frame and return. The next pull does not wait for ingest."""
        owned = self._own(frame)
        with self._drain_lock:
            self._enqueue_waiting_locked()
            if self._bind() is None:
                self._waiting[owned.sha256] = owned
                self._status.last_error = "Open a party so frames can be stacked."
                self._status.queued = len(self._waiting) + len(self._queue)
                return
            self._queue.append(owned)
            self._ensure_workers_locked()

    def _hold(self, frame: PulledFrame) -> None:
        if frame.sha256 in self._waiting:
            return
        party_root = getattr(self._state, "data_dir", None)
        folder = (party_root or frame.local_path.parent) / "spool" / "held"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"{frame.sha256}.fits"
        if not dest.exists():
            shutil.copyfile(frame.local_path, dest)
        self._waiting[frame.sha256] = PulledFrame(
            local_path=dest,
            name=frame.name,
            size=frame.size,
            sha256=frame.sha256,
            frame_type=frame.frame_type,
            remote_key=frame.remote_key,
            mtime=frame.mtime,
            rig=frame.rig,
        )

    def _drain(self) -> None:
        """Move held frames onto the worker queue. The lock keeps two polls from queueing the same frame."""
        with self._drain_lock:
            self._enqueue_waiting_locked()
            self._ensure_workers_locked()

    def _enqueue_waiting_locked(self) -> None:
        if self._bind() is None or not self._waiting:
            return
        for held in list(self._waiting.values()):
            self._queue.append(held)
        self._waiting.clear()

    def _ensure_workers_locked(self) -> None:
        while self._workers < _INGEST_WORKERS and (self._queue or (self._waiting and self._bind() is not None)):
            self._workers += 1
            threading.Thread(target=self._worker, daemon=True, name="host-ingest").start()

    def _worker(self) -> None:
        while True:
            with self._drain_lock:
                self._enqueue_waiting_locked()
                if not self._queue:
                    self._workers -= 1
                    return
                frame = self._queue.pop(0)
            self._ingest_queued(frame)

    def _ingest_queued(self, frame: PulledFrame) -> None:
        inner = self._bind()
        if inner is None:
            with self._drain_lock:
                self._waiting[frame.sha256] = frame
                self._status.last_error = "Open a party so frames can be stacked."
            return
        try:
            inner.accept(frame)
        except Exception:
            self._status = inner.status()
            self._remember_subs()
            return
        self._status = inner.status()
        self._status.last_error = None
        self._remember_subs()
        frame.local_path.unlink(missing_ok=True)

    def _own(self, frame: PulledFrame) -> PulledFrame:
        """Take the file before the pull deletes its spool. A rename on the same disk is the fast path."""
        root = getattr(self._state, "data_dir", None) or frame.local_path.parent
        folder = Path(root) / "spool" / "queued"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"{frame.sha256}.fits"
        src = frame.local_path
        if src.resolve() != dest.resolve():
            if not dest.exists():
                try:
                    os.replace(src, dest)
                except OSError:
                    shutil.copyfile(src, dest)
                    src.unlink(missing_ok=True)
            else:
                src.unlink(missing_ok=True)
        return replace(frame, local_path=dest)

    def _remember_subs(self) -> None:
        party = getattr(self._state, "party", None)
        if isinstance(party, dict) and party.get("stack_id"):
            party["subs"] = stack_accepted(str(party["stack_id"]))

    def _bind(self) -> LocalIngest | None:
        party = getattr(self._state, "party", None)
        if not isinstance(party, dict) or party.get("status") == "closed":
            return None
        stack_id = party.get("stack_id")
        if not stack_id:
            return None
        if self._inner is not None and self._inner.stack_id == stack_id:
            return self._inner
        self._inner = LocalIngest(str(stack_id), _host_member())
        self._inner.start()
        return self._inner


_guest_frames = 0


def note_guest_frame(who: dict) -> None:
    """Count a frame a guest uploaded. The host's own pull is not a guest frame."""
    global _guest_frames
    if os.environ.get("HOST_MODE") != "1":
        return
    if str(who.get("id") or "") == str(_host_member().get("id")):
        return
    _guest_frames += 1


def guest_frame_count() -> int:
    return _guest_frames


def stack_accepted(stack_id: str) -> int:
    """Lights the engine has accepted for this stack. Survives a host restart."""
    try:
        from app.engine.session import StackSession
        from app.engine_routes import stacks_root

        root = stacks_root() / stack_id
        if not (root / "manifest.json").is_file():
            return 0
        counts = StackSession(root).status().get("counts") or {}
        return int(counts.get("accepted") or 0)
    except Exception:
        return 0


def _host_member() -> dict:
    try:
        from sqlalchemy import select

        from app.db import session
        from app.models import User

        db = session()
        try:
            host = db.scalar(select(User).where(User.email == "host@localhost"))
            if host is None:
                return {"id": "1", "name": "Host"}
            return {"id": str(host.id), "name": host.display_name or "Host"}
        finally:
            db.close()
    except Exception:
        return {"id": "1", "name": "Host"}


def _retryable_text(detail: str) -> bool:
    text = detail.lower()
    return "disk is full" in text or "try again" in text


def _engine_upload(stack_id: str, member: dict, frame: PulledFrame) -> None:
    """Record one pulled frame on this call. Does not touch ASYNC_INGEST."""
    from fastapi import HTTPException, UploadFile

    import app.engine_routes as routes

    with open(frame.local_path, "rb") as handle:
        head = handle.read(80)
        handle.seek(0)
        routes._host_guards(frame.name, frame.size, str(member.get("id") or ""), head, count_rate=False)
        result = routes._ingest_sync(
            stack_id,
            file=UploadFile(file=handle, filename=frame.name),
            rig=frame.rig or "default",
            rig_id=None,
            who=member,
            upload_id=frame.sha256,
        )
    if isinstance(result, HTTPException):
        raise result
    status = getattr(result, "status_code", None)
    if status is not None and status >= 400:
        raise HTTPException(status_code=status, detail="The frame was not added to the stack.")
