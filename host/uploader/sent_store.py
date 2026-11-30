"""Append-only sent-store (DESIGN.md 3.8, QA F-06).

A line is written only after the host's `complete` returned 2xx, then fsync'd.
The key is host + party id + sha256, so the same frame can go to another party.
A bare sha256 line from an older file is migrated onto the saved session.
The file is loaded into a set once, at start.
"""

from __future__ import annotations

import os
from pathlib import Path


def _host(base_url: str) -> str:
    return (base_url or "").strip().rstrip("/")


def _party(party_id: object) -> str:
    return str(party_id)


def _digest(sha256: str) -> str:
    return (sha256 or "").strip().lower()


def _is_digest(text: str) -> bool:
    return len(text) == 64 and all(ch in "0123456789abcdef" for ch in text)


class SentStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._items: set[tuple[str, str, str]] = set()
        self._legacy: list[str] = []
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        seen_legacy: set[str] = set()
        for raw in self.path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) == 1 and _is_digest(parts[0].lower()):
                digest = parts[0].lower()
                if digest not in seen_legacy:
                    self._legacy.append(digest)
                    seen_legacy.add(digest)
                continue
            if len(parts) == 3 and _is_digest(parts[2].lower()):
                self._items.add((_host(parts[0]), _party(parts[1]), parts[2].lower()))

    def contains(self, base_url: str, party_id: object, sha256: str) -> bool:
        return (_host(base_url), _party(party_id), _digest(sha256)) in self._items

    def __len__(self) -> int:
        return len(self._items)

    def count_for(self, base_url: str, party_id: object) -> int:
        host, party = _host(base_url), _party(party_id)
        return sum(1 for item in self._items if item[0] == host and item[1] == party)

    def add(self, base_url: str, party_id: object, sha256: str) -> None:
        """Append one record and fsync. Caller must already have a 2xx complete."""
        record = (_host(base_url), _party(party_id), _digest(sha256))
        if not _is_digest(record[2]) or record in self._items:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write(f"{record[0]}\t{record[1]}\t{record[2]}\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._items.add(record)

    def migrate_legacy(self, base_url: str, party_id: object) -> None:
        """Attribute bare sha256 lines to this saved party and rewrite the file once."""
        if not self._legacy:
            return
        host, party = _host(base_url), _party(party_id)
        if not host or party == "":
            return
        for digest in self._legacy:
            self._items.add((host, party, digest))
        self._legacy.clear()
        self._rewrite()

    def _rewrite(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        lines = [f"{host}\t{party}\t{digest}\n" for host, party, digest in sorted(self._items)]
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.writelines(lines)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, self.path)
