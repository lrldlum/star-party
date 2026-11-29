"""Adaptive read size. Port of mobile/src/asiair/readTuner.ts.

Starts at 1 MiB and steps down after a timeout so a slow link still moves bytes.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ReadLevel:
    chunk: int
    window: int


class ReadTuner:
    def __init__(self, max_chunk: int, window: int = 4, up_after_bytes: int = 8 * 1024 * 1024) -> None:
        top = ReadLevel(chunk=min(1 << 20, max_chunk), window=max(1, window))
        all_levels = [
            top,
            ReadLevel(chunk=256 * 1024, window=2),
            ReadLevel(chunk=64 * 1024, window=1),
        ]
        self.levels = [
            level
            for index, level in enumerate(all_levels)
            if index == 0 or (level.chunk * level.window < top.chunk * top.window and level.chunk <= max_chunk)
        ]
        self.i = 0
        self._ok_bytes = 0
        self._up_after = up_after_bytes

    @property
    def level(self) -> ReadLevel:
        return self.levels[self.i]

    def label(self, level: ReadLevel | None = None) -> str:
        chosen = self.level if level is None else level
        return f"{round(chosen.chunk / 1024)}KBx{chosen.window}"

    def step_down(self) -> bool:
        self._ok_bytes = 0
        if self.i >= len(self.levels) - 1:
            return False
        self.i += 1
        return True

    def on_success(self, nbytes: int) -> bool:
        if self.i == 0:
            return False
        self._ok_bytes += nbytes
        if self._ok_bytes < self._up_after:
            return False
        self._ok_bytes = 0
        self.i -= 1
        return True
