"""Append-only sha256 sent-store (DESIGN.md 3.8).

A digest is written only after the host's `complete` call returned 2xx, then
fsync'd. The file is loaded into a set once, at start.
"""

from __future__ import annotations

import os
from pathlib import Path


class SentStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._items: set[str] = set()
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        text = self.path.read_text(encoding="utf-8")
        for line in text.splitlines():
            digest = line.strip().lower()
            if len(digest) == 64 and all(ch in "0123456789abcdef" for ch in digest):
                self._items.add(digest)

    def __contains__(self, sha256: str) -> bool:
        return sha256.lower() in self._items

    def __len__(self) -> int:
        return len(self._items)

    def digests(self) -> set[str]:
        return set(self._items)

    def add(self, sha256: str) -> None:
        """Append one digest and fsync. Caller must already have a 2xx complete."""
        digest = sha256.lower()
        if digest in self._items:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write(digest + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._items.add(digest)
