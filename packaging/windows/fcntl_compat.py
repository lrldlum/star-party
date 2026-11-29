"""Stand-in for the Unix ``fcntl`` module, copied into the venv on Windows.

``backend/app/engine/session.py`` imports ``fcntl`` at load time. The host then
locks through ``Platform.file_lock`` when ``host.platform`` imports. This file
only has to make that import succeed, and implements ``flock`` with ``msvcrt``
if the fcntl fallback is used.
"""

from __future__ import annotations

import os

LOCK_SH = 1
LOCK_EX = 2
LOCK_NB = 4
LOCK_UN = 8


def flock(fd: int, operation: int) -> None:
    import msvcrt
    os.lseek(fd, 0, os.SEEK_SET)
    if operation & LOCK_UN:
        try:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        return
    mode = msvcrt.LK_NBLCK if operation & LOCK_NB else msvcrt.LK_LOCK
    try:
        msvcrt.locking(fd, mode, 1)
    except OSError as exc:
        if operation & LOCK_NB:
            raise BlockingIOError("file is locked") from exc
        raise


def lockf(fd: int, operation: int, length: int = 0, start: int = 0, whence: int = 0) -> None:
    flock(fd, operation)
