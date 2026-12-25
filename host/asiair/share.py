"""Read-only share facade: stat, scandir, open_rb. Local folders use the same three calls."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol

from host.asiair.names import CALIBRATION_ROOTS, LIGHT_ROOTS


@dataclass(frozen=True)
class ShareStat:
    size: int
    mtime_ns: int
    is_dir: bool


@dataclass(frozen=True)
class DirEnt:
    name: str
    is_dir: bool
    size: int
    mtime_ns: int
    is_link: bool = False


@dataclass(frozen=True)
class RemoteFile:
    path: str
    name: str
    size: int
    mtime_ns: int


class ReadOnlyShare(Protocol):
    def stat(self, path: str) -> ShareStat:
        """Stat one share-relative path. Raise FileNotFoundError when it is absent."""

    def scandir(self, path: str) -> list[DirEnt]:
        """List one directory. Raise FileNotFoundError when it is absent."""

    def open_rb(self, path: str) -> BinaryIO:
        """Open an existing file for reading. The handle's read(n) honours n."""


def safe_relative(path: str) -> str:
    parts = [part for part in path.replace("\\", "/").split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise FileNotFoundError(path)
    return "/".join(parts)


_SKIP_DESCEND = {"preview", "previews", "stack", "stacked", "master", "masters"}


def walk_files(share: ReadOnlyShare, root: str, max_depth: int = 8) -> list[RemoteFile]:
    """List files under `root`. Derived-product directories are not entered."""
    found: list[RemoteFile] = []
    stack: list[tuple[str, int]] = [(root.strip("/"), 0)]
    while stack:
        here, depth = stack.pop()
        try:
            entries = share.scandir(here)
        except FileNotFoundError:
            continue
        for entry in entries:
            if entry.is_link or not entry.name or entry.name in (".", "..") or entry.name.startswith("."):
                continue
            rel = f"{here}/{entry.name}" if here else entry.name
            if entry.is_dir:
                if depth + 1 <= max_depth and entry.name.lower() not in _SKIP_DESCEND:
                    stack.append((rel, depth + 1))
                continue
            found.append(RemoteFile(path=rel, name=entry.name, size=entry.size, mtime_ns=entry.mtime_ns))
    return found


def list_candidates(share: ReadOnlyShare, roots: list[str] | None = None) -> list[RemoteFile]:
    """Lights roots first (Autorun/Light, Plan/Light, Plan), then calibration siblings."""
    seen: set[str] = set()
    ordered: list[RemoteFile] = []
    roots = list(roots) if roots else list(LIGHT_ROOTS)
    for root in CALIBRATION_ROOTS:
        if root not in roots and not root.startswith("Plan/"):
            # Plan/* is already covered by the Plan walk.
            roots.append(root)
    for root in roots:
        for item in walk_files(share, root):
            if item.path in seen:
                continue
            seen.add(item.path)
            ordered.append(item)
    return ordered


class DirShare:
    """Read-only view of a local directory. Used for folder_fallback and the in-process fake."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _resolve(self, path: str) -> Path:
        rel = safe_relative(path)
        full = self.root if not rel else self.root.joinpath(*rel.split("/"))
        try:
            full.resolve().relative_to(self.root.resolve())
        except ValueError as exc:
            raise FileNotFoundError(path) from exc
        return full

    def stat(self, path: str) -> ShareStat:
        target = self._resolve(path)
        if not target.exists():
            raise FileNotFoundError(path)
        st = target.stat()
        return ShareStat(size=int(st.st_size), mtime_ns=int(st.st_mtime_ns), is_dir=target.is_dir())

    def scandir(self, path: str) -> list[DirEnt]:
        target = self._resolve(path)
        if not target.is_dir():
            raise FileNotFoundError(path)
        out: list[DirEnt] = []
        with os.scandir(target) as it:
            for entry in it:
                if entry.is_symlink():
                    continue
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                out.append(
                    DirEnt(
                        name=entry.name,
                        is_dir=entry.is_dir(follow_symlinks=False),
                        size=int(st.st_size),
                        mtime_ns=int(st.st_mtime_ns),
                    )
                )
        return out

    def open_rb(self, path: str) -> BinaryIO:
        target = self._resolve(path)
        if not target.is_file():
            raise FileNotFoundError(path)
        return target.open("rb")
