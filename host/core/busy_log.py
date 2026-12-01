"""One line for each 503, naming why. No traceback.

The same reason is not repeated more than once a second, so a burst does not
flood the log. The line still says which path refused the request.
"""

from __future__ import annotations

import logging
import time

_log = logging.getLogger("starparty.host")
_last: dict[str, float] = {}


def log_busy(reason: str, path: str = "") -> None:
    try:
        key = f"{path}|{reason}"
        now = time.monotonic()
        if now - _last.get(key, 0.0) < 1.0:
            return
        _last[key] = now
        if path:
            _log.info("503 %s (%s)", path, reason)
        else:
            _log.info("503 (%s)", reason)
    except Exception:
        return
