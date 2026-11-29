"""Clocks for the tunnel supervisor.

Tests pass a clock whose ``sleep`` records the backoff and returns without
waiting. ``stop_tunnel`` sets the cancel event so a sleep ends early.
"""

from __future__ import annotations

import threading
import time


class RealClock:
    """Monotonic clock. ``sleep`` returns early when ``cancel`` is set."""

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float, cancel: threading.Event | None = None) -> None:
        if seconds <= 0:
            return
        if cancel is None:
            time.sleep(seconds)
            return
        end = time.monotonic() + seconds
        while not cancel.is_set():
            left = end - time.monotonic()
            if left <= 0:
                return
            cancel.wait(min(left, 0.05))
