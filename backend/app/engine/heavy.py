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

# One holder at a time. Waiters are granted by priority (high first) then FIFO, so a calibration waiting behind
# member-master work always runs next (QA 42aad06 B2: a plain Lock is not FIFO and the member-master worker
# re-acquired immediately, starving _fire_calibration for >1000 s).
PRIORITY_HIGH = 10   # calibration / recalibrate / integrate / enhance (user-triggered stack work)
PRIORITY_NORMAL = 5
PRIORITY_LOW = 0     # member-master builds
_gate = threading.Condition()
_held = False
_seq = 0
_waiters: list[dict] = []
_holder: dict = {}
stats = {"deferred": 0, "deferred_s": 0.0, "waited_slot_s": 0.0, "runs": 0, "ran_anyway": 0, "deferred_by_kind": {},
         "last_deferral": None}


def _priority(what: str, key, priority: int | None) -> int:
    if priority is not None:
        return int(priority)
    kind = str(key[0]) if isinstance(key, tuple) and key else (what or "").split(" ")[0]
    blob = f"{kind} {what}".lower()
    if "member" in blob:
        return PRIORITY_LOW
    if any(w in blob for w in ("rebuild", "recalibrat", "calibrat", "enhance", "integrate")):
        return PRIORITY_HIGH
    return PRIORITY_NORMAL


def _wake() -> None:
    """Grant the slot to the highest-priority waiter (FIFO within a priority). Caller holds _gate."""
    global _held
    if _held or not _waiters:
        return
    _waiters.sort(key=lambda t: (-t["prio"], t["seq"]))
    nxt = _waiters.pop(0)
    _held = True
    nxt["event"].set()


def waiting(min_priority: int | None = None) -> int:
    """How many jobs are waiting for the slot (optionally only at or above min_priority)."""
    with _gate:
        if min_priority is None:
            return len(_waiters)
        return sum(1 for t in _waiters if t["prio"] >= min_priority)


class _SlotView:
    """Compatibility for tests that used the old threading.Lock: ``heavy._slot.locked()``."""

    def locked(self) -> bool:
        with _gate:
            return _held


_slot = _SlotView()


def _read(path: str) -> str | None:
    try:
        with open(path) as fh:
            return fh.read()
    except OSError:
        return None


def _int(text: str | None) -> int | None:
    try:
        return int((text or "").strip())
    except ValueError:
        return None


def _stat_reclaimable(text: str | None, keys: tuple) -> int:
    n = 0
    for line in (text or "").splitlines():
        k, _, v = line.partition(" ")
        if k in keys:
            n += _int(v) or 0
    return n


def cgroup_headroom_mb(proc_cgroup: str = "/proc/self/cgroup", root: str = "/sys/fs/cgroup") -> float | None:
    """Free memory under this process's own cgroup limits (MB), or None when no limit applies.

    QA mem-fixes P3-5: the process's cgroup is resolved from /proc/self/cgroup (not assumed to be the namespace
    root), and every ancestor with a limit counts (a systemd slice or a docker parent can hold the cap):
      * v2: ``0::/path`` -> <root>/<path>/memory.max, memory.current, memory.stat (active_file + inactive_file are
        page cache the kernel reclaims before OOM, so they count as free);
      * v1: ``N:...memory...:/path`` -> <root>/memory/<path>/memory.limit_in_bytes, memory.usage_in_bytes,
        memory.stat (total_active_file + total_inactive_file).
    The tightest headroom over the path wins."""
    text = _read(proc_cgroup)
    if not text:
        return None
    best = None
    for line in text.splitlines():
        parts = line.strip().split(":", 2)
        if len(parts) != 3:
            continue
        hid, controllers, path = parts
        if hid == "0" and controllers == "":
            base, v2 = root, True
        elif "memory" in controllers.split(","):
            base, v2 = os.path.join(root, "memory"), False
            if not os.path.isdir(base):
                base = root  # some hosts mount the v1 memory controller at the root
        else:
            continue
        rel = path.strip("/")
        chain = [rel]
        while rel:
            rel = os.path.dirname(rel)
            chain.append(rel)
        for c in chain:
            d = os.path.join(base, c) if c else base
            if v2:
                limit = (_read(os.path.join(d, "memory.max")) or "").strip()
                if not limit or limit == "max":
                    continue
                lim, cur = _int(limit), _int(_read(os.path.join(d, "memory.current")))
                rec = _stat_reclaimable(_read(os.path.join(d, "memory.stat")), ("active_file", "inactive_file"))
            else:
                lim = _int(_read(os.path.join(d, "memory.limit_in_bytes")))
                if lim is None or lim >= (1 << 60):  # v1 "unlimited" is a huge number
                    continue
                cur = _int(_read(os.path.join(d, "memory.usage_in_bytes")))
                rec = _stat_reclaimable(_read(os.path.join(d, "memory.stat")),
                                        ("total_active_file", "total_inactive_file"))
            if lim is None or cur is None:
                continue
            free = (lim - cur + rec) / (1024.0 * 1024.0)
            best = free if best is None else min(best, free)
    return best


def available_mb() -> float:
    """Memory a heavy step can use now (MB): min(host MemAvailable from /proc/meminfo, this process's cgroup
    headroom). inf if neither is known."""
    best = float("inf")
    info = _read("/proc/meminfo")
    if info:
        for line in info.splitlines():
            if line.startswith("MemAvailable:"):
                best = min(best, int(line.split()[1]) / 1024.0)
                break
    cg = cgroup_headroom_mb()
    if cg is not None:
        best = min(best, cg)
    try:
        from host.platform import get_platform
        extra = get_platform().available_memory_bytes()
    except Exception:
        extra = None
    if extra is not None:
        best = min(best, extra / (1024.0 * 1024.0))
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
def slot(what: str = "heavy job", key=None, priority: int | None = None):
    """Hold the process's single heavy-job slot (and wait for memory) around one background job.

    ``key`` names the job across retries (e.g. ("recalibrate", stack, member, rig)): when a light preempts it
    (preempt.Preempted) the first-deferral time is kept, so the retry does not restart the DEFER_MAX_S clock.

    Waiters are granted by priority then FIFO (QA 42aad06 B2). Calibration, recalibration, integrate and enhance
    outrank member-master builds, so a queued member build always yields to a waiting calibration."""
    global _held, _seq
    prio = _priority(what, key, priority)
    ev = threading.Event()
    with _gate:
        ticket = {"prio": prio, "seq": _seq, "event": ev, "what": what}
        _seq += 1
        _waiters.append(ticket)
        _wake()
    t0 = time.monotonic()
    acquired = False
    try:
        while not ev.wait(timeout=POLL_S):
            preempt.check()  # a light came in for this job's stack: give up the wait, the job is retried after it
        acquired = True
        stats["waited_slot_s"] += time.monotonic() - t0
        prev = getattr(_tls, "job", None)
        _tls.job = key
        ok = False
        try:
            _holder.update(what=what, since=time.time(), thread=threading.current_thread().name, priority=prio)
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
            with _gate:
                _held = False
                _wake()
            if ok and key is not None:
                job_done(key)
    except BaseException:
        if not acquired:
            with _gate:
                if ticket in _waiters:
                    _waiters.remove(ticket)
                elif ev.is_set() and _held:
                    _held = False
                    _wake()
        raise


def busy() -> dict:
    return dict(_holder)
