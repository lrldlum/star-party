"""One heavy background job at a time per process, and none while memory is short (QA 44e5528 P3-6).

Master rebuilds, late recalibration, the full-resolution restack and the full-size AI Enhance each take hundreds of MB
to GB at 26 MP. Several stacks (or the same stack's integrate + recalibrate threads waiting on each other's lock) used
to run them side by side in one api, and two QA apis were OOM-killed while the box froze. Background work now takes
``slot()`` (process-wide, one holder) right before its stack lock, and ``slot()`` / ``wait_memory()`` defer while the
available memory (host MemAvailable and, inside a container, the cgroup's limit minus its unreclaimable use) is below
HEAVY_MIN_AVAIL_MB (1536). Lights never take the slot: they are not delayed by it, and a waiting light still preempts
the slot holder (preempt.check()), which then gives the slot back. Deferral is bounded (HEAVY_DEFER_MAX_S, 300 s): the
work then runs anyway rather than never.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import contextmanager

from . import preempt

log = logging.getLogger("stacktogether.engine")

MIN_AVAIL_MB = float(os.environ.get("HEAVY_MIN_AVAIL_MB", "1536"))
DEFER_MAX_S = float(os.environ.get("HEAVY_DEFER_MAX_S", "300"))
POLL_S = 0.2

_slot = threading.Lock()
_holder: dict = {}
stats = {"deferred": 0, "deferred_s": 0.0, "waited_slot_s": 0.0, "runs": 0}


def _read(path: str) -> str | None:
    try:
        with open(path) as fh:
            return fh.read()
    except OSError:
        return None


def available_mb() -> float:
    """Memory a heavy step can use now (MB): min(host MemAvailable, cgroup v2 headroom). inf if unknown."""
    best = float("inf")
    info = _read("/proc/meminfo")
    if info:
        for line in info.splitlines():
            if line.startswith("MemAvailable:"):
                best = min(best, int(line.split()[1]) / 1024.0)
                break
    limit = (_read("/sys/fs/cgroup/memory.max") or "").strip()
    if limit and limit != "max":
        try:
            cur = int((_read("/sys/fs/cgroup/memory.current") or "0").strip())
            reclaimable = 0
            for line in (_read("/sys/fs/cgroup/memory.stat") or "").splitlines():
                k, _, v = line.partition(" ")
                if k in ("inactive_file", "active_file"):
                    reclaimable += int(v)  # page cache (memory maps, read files) the kernel drops before OOM
            best = min(best, (int(limit) - cur + reclaimable) / (1024.0 * 1024.0))
        except ValueError:
            pass
    return best


_first_wait: dict = {}  # job key -> monotonic time memory was first found short for it (survives preemption)
_tls = threading.local()


def _job_key(key):
    return key if key is not None else getattr(_tls, "job", None)


def wait_memory(what: str = "heavy step", key=None) -> float:
    """Defer while available memory < MIN_AVAIL_MB. A waiting light preempts the wait.

    The DEFER_MAX_S limit is absolute per job (QA mem-fixes P3-1): ``key`` (default: the job key of the enclosing
    ``slot()``) keeps the time memory was first found short across preempted retries, so lights arriving more often
    than DEFER_MAX_S can no longer postpone a master rebuild or recalibration indefinitely. Returns the seconds
    waited in this call."""
    if MIN_AVAIL_MB <= 0:
        return 0.0
    key = _job_key(key)
    t0 = time.monotonic()
    logged = False
    while True:
        avail = available_mb()
        if avail >= MIN_AVAIL_MB:
            break
        now = time.monotonic()
        first = _first_wait.setdefault(key, now) if key is not None else t0
        waited = now - first
        if waited >= DEFER_MAX_S:
            log.warning("%s: only %.0f MB available after %.0f s of deferral; running anyway", what, avail, waited)
            stats["ran_anyway"] = stats.get("ran_anyway", 0) + 1
            break
        if not logged:
            log.info("%s deferred: %.0f MB available (< %.0f MB), deferred %.0f s so far (max %.0f s)",
                     what, avail, MIN_AVAIL_MB, waited, DEFER_MAX_S)
            stats["deferred"] += 1
            kinds = stats.setdefault("deferred_by_kind", {})
            kind = what.split(" ")[0]
            kinds[kind] = kinds.get(kind, 0) + 1
            stats["last_deferral"] = {"what": what, "available_mb": round(avail), "at": time.time()}
            logged = True
        preempt.check()
        time.sleep(1.0)
    dt = time.monotonic() - t0
    stats["deferred_s"] += dt if logged else 0.0
    return dt


def job_done(key) -> None:
    """The job finished (or failed for good): its next deferral starts a fresh clock."""
    _first_wait.pop(key, None)


@contextmanager
def slot(what: str = "heavy job", key=None):
    """Hold the process's single heavy-job slot (and wait for memory) around one background job.

    ``key`` names the job across retries (e.g. ("recalibrate", stack, member, rig)): when a light preempts it
    (preempt.Preempted) the first-deferral time is kept, so the retry does not restart the DEFER_MAX_S clock."""
    t0 = time.monotonic()
    while not _slot.acquire(timeout=POLL_S):
        preempt.check()  # a light came in for this job's stack: give up the wait, the job is retried after it
    stats["waited_slot_s"] += time.monotonic() - t0
    prev = getattr(_tls, "job", None)
    _tls.job = key
    ok = False
    try:
        _holder.update(what=what, since=time.time(), thread=threading.current_thread().name)
        stats["runs"] += 1
        wait_memory(what, key)
        yield
        ok = True
    except preempt.Preempted:
        raise  # retried later: keep _first_wait[key]
    except BaseException:
        ok = True  # failed for good: no retry carries the clock
        raise
    finally:
        _tls.job = prev
        _holder.clear()
        _slot.release()
        if ok and key is not None:
            job_done(key)


def busy() -> dict:
    return dict(_holder)
