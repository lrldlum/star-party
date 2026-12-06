"""Disk cap. DESIGN.md section 3.11. Nothing is deleted."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Callable, Optional

_MONITOR = None
_LOCK = threading.Lock()


def dir_size(root: Path) -> int:
    total = 0
    root = Path(root)
    if not root.exists():
        return 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            path = Path(dirpath) / name
            try:
                if path.is_symlink():
                    continue
                total += path.stat().st_size
            except OSError:
                continue
    return total


class DiskMonitor:
    def __init__(
        self,
        data_dir: Path,
        config_getter: Callable[[], dict],
        free_fn: Callable[[Path], int],
        asiair,
        *,
        interval_s: float = 30.0,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.config_getter = config_getter
        self.free_fn = free_fn
        self.asiair = asiair
        self.interval_s = interval_s
        self.clock = clock or time.monotonic
        self._used = 0
        self._used_at = 0.0
        self._paused = False
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def note_write(self, nbytes: int) -> None:
        self._used += max(0, int(nbytes))

    def recheck(self, *, force_scan: bool = False) -> dict:
        """The 30 s tick: reload config, then rescan and pause or resume ingest."""
        hook = getattr(self, "before_recheck", None)
        if hook is not None:
            hook()
        return self.snapshot(force_scan=force_scan)

    def recheck_free(self) -> bool:
        """Free space and the saved config, no directory walk.

        True when ingest is not paused for a full disk. Config is reloaded here so
        raising the cap or lowering min_free_gb lifts a pause without the 30 s walk.
        """
        hook = getattr(self, "before_recheck", None)
        if hook is not None:
            hook()
        cfg = self.config_getter() or {}
        cap_gb = cfg.get("disk_cap_gb")
        try:
            cap_gb_n = float(cap_gb if cap_gb is not None else 0)
        except (TypeError, ValueError):
            cap_gb_n = 0
        min_free_gb = cfg.get("min_free_gb")
        try:
            min_free_n = float(5 if min_free_gb is None else min_free_gb)
        except (TypeError, ValueError):
            min_free_n = 5
        cap_bytes = int(cap_gb_n * (2 ** 30)) if cap_gb_n > 0 else 0
        min_free = int(min_free_n * (2 ** 30))
        try:
            free = int(self.free_fn(self.data_dir))
        except Exception:
            return not self._paused
        full = (cap_bytes > 0 and self._used >= cap_bytes) or free < min_free
        if full and not self._paused:
            self.asiair.pause("disk_full")
            self._paused = True
        elif not full and self._paused:
            self.asiair.resume()
            self._paused = False
        return not self._paused

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="disk-recheck", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2)

    def _loop(self) -> None:
        """Free space every second while paused, and a full rescan on the usual interval.

        The first look is about a second after start, so a disk that is already full
        pauses without a status call. Each full tick recounts even if /status scanned
        a moment ago: that scan must not make this tick reuse a stale size and wait
        another interval. An empty ingest queue does not matter: this loop is not a worker.
        """
        next_full = self.clock() + min(1.0, float(self.interval_s))
        while not self._stop.is_set():
            until_full = next_full - self.clock()
            if self._paused and until_full > 0:
                delay = min(1.0, until_full)
            else:
                delay = max(0.0, until_full)
            if delay > 0 and self._stop.wait(delay):
                return
            try:
                if self.clock() + 1e-6 >= next_full:
                    self.recheck(force_scan=True)
                    next_full = self.clock() + self.interval_s
                elif self._paused:
                    self.recheck_free()
            except Exception:
                continue

    def snapshot(self, *, now: Optional[float] = None, force_scan: bool = False) -> dict:
        moment = self.clock() if now is None else now
        if force_scan or self._used_at == 0.0 or moment - self._used_at >= self.interval_s:
            self._used = dir_size(self.data_dir)
            self._used_at = moment
        cfg = self.config_getter() or {}
        cap_gb = cfg.get("disk_cap_gb")
        try:
            cap_gb_n = float(cap_gb if cap_gb is not None else 0)
        except (TypeError, ValueError):
            cap_gb_n = 0
        min_free_gb = cfg.get("min_free_gb")
        try:
            min_free_n = float(5 if min_free_gb is None else min_free_gb)
        except (TypeError, ValueError):
            min_free_n = 5
        cap_bytes = int(cap_gb_n * (2 ** 30)) if cap_gb_n > 0 else 0
        min_free = int(min_free_n * (2 ** 30))
        free = int(self.free_fn(self.data_dir))
        used = self._used
        over_cap = cap_bytes > 0 and used >= cap_bytes
        low_free = free < min_free
        full = over_cap or low_free
        if full:
            reason = (
                "The host folder has reached its disk cap."
                if over_cap
                else "The disk has less than the reserved free space."
            )
        else:
            reason = None
        if full and not self._paused:
            self.asiair.pause("disk_full")
            self._paused = True
        elif not full and self._paused:
            self.asiair.resume()
            self._paused = False
        return {
            "data_dir": str(self.data_dir),
            "used_bytes": used,
            "cap_bytes": cap_bytes,
            "free_bytes": free,
            "full": full,
            "full_reason": reason,
        }


def install_monitor(monitor: Optional[DiskMonitor]) -> None:
    global _MONITOR
    with _LOCK:
        previous = _MONITOR
        _MONITOR = monitor
    if previous is not None and previous is not monitor:
        previous.stop()
    if monitor is not None:
        monitor.start()


def note_host_write(nbytes: int) -> None:
    monitor = current_monitor()
    if monitor is not None and nbytes:
        monitor.note_write(nbytes)


def current_monitor() -> Optional[DiskMonitor]:
    return _MONITOR


def assert_upload_space() -> None:
    if os.environ.get("HOST_MODE") != "1":
        return
    monitor = current_monitor()
    if monitor is None:
        return
    snap = monitor.snapshot()
    if snap["full"]:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=507,
            detail="The host's disk is full. Ask the host to free space.",
        )
