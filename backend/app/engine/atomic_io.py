"""Windows-safe atomic publish and JSON reads.

On Windows ``os.replace(tmp, dst)`` raises ``PermissionError`` ([WinError 5] Access is denied, or 32 sharing
violation) while another thread or process has ``dst`` open for reading, and a reader can hit the same error while
the replace lands. These helpers retry with a short exponential backoff instead of failing the operation.
"""
from __future__ import annotations

import errno
import json
import os
import time
from pathlib import Path

_TRANSIENT_WINERRORS = (5, 32, 33)


def is_transient_os_error(exc: BaseException) -> bool:
    if isinstance(exc, PermissionError):
        return True
    if not isinstance(exc, OSError):
        return False
    if getattr(exc, "winerror", None) in _TRANSIENT_WINERRORS:
        return True
    return exc.errno in (errno.EACCES, errno.EPERM)


def _delays(timeout: float):
    delay = 0.005
    spent = 0.0
    while True:
        yield delay
        spent += delay
        if spent >= timeout:
            return
        delay = min(delay * 2, 0.25)


def atomic_replace(src, dst, *, timeout: float = 2.5) -> None:
    """os.replace(src, dst), retrying transient Windows sharing errors for up to ``timeout`` seconds."""
    src, dst = os.fspath(src), os.fspath(dst)
    for delay in _delays(timeout):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            if not is_transient_os_error(exc):
                raise
            time.sleep(delay)
    os.replace(src, dst)


def read_json_retry(path, *, timeout: float = 1.5, encoding: str = "utf-8"):
    """Read and parse a JSON file, retrying transient sharing errors, a momentary missing file, or a torn read."""
    path = Path(path)
    last: BaseException | None = None
    for delay in list(_delays(timeout)) + [0]:
        try:
            return json.loads(path.read_text(encoding=encoding))
        except (PermissionError, FileNotFoundError, json.JSONDecodeError) as exc:
            last = exc
        except OSError as exc:
            if not is_transient_os_error(exc):
                raise
            last = exc
        if delay:
            time.sleep(delay)
    assert last is not None
    raise last
