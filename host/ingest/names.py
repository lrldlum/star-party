"""FITS and XISF light names for the local folder watcher."""

from __future__ import annotations

import re
from pathlib import Path

INGEST_EXT = re.compile(r"\.(fit|fits|fts|xisf)$", re.IGNORECASE)
SKIP_PREFIX = re.compile(r"^(dark|flat|bias|preview|stacked|stack_|dso_stacked|master|darkflat|flatdark)", re.IGNORECASE)
SKIP_SEGMENTS = {
    "dark", "darks", "flat", "flats", "bias", "biases", "preview", "previews",
    "master", "masters", "stack", "stacked", "darkflat", "darkflats", "flatdark", "flatdarks",
}


def is_ingest_name(name: str) -> bool:
    return bool(name) and not name.startswith(".") and INGEST_EXT.search(name) is not None


def is_xisf_name(name: str) -> bool:
    return bool(name) and name.lower().endswith(".xisf")


def is_light_ingest_path(path: str) -> bool:
    parts = [part for part in path.replace("\\", "/").split("/") if part]
    name = parts[-1] if parts else ""
    if not is_ingest_name(name) or SKIP_PREFIX.match(name):
        return False
    return not any(part.lower() in SKIP_SEGMENTS for part in parts[:-1])


def iter_lights(folder: Path):
    if not folder.is_dir():
        return
    root = folder.resolve()
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        try:
            rel = path.resolve().relative_to(root).as_posix()
        except ValueError:
            continue
        if is_light_ingest_path(rel):
            yield path, rel
