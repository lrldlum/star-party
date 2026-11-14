"""Read-only watchers. The ASIAIR share is never written or deleted."""

from __future__ import annotations

import time
from pathlib import Path

import smbclient

LIGHT_SUFFIXES = {".fits", ".fit", ".fts"}
SKIP_PARTS = {"dark", "darks", "flat", "flats", "bias", "biases", "preview", "previews"}
SKIP_PREFIXES = ("dark", "flat", "bias", "preview", "stacked", "master")


def is_light_name(path: str) -> bool:
    name = Path(path).name.lower()
    if Path(name).suffix not in LIGHT_SUFFIXES:
        return False
    if name.startswith(SKIP_PREFIXES):
        return False
    parts = {part.lower() for part in Path(path).parts}
    if parts & SKIP_PARTS:
        return False
    return True


def wait_until_stable(size_of, attempts: int = 8, pause: float = 0.4) -> int:
    previous = None
    stable = 0
    last = 0
    for _ in range(attempts):
        last = int(size_of())
        if last > 0 and last == previous:
            stable += 1
            if stable >= 2:
                return last
        else:
            stable = 0
        previous = last
        time.sleep(pause)
    return last


def iter_folder(directory: Path):
    if not directory.exists():
        return
    for path in sorted(directory.rglob("*")):
        if path.is_file() and is_light_name(str(path)):
            yield path


def _smb(port: int) -> dict:
    return {"port": port, "username": "guest", "password": "", "require_signing": False}


def connect_asiair(host: str, port: int) -> None:
    smbclient.register_session(host, connection_timeout=8, **_smb(port))


def list_shares(host: str, port: int) -> list[str]:
    """Best-effort share list. Falls back to the names current ASIAIR units use."""
    preferred = ["EMMC Images", "Images", "EMMC", "TF Images"]
    available = []
    for name in preferred:
        try:
            smbclient.stat(f"\\\\{host}\\{name}", **_smb(port))
            available.append(name)
        except Exception:
            continue
    return available or preferred[:1]


def iter_share(host: str, share: str, port: int = 445):
    roots = [
        f"\\\\{host}\\{share}\\Autorun\\Light",
        f"\\\\{host}\\{share}\\Plan\\Light",
        f"\\\\{host}\\{share}\\Plan",
    ]
    seen = set()
    for root in roots:
        try:
            entries = list(smbclient.scandir(root, **_smb(port)))
        except Exception:
            continue
        stack = [(root, entries)]
        while stack:
            current, children = stack.pop()
            for entry in children:
                full = str(Path(current) / entry.name).replace("/", "\\")
                # smbclient wants backslashes. Path on Linux may flip them.
                full = current.rstrip("\\") + "\\" + entry.name
                if entry.is_dir():
                    if entry.name.lower() in SKIP_PARTS:
                        continue
                    try:
                        stack.append((full, list(smbclient.scandir(full, **_smb(port)))))
                    except Exception:
                        continue
                elif is_light_name(entry.name) and full not in seen:
                    seen.add(full)
                    yield full


def read_share_file(unc: str, port: int = 445) -> bytes:
    # Read-only. mode "rb" never creates or truncates the remote file.
    with smbclient.open_file(unc, mode="rb", **_smb(port)) as handle:
        return handle.read()
