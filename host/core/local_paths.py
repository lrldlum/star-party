"""Local filesystem paths for Windows hosts with MAX_PATH still enabled."""

import ntpath
import os
from pathlib import Path


def extended_path(absolute: str) -> str:
    """Convert an absolute drive or UNC path once, before appending children."""
    if absolute.startswith(("\\\\?\\", "\\\\.\\")):
        return absolute
    absolute = ntpath.normpath(absolute)
    if absolute.startswith("\\\\"):
        return "\\\\?\\UNC\\" + absolute[2:]
    return "\\\\?\\" + absolute


def local_error(exc: OSError, fallback: str | Path) -> str:
    path = exc.filename2 or exc.filename or fallback
    return f"Local file error at {path}: {exc.strerror or exc}"


def local_path(path: str | Path) -> Path:
    if os.name != "nt":
        return Path(path)
    return Path(extended_path(os.path.abspath(path)))
