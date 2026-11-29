"""Stand-in so ``import fcntl`` works on Windows before the venv copy exists.

``host.platform`` imports ``fcntl`` at load time. Windows CI collects
``host.platform.tests`` as a package, which imports ``host.platform`` before
that directory's conftest can run. ``host/conftest.py`` calls ``install_fcntl``
first. The packaged host still uses ``packaging/windows/fcntl_compat.py``.
"""

from __future__ import annotations

import sys
import types


def install_fcntl() -> None:
    if "fcntl" in sys.modules:
        return
    try:
        import fcntl  # noqa: F401
    except ModuleNotFoundError:
        sys.modules["fcntl"] = _fake_fcntl()


def _fake_fcntl() -> types.ModuleType:
    import os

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
    return module
