"""Let Windows collect these tests. host.platform imports fcntl at load time."""

from __future__ import annotations

import sys


def _install_fcntl() -> None:
    if "fcntl" in sys.modules:
        return
    try:
        import fcntl  # noqa: F401
    except ModuleNotFoundError:
        import os
        import types

        module = types.ModuleType("fcntl")
        module.LOCK_SH = 1
        module.LOCK_EX = 2
        module.LOCK_NB = 4
        module.LOCK_UN = 8

        def flock(fd: int, operation: int) -> None:
            try:
                import msvcrt
            except ModuleNotFoundError:
                return
            os.lseek(fd, 0, os.SEEK_SET)
            if operation & module.LOCK_UN:
                try:
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
                return
            mode = msvcrt.LK_NBLCK if operation & module.LOCK_NB else msvcrt.LK_LOCK
            msvcrt.locking(fd, mode, 1)

        module.flock = flock
        module.lockf = flock
        sys.modules["fcntl"] = module


_install_fcntl()
