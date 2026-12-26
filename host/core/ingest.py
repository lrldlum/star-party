"""In-process FrameSink. Hands a PulledFrame to the same path as upload_sub."""

from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import shutil
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Optional

from host.core.local_paths import local_error, local_path
from host.contracts.types import PulledFrame, SinkRejected, SinkRetryable, SinkStatus
from host.preupload_gate import PreuploadGate

log = logging.getLogger("stacktogether.host")

_RETRY = {429, 500, 502, 503, 507}
_LIGHT_EXTS = (".fits", ".fit", ".fts", ".xisf", ".tiff", ".tif")


def _light_magic(blob: bytes) -> bool:
    return (
        blob.startswith(b"SIMPLE")
        or blob.startswith(b"XISF0100")
        or blob[:4] in (b"II*\x00", b"MM\x00*")
    )


def _spooled_name(sha: str, remote_key: str, name: str) -> str:
    """`<sha>__<origin>.fits`. Slashes become ~ so a lost sidecar can still name the light."""
    raw = (remote_key or name or "frame.fits").replace("\\", "/")
    safe = raw.replace("/", "~").replace("__", "_")
    safe = "".join(ch if ch.isalnum() or ch in "._~-" else "_" for ch in safe)
    if not safe.lower().endswith(_LIGHT_EXTS):
        safe += ".fits"
    if len(safe) > 160:
        safe = safe[-160:]
    return f"{sha}__{safe}"


def _filename_sha(filename: str) -> str | None:
    """The sha carried in `<sha>__origin.fits` or in a legacy `<sha>.fits` name."""
    named, _origin = _origin_from_spool_name(filename)
    if named:
        return named
    stem = Path(filename).stem
    if len(stem) == 64 and all(ch in "0123456789abcdef" for ch in stem):
        return stem
    return None


def _origin_from_spool_name(filename: str) -> tuple[str | None, str]:
    ext = ""
    stem = filename
    for candidate in _LIGHT_EXTS:
        if filename.lower().endswith(candidate):
            ext = filename[-len(candidate):]
            stem = filename[: -len(candidate)]
            break
    if "__" not in stem:
        return None, filename
    sha, encoded = stem.split("__", 1)
    if len(sha) == 64 and all(ch in "0123456789abcdef" for ch in sha):
        return sha, encoded.replace("~", "/") + ext
    return None, filename


def _temporary_capacity(exc: BaseException) -> bool:
    """A full file table or a full disk. The spool file stays until the frame stacks."""
    if isinstance(exc, OSError) and getattr(exc, "errno", None) in {errno.EMFILE, errno.ENFILE, errno.ENOSPC}:
        return True
    text = str(exc).lower()
    return (
        "too many open files" in text
        or "no space left" in text
        or "disk is full" in text
        or "unable to open database file" in text
        or "database is locked" in text
        or "database is busy" in text
    )


def _shutdown_error(exc: BaseException) -> bool:
    """An executor or interpreter that is already closing is not a bad frame."""
    text = str(exc).lower()
    if "cannot schedule new futures" in text or "interpreter shutdown" in text:
        return True
    return "executor" in text and ("shutdown" in text or "closed" in text)


class LocalIngest:
    def __init__(self, stack_id: str, member: dict, upload=None) -> None:
        self.stack_id = stack_id
        self.member = member
        self._upload = upload or _engine_upload
        self._status = SinkStatus()
        self._seen: set[str] = set()
        self._busy: set[str] = set()
        self._gate = threading.Lock()
        self._running = False

    def start(self) -> None:
        self._running = True

    def stop(self) -> None:
        self._running = False

    def status(self) -> SinkStatus:
        return self._status

    def accept(self, frame: PulledFrame) -> bool:
        """Register one frame. A second caller for the same sha is a no-op and returns False."""
        with self._gate:
            if frame.sha256 in self._seen or frame.sha256 in self._busy:
                return False
            self._busy.add(frame.sha256)
        self._status.uploading = 1
        self._status.bytes_total_current = frame.size
        try:
            self._upload(self.stack_id, self.member, frame)
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            detail = local_error(exc, frame.local_path) if isinstance(exc, OSError) else str(getattr(exc, "detail", exc))
            self._status.uploading = 0
            self._status.failed += 1
            self._status.last_error = detail
            with self._gate:
                self._busy.discard(frame.sha256)
            if isinstance(exc, OSError):
                raise SinkRetryable(detail, retry_after_s=2.0) from exc
            if _shutdown_error(exc) or status in _RETRY or status is None and _retryable_text(detail):
                retry = 60.0 if status == 507 else None
                header = getattr(exc, "headers", None) or {}
                if header.get("Retry-After"):
                    try:
                        retry = float(header["Retry-After"])
                    except (TypeError, ValueError):
                        pass
                raise SinkRetryable(detail, retry_after_s=retry) from exc
            raise SinkRejected(detail) from exc
        with self._gate:
            self._busy.discard(frame.sha256)
            self._seen.add(frame.sha256)
        self._status.uploading = 0
        self._status.uploaded += 1
        self._status.bytes_sent_current = frame.size
        self._status.last_ok_at = time.time()
        self._status.last_error = None
        self._status.paused_reason = None
        return True


# Shown on the Live page while pulled frames sit in the spool with no selected feed.
FEED_HOLD_NOTICE = "Frames are waiting in the spool. No open party has the ASIAIR feed."

# Two lights register at once, matching the async ingest workers. The pull thread only queues.
_INGEST_WORKERS = 2
# Keep retrying a 503/507 for at least half an hour. Five tries at Retry-After 60 s was only about 5 min.
_INGEST_GIVE_UP_S = 30 * 60
# Recheck a disk-full hold even if nobody polls the host page.
_PAUSE_RECHECK_S = 1.0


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
        cfg = getattr(state, "config", None) or {}
        self.preupload = PreuploadGate.from_config(cfg if isinstance(cfg, dict) else {})
        self._skipped: dict[str, PulledFrame] = {}
        self._force: set[str] = set()
        self._waiting: dict[str, PulledFrame] = {}
        self._queue: list[PulledFrame] = []
        self._deferred: list[tuple[float, PulledFrame]] = []
        self._attempts: dict[str, int] = {}
        self._first_failure: dict[str, float] = {}
        self._workers = 0
        self._threads: list[threading.Thread] = []
        self._stopping = False
        self._started = False
        self._recovered = 0
        self._recovered_at: float | None = None
        self._wake = threading.Condition()

    def _drop_spool(self, frame: PulledFrame) -> None:
        frame.local_path.unlink(missing_ok=True)
        frame.local_path.with_name(frame.local_path.name + ".json").unlink(missing_ok=True)
        frame.local_path.with_suffix(".json").unlink(missing_ok=True)

    def start(self) -> None:
        """Register anything a crash left in the spool. Does not need the ASIAIR connected."""
        with self._wake:
            if self._started:
                return
            self._started = True
        self._recover()

    def stop(self) -> None:
        """Quit leaves the spool on disk. The next start registers those frames once."""
        if self._inner is not None:
            self._inner.stop()

    def shutdown(self, timeout: float = 2.0) -> None:
        """Stop waiting workers. An in-flight register is left on disk for the next start."""
        with self._wake:
            self._stopping = True
            self._wake.notify_all()
        deadline = time.monotonic() + max(0.0, timeout)
        for thread in list(self._threads):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            thread.join(remaining)

    def status(self) -> SinkStatus:
        with self._wake:
            self._enqueue_waiting_locked()
            self._ensure_workers_locked()
            queued = len(self._waiting) + len(self._queue) + len(self._deferred)
            held = self._disk_full_paused()
            if not held:
                self._wake.notify_all()
        base = self._inner.status() if self._inner is not None else self._status
        error = self._status.last_error if queued else base.last_error
        paused = "disk_full" if held else (self._status.paused_reason or base.paused_reason)
        skipped = self.preupload.status()
        last = skipped.get("last_reason") or error
        return replace(base, queued=queued, last_error=last, paused_reason=paused)

    def set_preupload_gate(self, enabled: bool) -> None:
        self.preupload.set_enabled(enabled)

    def force_skipped(self, sha256: str | None = None) -> int:
        """Re-queue skipped lights. Never writes or deletes the ASIAIR source."""
        n = 0
        with self._wake:
            rows = list(self._skipped.items())
            for digest, frame in rows:
                if sha256 and digest != sha256:
                    continue
                if not Path(frame.local_path).is_file():
                    continue
                self._force.add(digest)
                self.preupload.allow_force(digest)
                self._skipped.pop(digest, None)
                self._queue.append(frame)
                n += 1
            if n:
                self._wake.notify_all()
                self._ensure_workers_locked()
        return n

    def _preupload_blocks(self, frame: PulledFrame) -> bool:
        """True when this light must stay off the stack. Source files are only read."""
        if frame.sha256 in self._skipped:
            return True
        force = frame.sha256 in self._force
        if force:
            self._force.discard(frame.sha256)
        decision = self.preupload.evaluate_path(
            frame.local_path,
            frame_type=frame.frame_type or "light",
            rig=frame.rig or "default",
            sha256=frame.sha256,
            name=frame.name,
            force=force,
        )
        if decision.accept:
            return False
        self._skipped[frame.sha256] = frame
        self._status.last_error = decision.skip_message
        log.info("pre-upload skip %s: %s", frame.name, decision.skip_message)
        return True

    def accept(self, frame: PulledFrame) -> None:
        """Queue one pulled frame and return. The next pull does not wait for ingest."""
        owned = self._own(frame)
        if self._preupload_blocks(owned):
            return
        with self._wake:
            self._enqueue_waiting_locked()
            if self._bind() is None:
                self._waiting[owned.sha256] = owned
                self._status.last_error = FEED_HOLD_NOTICE
                self._status.queued = len(self._waiting) + len(self._queue) + len(self._deferred)
                self._wake.notify_all()
                return
            self._queue.append(owned)
            self._wake.notify_all()
            self._ensure_workers_locked()

    def _hold(self, frame: PulledFrame) -> None:
        if frame.sha256 in self._waiting:
            return
        party_root = getattr(self._state, "data_dir", None)
        folder = local_path(party_root or frame.local_path.parent) / "spool" / "held"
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
        with self._wake:
            self._enqueue_waiting_locked()
            self._wake.notify_all()
            self._ensure_workers_locked()

    def _enqueue_waiting_locked(self) -> None:
        if self._bind() is None or not self._waiting:
            return
        for held in list(self._waiting.values()):
            self._queue.append(held)
        self._waiting.clear()

    def _ensure_workers_locked(self) -> None:
        if self._stopping:
            return
        pending = self._queue or self._deferred or (self._waiting and self._bind() is not None)
        while self._workers < _INGEST_WORKERS and pending:
            self._workers += 1
            thread = threading.Thread(target=self._worker, daemon=True, name="host-ingest")
            self._threads.append(thread)
            thread.start()
            pending = self._queue or self._deferred or (self._waiting and self._bind() is not None)

    @property
    def recovered(self) -> int:
        return self._recovered

    @property
    def recovered_at(self) -> float | None:
        return self._recovered_at

    def _disk_full_paused(self) -> bool:
        asiair = getattr(self._state, "asiair", None)
        status = getattr(asiair, "status", None)
        if status is None:
            return False
        try:
            return status().paused_reason == "disk_full"
        except Exception:
            return False

    def _next_frame_locked(self) -> PulledFrame | None:
        """The next frame to register. A disk-full pause holds the queue instead of spinning."""
        if self._disk_full_paused():
            return None
        now = time.monotonic()
        for index, (ready, frame) in enumerate(self._deferred):
            if ready <= now:
                self._deferred.pop(index)
                return frame
        if self._queue:
            return self._queue.pop(0)
        return None

    def _wake_timeout_locked(self) -> float | None:
        """How long to sleep until the next deferred frame, or until a disk-full pause is rechecked."""
        if self._disk_full_paused():
            return _PAUSE_RECHECK_S
        if not self._deferred:
            return None
        soonest = min(ready for ready, _frame in self._deferred)
        return max(0.0, soonest - time.monotonic())

    def _recheck_disk_space(self) -> None:
        """While a disk-full pause is held, look at free space. The 30 s walk stays on the monitor."""
        monitor = getattr(self._state, "disk", None)
        recheck = getattr(monitor, "recheck_free", None)
        if not callable(recheck):
            return
        try:
            recheck()
        except Exception:
            return

    def _worker(self) -> None:
        while True:
            with self._wake:
                while True:
                    if self._stopping:
                        self._workers -= 1
                        return
                    self._enqueue_waiting_locked()
                    if self._disk_full_paused():
                        self._wake.release()
                        try:
                            self._recheck_disk_space()
                        finally:
                            self._wake.acquire()
                    frame = self._next_frame_locked()
                    if frame is not None:
                        break
                    if not self._queue and not self._deferred and not self._waiting:
                        self._workers -= 1
                        return
                    self._wake.wait(self._wake_timeout_locked())
            self._ingest_queued(frame)

    def _defer(self, frame: PulledFrame, delay: float) -> None:
        with self._wake:
            self._deferred.append((time.monotonic() + max(0.0, delay), frame))
            self._wake.notify_all()
            self._ensure_workers_locked()

    def _ingest_queued(self, frame: PulledFrame) -> None:
        inner = self._bind()
        if inner is None:
            with self._wake:
                self._waiting[frame.sha256] = frame
                self._status.last_error = FEED_HOLD_NOTICE
                self._wake.notify_all()
            return
        if self._preupload_blocks(frame):
            return
        try:
            owned = inner.accept(frame)
        except SinkRetryable as exc:
            if self._stopping or _shutdown_error(exc):
                return
            self._status = inner.status()
            self._remember_subs()
            now = time.monotonic()
            started = self._first_failure.setdefault(frame.sha256, now)
            attempts = self._attempts.get(frame.sha256, 0) + 1
            self._attempts[frame.sha256] = attempts
            elapsed = now - started
            disk_full = "disk is full" in str(exc).lower() or exc.retry_after_s == 60.0
            if not (disk_full and self._disk_full_paused()) and elapsed >= _INGEST_GIVE_UP_S:
                if disk_full or isinstance(exc.__cause__, OSError) or _temporary_capacity(exc):
                    # Still temporary. Leave the spool file and try again later.
                    delay = exc.retry_after_s if exc.retry_after_s is not None else 30.0
                    self._defer(frame, min(30.0, delay))
                    return
                log.warning(
                    "host ingest gave up on %s after %s tries over %.0f s: %s",
                    frame.name, attempts, elapsed, exc,
                )
                self._attempts.pop(frame.sha256, None)
                self._first_failure.pop(frame.sha256, None)
                self._drop_spool(frame)
                return
            if disk_full and self._disk_full_paused():
                # The disk monitor has paused the pull. Hold this frame until that lifts.
                self._status.paused_reason = "disk_full"
                self._defer(frame, 0.0)
                return
            if disk_full:
                self._status.paused_reason = "disk_full"
            delay = exc.retry_after_s if exc.retry_after_s is not None else min(0.05 * (2 ** (attempts - 1)), 2.0)
            log.warning("host ingest will retry %s (try %s, %.0f s so far): %s", frame.name, attempts, elapsed, exc)
            self._defer(frame, delay)
            return
        except SinkRejected as exc:
            if self._stopping or _shutdown_error(exc):
                return
            log.warning("host ingest rejected %s: %s", frame.name, exc)
            self._status = inner.status()
            self._remember_subs()
            self._drop_spool(frame)
            return
        except Exception as exc:
            if self._stopping or _shutdown_error(exc):
                return
            log.warning("host ingest failed for %s: %s", frame.name, exc)
            self._status.last_error = str(exc)
            self._remember_subs()
            if _temporary_capacity(exc):
                attempts = self._attempts.get(frame.sha256, 0) + 1
                self._attempts[frame.sha256] = attempts
                self._defer(frame, min(30.0, 0.25 * (2 ** min(attempts, 7))))
                return
            self._drop_spool(frame)
            return
        self._status = inner.status()
        self._status.last_error = None
        self._status.paused_reason = None
        self._attempts.pop(frame.sha256, None)
        self._remember_subs()
        with self._wake:
            self._wake.notify_all()
        if owned:
            self._drop_spool(frame)

    def wait_until_uploaded(self, count: int, timeout: float = 60.0) -> bool:
        """Block until this many frames have been registered, or the timeout passes."""
        deadline = time.monotonic() + timeout
        with self._wake:
            while True:
                uploaded = self._inner.status().uploaded if self._inner is not None else self._status.uploaded
                if uploaded >= count:
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._wake.wait(remaining)

    def _spool_dir(self) -> Path:
        root = getattr(self._state, "data_dir", None) or Path(".")
        return local_path(root) / "spool" / "queued"

    def _write_sidecar(self, dest: Path, frame: PulledFrame) -> None:
        payload = {
            "name": frame.name,
            "size": frame.size,
            "sha256": frame.sha256,
            "frame_type": frame.frame_type,
            "remote_key": frame.remote_key,
            "mtime": frame.mtime,
            "rig": frame.rig,
        }
        partial = dest.with_name(dest.name + ".json.partial")
        partial.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(partial, dest.with_name(dest.name + ".json"))

    def _quarantine(self, *paths: Path, reason: str) -> None:
        folder = self._spool_dir().parent / "quarantine"
        folder.mkdir(parents=True, exist_ok=True)
        for path in paths:
            if not path.is_file():
                continue
            log.warning("host ingest quarantined %s: %s", path.name, reason)
            try:
                os.replace(path, folder / path.name)
            except OSError as exc:
                log.warning("host ingest could not quarantine %s: %s", path.name, exc)

    def _light_from_origin(self, origin: str, header: bytes) -> bool:
        """Header, then Light_ (and the other name rules), then an ASIAIR light folder."""
        try:
            from host.asiair.identify import identify
            from host.asiair.names import calibration_kind_of
        except Exception:
            return False
        decision = identify(origin, header)
        if decision.header == "light":
            return True
        if decision.header not in (None, ""):
            return False
        name = Path(origin).name.lower()
        if name.startswith("light"):
            return True
        if calibration_kind_of(origin):
            return False
        parts = [part.lower() for part in origin.replace("\\", "/").split("/")[:-1]]
        return "light" in parts or "lights" in parts

    def _frame_from_file(self, path: Path) -> PulledFrame | None:
        """Rebuild a spool record from the header, the saved original name, or an ASIAIR light folder."""
        try:
            blob = path.read_bytes()
        except OSError:
            return None
        if len(blob) < 8 or not _light_magic(blob):
            return None
        named_sha, origin = _origin_from_spool_name(path.name)
        header = blob[:5760]
        if not self._light_from_origin(origin, header):
            return None
        # The spool name already holds the sha of these bytes. Do not write IMAGETYP
        # into the file: that would change the sha and the same light would stack twice.
        digest = named_sha or hashlib.sha256(blob).hexdigest()
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = time.time()
        display = Path(origin).name or path.name
        return PulledFrame(
            local_path=path,
            name=display,
            size=len(blob),
            sha256=digest,
            frame_type="light",
            remote_key=origin,
            mtime=mtime,
        )

    def _requeue_rebuilt(self, path: Path) -> bool:
        frame = self._frame_from_file(path)
        if frame is None:
            return False
        stamp = frame.mtime if frame.mtime > 0 else time.time()
        self._recovered += 1
        if self._recovered_at is None or stamp > self._recovered_at:
            self._recovered_at = stamp
        self.accept(frame)
        return True

    def _trusted_sha(self, path: Path, sidecar_sha: str) -> str | None:
        """The sha of the bytes on disk, or None when the spool name disagrees with them.

        A sidecar sha is not an identity by itself. `000…0` in the json must not
        become the light's sha when the file is something else.
        """
        try:
            file_sha = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            return None
        name_sha = _filename_sha(path.name)
        if name_sha and name_sha != file_sha:
            return None
        return file_sha if file_sha else sidecar_sha or None

    def _recover(self) -> None:
        """Register spool files a crash or Quit left behind. Each sha is claimed once."""
        folder = self._spool_dir()
        if not folder.is_dir():
            return
        claimed: set[str] = set()
        for sidecar in sorted(folder.glob("*.json")):
            if sidecar.name.endswith(".partial"):
                self._quarantine(sidecar, reason="sidecar was only half written")
                continue
            bare = sidecar.name[:-5] if sidecar.name.endswith(".json") else sidecar.stem
            if bare.lower().endswith(_LIGHT_EXTS):
                fits = folder / bare
            else:
                fits = folder / f"{bare}.fits"
            try:
                meta = json.loads(sidecar.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                if fits.is_file() and self._requeue_rebuilt(fits):
                    sidecar.unlink(missing_ok=True)
                    continue
                self._quarantine(sidecar, fits, reason="sidecar is not valid json")
                continue
            digest = str(meta.get("sha256") or "")
            frame_path = fits if fits.is_file() else (folder / f"{digest}.fits" if digest else fits)
            if frame_path.is_file():
                trusted = self._trusted_sha(frame_path, digest)
                if trusted is None:
                    self._quarantine(sidecar, frame_path, reason="sidecar sha does not match the file")
                    continue
                digest = trusted
            if not digest or not frame_path.is_file():
                sibling = fits if fits.is_file() else None
                if sibling is not None and self._requeue_rebuilt(sibling):
                    sidecar.unlink(missing_ok=True)
                    continue
                self._quarantine(sidecar, frame_path, reason="sidecar has no frame file")
                continue
            claimed.add(digest)
            stamp = float(meta.get("mtime") or 0)
            if stamp <= 0:
                stamp = time.time()
            self._recovered += 1
            if self._recovered_at is None or stamp > self._recovered_at:
                self._recovered_at = stamp
            self.accept(PulledFrame(
                local_path=frame_path,
                name=str(meta.get("name") or frame_path.name),
                size=int(meta.get("size") or frame_path.stat().st_size),
                sha256=digest,
                frame_type=meta.get("frame_type") or "light",
                remote_key=str(meta.get("remote_key") or frame_path.name),
                mtime=float(meta.get("mtime") or 0.0),
                rig=str(meta.get("rig") or "default"),
            ))
        seen_names: set[str] = set()
        for pattern in ("*.fits", "*.fit", "*.fts", "*.xisf", "*.tif", "*.tiff"):
            for fits in sorted(folder.glob(pattern)):
                if fits.name in seen_names:
                    continue
                seen_names.add(fits.name)
                if (
                    fits.stem in claimed
                    or (folder / f"{fits.stem}.json").is_file()
                    or (folder / f"{fits.name}.json").is_file()
                ):
                    continue
                if self._requeue_rebuilt(fits):
                    continue
                self._quarantine(fits, reason="frame has no sidecar")
        for partial in sorted(folder.glob("*.partial")):
            self._quarantine(partial, reason="file was only half written")

    def _own(self, frame: PulledFrame) -> PulledFrame:
        """Take the file before the pull deletes its spool. A rename on the same disk is the fast path."""
        root = getattr(self._state, "data_dir", None) or frame.local_path.parent
        folder = local_path(root) / "spool" / "queued"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / _spooled_name(frame.sha256, frame.remote_key, frame.name)
        src = local_path(frame.local_path)
        owned = replace(frame, local_path=dest)
        # Publish metadata first. A failed write or rename leaves the verified
        # download at its resumable path, including across a process restart.
        self._write_sidecar(dest, owned)
        if src.resolve() != dest.resolve():
            if not dest.exists():
                try:
                    os.replace(src, dest)
                except OSError as exc:
                    if exc.errno != errno.EXDEV and getattr(exc, "winerror", None) != 17:
                        raise
                    partial = dest.with_name(dest.name + ".partial")
                    shutil.copyfile(src, partial)
                    os.replace(partial, dest)
                    src.unlink(missing_ok=True)
            else:
                src.unlink(missing_ok=True)
        self._drop_legacy_sidecar(src, dest)
        return owned

    def _drop_legacy_sidecar(self, src: Path, dest: Path) -> None:
        """An older spool file is `<sha>.fits` plus `<sha>.json`. The new name replaces it.

        Leaving `<sha>.json` behind makes the next start quarantine it.
        """
        suffix = src.suffix.lower()
        if suffix not in {".fits", ".fit", ".fts", ".xisf", ".tif", ".tiff"}:
            return
        stem = src.name[: -len(src.suffix)]
        if len(stem) != 64 or any(ch not in "0123456789abcdef" for ch in stem):
            return
        legacy = src.with_name(stem + ".json")
        current = dest.with_name(dest.name + ".json")
        try:
            if legacy.resolve() == current.resolve() or legacy.parent != dest.parent:
                return
        except OSError:
            return
        legacy.unlink(missing_ok=True)

    def _remember_subs(self) -> None:
        party = getattr(self._state, "party", None)
        if isinstance(party, dict) and party.get("stack_id"):
            party["subs"] = stack_accepted(str(party["stack_id"]))

    def refresh_feed(self) -> None:
        """Re-read the feed now. A party close does not wait for the next frame."""
        self._refresh_feed()

    def _refresh_feed(self) -> None:
        """Re-read which party is open. A close or a new party applies on the next frame, no restart."""
        store = getattr(getattr(self._state, "invites", None), "store", None)
        resolve = getattr(store, "resolve_feed", None)
        if not callable(resolve):
            return
        memory = self._state.party if isinstance(getattr(self._state, "party", None), dict) else None
        try:
            resolved = resolve(memory)
        except Exception:
            return
        from host.core.invite_store import KEEP
        if resolved is KEEP:
            return
        if isinstance(resolved, dict) and not resolved.get("stack_id") and isinstance(memory, dict):
            if memory.get("id") == resolved.get("id") and memory.get("stack_id"):
                resolved = {**resolved, "stack_id": memory.get("stack_id")}
        if _same_party(memory, resolved if isinstance(resolved, dict) else None):
            return
        self._state.party = resolved if isinstance(resolved, dict) else None
        try:
            from host.core.app import _push_import
            _push_import(self._state)
        except Exception:
            return

    def _bind(self) -> LocalIngest | None:
        self._refresh_feed()
        party = getattr(self._state, "party", None)
        if not isinstance(party, dict) or party.get("status") == "closed":
            return None
        stack_id = party.get("stack_id")
        if not stack_id:
            stack_id = _ensure_party_stack(party)
            if stack_id:
                party["stack_id"] = stack_id
                self._state.party = party
        if not stack_id:
            return None
        if self._inner is not None and self._inner.stack_id == stack_id:
            return self._inner
        self._inner = LocalIngest(str(stack_id), _host_member())
        self._inner.start()
        return self._inner


def _ensure_party_stack(party: dict) -> str | None:
    """A live party with no stack yet gets one now, so pulled frames do not sit in the spool."""
    try:
        party_id = int(party.get("id"))
    except (TypeError, ValueError):
        return None
    try:
        from app.db import session
        from app.models import Party
        from app.party_logic import ensure_live_party_stack

        db = session()
        try:
            row = db.get(Party, party_id)
            if row is None:
                return None
            return ensure_live_party_stack(db, row)
        finally:
            db.close()
    except Exception:
        return None


def _same_party(left, right) -> bool:
    if left is None and right is None:
        return True
    if not isinstance(left, dict) or not isinstance(right, dict):
        return False
    return (
        left.get("id") == right.get("id")
        and left.get("status") == right.get("status")
        and left.get("stack_id") == right.get("stack_id")
    )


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

    # Bind host-pulled lights to the active profile rig while preserving the
    # ASIAIR's existing stack-local rig key and calibration directory.
    profile = routes.rig_snapshot_for(member, None)
    who = {**member, "rig_profile": profile} if profile else member
    with open(frame.local_path, "rb") as handle:
        head = handle.read(80)
        handle.seek(0)
        routes._host_guards(frame.name, frame.size, str(member.get("id") or ""), head, count_rate=False)
        result = routes._ingest_sync(
            stack_id,
            file=UploadFile(file=handle, filename=frame.name),
            rig=frame.rig or "default",
            rig_id=None,
            who=who,
            upload_id=frame.sha256,
            content_sha=frame.sha256,
            frame_type=frame.frame_type,
        )
    if isinstance(result, HTTPException):
        raise result
    status = getattr(result, "status_code", None)
    if status is not None and status >= 400:
        raise HTTPException(status_code=status, detail="The frame was not added to the stack.")
