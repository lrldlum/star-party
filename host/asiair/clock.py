"""Clocks the pull loop can sleep on. Tests pass a clock that records the delays."""

from __future__ import annotations

import threading
import time
from typing import Protocol


class Clock(Protocol):
    def now(self) -> float:
        """Seconds, same scale as file mtimes."""

    def sleep(self, seconds: float, stop: threading.Event) -> bool:
        """Wait up to `seconds`. Return True when `stop` is set."""


class RealClock:
    def now(self) -> float:
        return time.time()

    def sleep(self, seconds: float, stop: threading.Event) -> bool:
        if seconds < 0:
            seconds = 0
        return stop.wait(timeout=seconds)
