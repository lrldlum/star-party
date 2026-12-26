"""Local folder watcher for N.I.N.A., APT, EAGLE/PLAY, Ekos, INDIGO, SharpCap.

Read-only: Star Party never writes, renames, or deletes in the capture folder.
XISF lights are converted into the spool as FITS so the existing engine can stack them.
"""

from __future__ import annotations

import hashlib
import threading
import time
from pathlib import Path

from host.contracts.asiair import AsiairStatus
from host.contracts.types import PulledFrame, SinkRejected, SinkRetryable
from host.core.local_paths import local_error, local_path
from host.ingest.names import is_xisf_name, iter_lights
from host.ingest.xisf_convert import xisf_to_fits


class FolderWatchSource:
    def __init__(self, folder: Path, data_dir: Path, *, interval_s: float = 2.0, device_name: str = "folder") -> None:
        self._folder = local_path(folder)
        self._data_dir = local_path(data_dir)
        self._interval = max(0.2, float(interval_s))
        self._device = device_name
        self._status = AsiairStatus()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._sink = None
        self._seen: set[str] = set()
        self._paused: str | None = None

    def start(self, sink, manual_host: str | None = None) -> None:
        if self._thread is not None and self._thread.is_alive() and not self._stop.is_set():
            return
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        self._sink = sink
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="folder-watch", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)
        self._update(state="idle")

    def status(self) -> AsiairStatus:
        with self._lock:
            return AsiairStatus(**self._status.__dict__)

    def pause(self, reason: str = "user") -> None:
        self._paused = reason
        self._update(paused_reason=reason if reason in {"disk_full", "user"} else "user")

    def resume(self) -> None:
        self._paused = None
        self._update(paused_reason=None)

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def scan_once(self) -> int:
        """Pull any new stable lights. Tests call this without the worker thread."""
        return self._scan()

    def _run(self) -> None:
        self._update(state="searching", address=str(self._folder), share=self._folder.name or str(self._folder))
        while not self._stop.is_set():
            if not self._folder.is_dir():
                self._update(
                    state="error",
                    last_error=f"The {self._device} capture folder is not on this computer.",
                    address=str(self._folder),
                )
            else:
                self._update(state="connected", last_error=None, address=str(self._folder),
                             share=self._folder.name or str(self._folder), via="manual")
                if self._paused is None:
                    try:
                        self._scan()
                    except OSError as exc:
                        self._update(last_error=local_error(exc, self._folder))
            self._stop.wait(self._interval)

    def _scan(self) -> int:
        pulled = 0
        sink = self._sink
        for path, rel in iter_lights(self._folder):
            if self._stop.is_set() or self._paused is not None:
                break
            key = f"{rel}:{path.stat().st_size}:{int(path.stat().st_mtime)}"
            if key in self._seen:
                continue
            if not self._stable(path):
                continue
            try:
                frame = self._spool(path, rel)
            except (OSError, ValueError) as exc:
                self._update(last_error=str(exc) or "Could not read that frame.")
                continue
            if sink is None:
                self._seen.add(key)
                pulled += 1
                continue
            try:
                sink.accept(frame)
            except SinkRetryable as exc:
                self._update(last_error=str(exc))
                break
            except SinkRejected as exc:
                self._seen.add(key)
                self._update(last_error=str(exc), frames_skipped_duplicate=self._status.frames_skipped_duplicate)
                continue
            self._seen.add(key)
            pulled += 1
            self._update(
                frames_pulled=self._status.frames_pulled + 1,
                frames_seen_new=self._status.frames_seen_new + 1,
                last_frame_at=time.time(),
                current_file=None,
            )
        return pulled

    def _stable(self, path: Path) -> bool:
        try:
            first = path.stat()
        except OSError:
            return False
        time.sleep(0.05)
        try:
            second = path.stat()
        except OSError:
            return False
        return first.st_size > 0 and first.st_size == second.st_size and first.st_mtime_ns == second.st_mtime_ns

    def _spool(self, path: Path, rel: str) -> PulledFrame:
        spool_dir = self._data_dir / "spool" / "folder"
        spool_dir.mkdir(parents=True, exist_ok=True)
        dest = spool_dir / (path.stem + ".fits" if is_xisf_name(path.name) else path.name)
        if is_xisf_name(path.name):
            xisf_to_fits(path, dest)
        else:
            dest.write_bytes(path.read_bytes())
        digest = hashlib.sha256(dest.read_bytes()).hexdigest()
        self._update(current_file=path.name, current_bytes=dest.stat().st_size, current_total=dest.stat().st_size)
        return PulledFrame(
            local_path=dest,
            name=path.name,
            size=dest.stat().st_size,
            sha256=digest,
            frame_type="light",
            remote_key=f"{self._folder.name}/{rel}",
            mtime=path.stat().st_mtime,
        )

    def _update(self, **fields) -> None:
        with self._lock:
            for key, value in fields.items():
                setattr(self._status, key, value)
