"""Stream a remote file into the spool in 1 MiB chunks, hashing as it lands.

The remote handle is only ever read. A dropped read keeps the bytes already
in the spool and resumes from that offset when the remote size and mtime match.
"""

from __future__ import annotations

import hashlib
import logging
import os
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("host.asiair")

from host.asiair.errors import SmbLinkError, SmbTimeoutError, Stopped, as_link
from host.asiair.fits import HEADER_PEEK, expected_fits_size, parse_fits_header
from host.asiair.tuner import ReadTuner

MAX_CHUNK = 1 << 20
LINK_RETRIES = 5
PROGRESS_RESET = 1 << 20


@dataclass(frozen=True)
class CopyResult:
    sha256: str
    size: int
    resumed: bool


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(MAX_CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def verify_local_copy(path: Path, source_size: int | None) -> str | None:
    """None when the local copy is whole. Otherwise a plain sentence."""
    name = path.name
    if not path.exists():
        return f"{name} is missing on this computer; re-copying it from the ASIAIR"
    have = path.stat().st_size

    def mb(n: int) -> str:
        return f"{n / 1e6:.1f}"

    if source_size and have != source_size:
        return (
            f"{name} is truncated on this computer ({mb(have)} of {mb(source_size)} MB); "
            "re-copying it from the ASIAIR"
        )
    try:
        with path.open("rb") as handle:
            head = handle.read(HEADER_PEEK)
        if head.startswith(b"XISF0100") or head[:4] in (b"II*\x00", b"MM\x00*"):
            promised = None
        else:
            promised = expected_fits_size(parse_fits_header(head))
    except OSError:
        raise
    except Exception:
        promised = None
    if promised is not None and promised != have:
        return (
            f"{name} is truncated (the FITS header promises {mb(promised)} MB, this computer has {mb(have)} MB); "
            "re-copying it from the ASIAIR"
        )
    return None


def pull_resumable(
    open_remote,
    spool: Path,
    *,
    size: int,
    tuner: ReadTuner | None = None,
    link_retries: int = LINK_RETRIES,
    backoff_s: list[float] | None = None,
    sleep=None,
    on_reconnect=None,
    on_progress=None,
    stop=None,
) -> CopyResult:
    """Copy `size` bytes into `spool`. Resume from the bytes already there.

    `sleep(seconds) -> bool` returns True when the caller should stop.
    `on_reconnect(delay, is_timeout)` runs before that wait (session rebuild).
    """
    tuner = tuner or ReadTuner(MAX_CHUNK)
    backoff = list(backoff_s or [1, 2, 4, 8, 16, 30, 60])
    attempt = 0
    last_fail = -1
    resumed = spool.exists() and spool.stat().st_size > 0
    while True:
        if stop and stop():
            raise Stopped()
        try:
            _copy_once(open_remote, spool, size, tuner, on_progress, stop)
        except Stopped:
            raise
        except SmbLinkError as exc:
            got = spool.stat().st_size if spool.exists() else 0
            if isinstance(exc, SmbTimeoutError):
                # The next try uses a smaller chunk. A 1 MiB read is what stalled at 6 MiB.
                tuner.step_down()
                log.warning("SMB read stalled at %s of %s bytes; resuming with a smaller chunk", got, size)
            if last_fail >= 0 and got - last_fail >= PROGRESS_RESET:
                attempt = 0
            last_fail = got
            if attempt >= link_retries:
                raise SmbLinkError(
                    f"{exc} (gave up after {link_retries} reconnects; will resume from the copied part)"
                ) from exc
            delay = backoff[min(attempt, len(backoff) - 1)]
            if on_reconnect is not None:
                on_reconnect(delay, isinstance(exc, SmbTimeoutError))
            if sleep is not None and sleep(delay):
                raise Stopped()
            attempt += 1
            resumed = True
            continue
        problem = verify_local_copy(spool, size)
        if problem:
            raise SmbLinkError(problem)
        return CopyResult(sha256=sha256_file(spool), size=spool.stat().st_size, resumed=resumed)


def _copy_once(open_remote, spool: Path, size: int, tuner: ReadTuner, on_progress, stop) -> None:
    spool.parent.mkdir(parents=True, exist_ok=True)
    have = spool.stat().st_size if spool.exists() else 0
    if have > size:
        spool.unlink()
        have = 0
    if have and have == size:
        # A previous flush may have failed after all bytes reached the OS.
        with spool.open("r+b") as complete:
            os.fsync(complete.fileno())
        return
    try:
        remote = open_remote()
    except OSError as exc:
        link = as_link(exc)
        if link is None or link is exc:
            raise
        raise link from exc
    mode = "ab" if have else "wb"
    try:
        local = spool.open(mode)
    except Exception:
        closer = getattr(remote, "close", None)
        if closer is not None:
            try:
                closer()
            except Exception:
                pass
        raise
    try:
        if have:
            try:
                position = remote.seek(have)
                if hasattr(remote, "tell"):
                    position = remote.tell()
            except (AttributeError, OSError) as exc:
                raise SmbLinkError("Could not resume the remote read") from exc
            if position is not None and position != have:
                raise SmbLinkError("Remote read resumed at the wrong offset")
        got = have
        while got < size:
            if stop and stop():
                raise Stopped()
            chunk_n = min(tuner.level.chunk, MAX_CHUNK, size - got)
            if chunk_n <= 0:
                break
            try:
                chunk = remote.read(chunk_n)
            except SmbLinkError:
                raise
            except Exception as exc:
                link = as_link(exc)
                if link is not None:
                    raise link from exc
                raise
            if chunk is None:
                raise SmbLinkError("empty read")
            if not chunk:
                break
            if len(chunk) > chunk_n:
                raise SmbLinkError("Remote read exceeded the requested chunk")
            local.write(chunk)
            got += len(chunk)
            tuner.on_success(len(chunk))
            if on_progress is not None:
                on_progress(got, size)
        local.flush()
        os.fsync(local.fileno())
    finally:
        # A dead socket's close() must not replace the link error that tells the
        # puller to resume the bytes already in the spool.
        try:
            local.close()
        finally:
            closer = getattr(remote, "close", None)
            if closer is not None:
                try:
                    closer()
                except Exception:
                    pass
    if not spool.exists() or spool.stat().st_size != size:
        got = spool.stat().st_size if spool.exists() else 0
        raise SmbLinkError(f"copied {got} of {size} bytes; will resume")
