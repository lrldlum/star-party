"""Seen-store at <root>/asiair-seen.json. Written atomically after each decision."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

log = logging.getLogger("host.asiair")


def prefilter_key(share: str, path: str, size: int, mtime_ns: int) -> str:
    return f"{share}/{path}|{size}|{mtime_ns}"


class SeenStore:
    def __init__(self, path: Path, replace) -> None:
        self.path = path
        self._replace = replace
        self.by_key: dict[str, str] = {}
        self.baseline: list[str] = []
        self.hashes: set[str] = set()
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("asiair seen-store unreadable, starting empty: %s", exc)
            return
        by_key = raw.get("by_key") if isinstance(raw, dict) else None
        baseline = raw.get("baseline") if isinstance(raw, dict) else None
        if isinstance(by_key, dict):
            self.by_key = {str(k): str(v) for k, v in by_key.items()}
            self.hashes = {value.lower() for value in self.by_key.values() if _is_sha(value)}
        if isinstance(baseline, list):
            self.baseline = [str(item) for item in baseline]

    def has_prefilter(self, share: str, path: str, size: int, mtime_ns: int) -> bool:
        return prefilter_key(share, path, size, mtime_ns) in self.by_key

    def known_hash(self, digest: str) -> bool:
        return digest.lower() in self.hashes

    def remember(self, share: str, path: str, size: int, mtime_ns: int, digest: str) -> None:
        self.by_key[prefilter_key(share, path, size, mtime_ns)] = digest.lower()
        if _is_sha(digest):
            self.hashes.add(digest.lower())
        self.save()

    def add_baseline(self, remote_key: str) -> None:
        if remote_key not in self.baseline:
            self.baseline.append(remote_key)
            self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"by_key": self.by_key, "baseline": self.baseline}, indent=2, sort_keys=True).encode()
        tmp = self.path.with_name(self.path.name + ".tmp")
        with tmp.open("wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        self._replace(tmp, self.path)


def _is_sha(value: str) -> bool:
    text = value.strip().lower()
    return len(text) == 64 and all(c in "0123456789abcdef" for c in text)
