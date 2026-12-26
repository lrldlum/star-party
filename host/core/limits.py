"""Host-mode upload limits and the stack concurrency semaphore."""

from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from host.core.disk import assert_upload_space

FITS_MAGIC = b"SIMPLE  ="
XISF_MAGIC = b"XISF0100"
TIFF_MAGICS = (b"II*\x00", b"MM\x00*")
LIGHT_EXTENSIONS = [".fit", ".fits", ".fts", ".xisf", ".tif", ".tiff"]
LIGHT_EXT_HELP = "Use a .fit, .fits, .fts, .xisf, or 16-bit .tif/.tiff file."
LIGHT_MAGIC_HELP = "That file is not a FITS, XISF, or 16-bit TIFF light frame."


def light_magic_ok(head: bytes | None) -> bool:
    blob = bytes(head or b"")
    return blob.startswith(FITS_MAGIC) or blob.startswith(b"SIMPLE") or blob.startswith(XISF_MAGIC) or blob[:4] in TIFF_MAGICS


_RATE_LOCK = threading.Lock()
_MEMBER_LIMIT = 60
_MEMBER_HITS: dict[str, list[float]] = {}
_STACK_SEM: Optional[threading.Semaphore] = None
_STACK_N: Optional[int] = None
_SEM_LOCK = threading.Lock()


def configure_member_rate(per_minute: int) -> None:
    global _MEMBER_LIMIT
    with _RATE_LOCK:
        _MEMBER_LIMIT = max(1, int(per_minute))
        _MEMBER_HITS.clear()


def _set_member_limit(per_minute: int) -> None:
    """Apply a config value without dropping the current window."""
    global _MEMBER_LIMIT
    with _RATE_LOCK:
        _MEMBER_LIMIT = max(1, int(per_minute))


def configured_limits() -> tuple[int, list[str]]:
    """``limits.max_upload_mb``, ``allowed_ext`` and ``member_uploads_per_min`` from the host config."""
    mb = 400
    ext = list(LIGHT_EXTENSIONS)
    from host.core.disk import current_monitor
    monitor = current_monitor()
    if monitor is None:
        return mb, ext
    hook = getattr(monitor, "before_recheck", None)
    if hook is not None:
        hook()
    limits = dict((monitor.config_getter() or {}).get("limits") or {})
    if limits.get("max_upload_mb") is not None:
        mb = max(1, int(limits["max_upload_mb"]))
    if limits.get("allowed_ext"):
        ext = [str(item) for item in limits["allowed_ext"]]
    if limits.get("member_uploads_per_min") is not None:
        _set_member_limit(int(limits["member_uploads_per_min"]))
    return mb, ext


def host_upload_budget() -> Optional[tuple[int, int]]:
    """``(cap_bytes, max_upload_mb)`` while HOST_MODE=1, else None."""
    if os.environ.get("HOST_MODE") != "1":
        return None
    mb, _ext = configured_limits()
    return mb * 1024 * 1024, mb


def content_length_over_cap(header: Optional[str], cap_bytes: int) -> bool:
    if header is None or not str(header).strip():
        return False
    try:
        declared = int(str(header).strip())
    except ValueError:
        return False
    return declared > cap_bytes


def too_large(max_upload_mb: int):
    from fastapi import HTTPException
    return HTTPException(
        status_code=413,
        detail=f"That file is too large. The limit is {max_upload_mb} MiB.",
    )


def _allow(member: str, now: float) -> Optional[float]:
    with _RATE_LOCK:
        window = 60.0
        hits = [stamp for stamp in _MEMBER_HITS.get(member, []) if now - stamp < window]
        if len(hits) >= _MEMBER_LIMIT:
            _MEMBER_HITS[member] = hits
            return max(1.0, window - (now - hits[0]))
        hits.append(now)
        _MEMBER_HITS[member] = hits
        return None


class GuestBuckets:
    """Per invite/device token, plus one global ceiling.

    Tunnel guests all arrive from 127.0.0.1, so a single IP bucket would make
    them share one limit. Each token has its own bucket. The global ceiling
    still caps the sum.
    """

    def __init__(self, per_token: int, global_ceiling: int, window_s: float = 60.0) -> None:
        self.per_token = max(1, int(per_token))
        self.global_ceiling = max(1, int(global_ceiling))
        self.window_s = window_s
        self._hits: dict[str, list[float]] = {}

    def hit(self, token: str, now: Optional[float] = None) -> Optional[float]:
        import time
        moment = time.monotonic() if now is None else now
        self._prune(moment)
        key = token or "anonymous"
        global_hits = [stamp for stamp in self._hits.get("__global__", []) if moment - stamp < self.window_s]
        token_hits = [stamp for stamp in self._hits.get(key, []) if moment - stamp < self.window_s]
        if len(global_hits) >= self.global_ceiling:
            self._hits["__global__"] = global_hits
            return max(1.0, self.window_s - (moment - global_hits[0]))
        if len(token_hits) >= self.per_token:
            self._hits[key] = token_hits
            return max(1.0, self.window_s - (moment - token_hits[0]))
        global_hits.append(moment)
        token_hits.append(moment)
        self._hits["__global__"] = global_hits
        self._hits[key] = token_hits
        return None

    def _prune(self, moment: float) -> None:
        for key, stamps in list(self._hits.items()):
            live = [stamp for stamp in stamps if moment - stamp < self.window_s]
            if live:
                self._hits[key] = live
            else:
                del self._hits[key]
        if len(self._hits) <= 512:
            return
        ranked = sorted(
            (key for key in self._hits if key != "__global__"),
            key=lambda key: self._hits[key][0],
        )
        for key in ranked:
            self._hits.pop(key, None)
            if len(self._hits) <= 512:
                return


def member_rate_retry(member: str, now: Optional[float] = None) -> Optional[float]:
    import time
    return _allow(member or "member", time.monotonic() if now is None else now)


def safe_filename(filename: Optional[str]) -> str:
    """Base name only. Refuse absolute paths and ``..`` segments."""
    from fastapi import HTTPException

    raw = (filename or "").replace("\\", "/")
    if not raw or raw.startswith("/") or (len(raw) > 1 and raw[1] == ":"):
        raise HTTPException(status_code=415, detail="That file name is not allowed.")
    parts = [part for part in raw.split("/") if part not in {"", "."}]
    if not parts or any(part == ".." for part in parts):
        raise HTTPException(status_code=415, detail="That file name is not allowed.")
    return parts[-1]


def confine(root: Path, candidate: Path) -> Path:
    """Resolved path must stay inside ``root``. Symlinks are resolved."""
    root_r = Path(root).resolve()
    dest = Path(candidate).resolve()
    if dest != root_r and root_r not in dest.parents:
        raise ValueError("path escapes the party folder")
    return dest


def enforce_fits_header(head: Optional[bytes]) -> None:
    """Host mode: the first bytes of an upload must be a FITS header."""
    from fastapi import HTTPException

    if os.environ.get("HOST_MODE") != "1":
        return
    if not light_magic_ok(head):
        raise HTTPException(status_code=415, detail=LIGHT_MAGIC_HELP)


def enforce_host_upload(
    filename: Optional[str],
    size: Optional[int],
    member: Optional[str],
    head: Optional[bytes] = None,
    *,
    max_upload_mb: int = 400,
    allowed_ext: Optional[list[str]] = None,
    count_rate: bool = True,
) -> str:
    """Raise HTTPException for a host-mode upload that breaks a limit. Return the safe name."""
    from fastapi import HTTPException

    if os.environ.get("HOST_MODE") != "1":
        return Path(filename or "sub.fits").name
    config_mb, config_ext = configured_limits()
    if max_upload_mb == 400:
        max_upload_mb = config_mb
    if allowed_ext is None:
        allowed_ext = config_ext
    assert_upload_space()
    if count_rate:
        retry = member_rate_retry(member or "member")
        if retry is not None:
            raise HTTPException(
                status_code=429,
                detail="Too many uploads. Wait and try again.",
                headers={"Retry-After": str(int(retry))},
            )
    safe = safe_filename(filename)
    allowed = [ext.lower() for ext in (allowed_ext or list(LIGHT_EXTENSIONS))]
    suffix = Path(safe).suffix.lower()
    if suffix not in allowed:
        raise HTTPException(status_code=415, detail=LIGHT_EXT_HELP)
    if size is not None:
        limit = int(max_upload_mb) * 1024 * 1024
        if size < 1 or size > limit:
            raise HTTPException(
                status_code=413,
                detail=f"That file is too large. The limit is {max_upload_mb} MiB.",
            )
    if head is not None and not light_magic_ok(head):
        raise HTTPException(status_code=415, detail=LIGHT_MAGIC_HELP)
    return safe


def stack_semaphore(slots: int) -> threading.Semaphore:
    global _STACK_SEM, _STACK_N
    slots = max(1, int(slots))
    with _SEM_LOCK:
        if _STACK_SEM is None or _STACK_N != slots:
            _STACK_SEM = threading.Semaphore(slots)
            _STACK_N = slots
        return _STACK_SEM


@contextmanager
def concurrent_stack_slot(slots: int) -> Iterator[None]:
    sem = stack_semaphore(slots)
    sem.acquire()
    try:
        yield
    finally:
        sem.release()


def reset_limits() -> None:
    """Test helper."""
    global _STACK_SEM, _STACK_N, _MEMBER_LIMIT
    with _RATE_LOCK:
        _MEMBER_HITS.clear()
        _MEMBER_LIMIT = 60
    with _SEM_LOCK:
        _STACK_SEM = None
        _STACK_N = None
