"""macOS volume and SMB share discovery for ASIAIR USB drives and local FITS folders.

Star Party never mounts a share from this module. It only lists what macOS has
already mounted under ``/Volumes`` and parses ``mount`` / ``smbutil`` output.
ASIAIR access stays read-only through the existing SMB client or a folder path.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

ASIAIR_MARKERS = (
    "autorun",
    "plan",
    "emmc images",
    "udisk images",
    "images",
    "samba",
)
FITS_EXT = {".fit", ".fits", ".fts"}
SKIP_VOLUMES = {".", "..", "macintosh hd", "recovery", "preboot", "vm", "update", "xarts", "hardware", "iscpreboot"}


def default_volumes_root() -> Path:
    override = os.environ.get("STARPARTY_VOLUMES", "").strip()
    if override:
        return Path(override)
    return Path("/Volumes")


def parse_mount_table(text: str) -> list[dict[str, str]]:
    """Parse ``mount`` output into filesystem rows. SMB mounts are tagged ``smbfs``."""
    rows: list[dict[str, str]] = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if " on " not in line:
            continue
        source, _, rest = line.partition(" on ")
        mount, _, flags = rest.partition(" (")
        fstype = flags.split(",", 1)[0].strip(" )") if flags else ""
        rows.append({
            "source": source.strip(),
            "mount": mount.strip(),
            "fstype": fstype.lower(),
            "smb": "smb" in fstype.lower() or source.strip().startswith("//"),
        })
    return rows


def parse_smbutil_shares(text: str) -> list[str]:
    """Share names from ``smbutil view`` output. Ignores the header and IPC$."""
    names: list[str] = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or line.lower().startswith("share") or line.startswith("-") or "shares listed" in line.lower():
            continue
        name = re.split(r"\s{2,}|\t", line, maxsplit=1)[0].strip()
        if not name or name.endswith("$"):
            continue
        names.append(name)
    return names


def looks_like_asiair_folder(path: Path) -> bool:
    try:
        names = {child.name.lower() for child in path.iterdir()}
    except OSError:
        return False
    if names & set(ASIAIR_MARKERS):
        return True
    return any(name in names for name in ("autorun", "plan"))


def folder_has_fits(path: Path, limit: int = 40) -> bool:
    seen = 0
    try:
        for child in path.rglob("*"):
            if not child.is_file():
                continue
            seen += 1
            if child.suffix.lower() in FITS_EXT:
                return True
            if seen >= limit:
                break
    except OSError:
        return False
    return False


def list_mounted_volumes(root: Path | None = None) -> list[dict[str, object]]:
    """Mounted volumes under ``/Volumes``, including ASIAIR USB sticks and SMB shares."""
    base = Path(root) if root is not None else default_volumes_root()
    found: list[dict[str, object]] = []
    try:
        entries = sorted(base.iterdir(), key=lambda item: item.name.lower())
    except OSError:
        return found
    for entry in entries:
        if entry.name.lower() in SKIP_VOLUMES or entry.name.startswith("."):
            continue
        if not entry.is_dir():
            continue
        asiair = looks_like_asiair_folder(entry)
        found.append({
            "name": entry.name,
            "path": str(entry),
            "asiair": asiair,
            "fits": asiair or folder_has_fits(entry),
        })
    return found


def asiair_folder_candidates(root: Path | None = None) -> list[str]:
    return [str(row["path"]) for row in list_mounted_volumes(root) if row.get("asiair") or row.get("fits")]
