"""Pause the live preview without throwing away the last good image.

The flag is a small file next to the stack manifest. The engine still folds new
lights into the running stack; it skips the preview rewrite while this is set.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


def control_path(root: Path) -> Path:
    return Path(root) / "preview_control.json"


def is_paused(root: Path) -> bool:
    path = control_path(root)
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return bool(isinstance(data, dict) and data.get("paused"))


def set_paused(root: Path, paused: bool) -> dict:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    payload = {
        "paused": bool(paused),
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    control_path(root).write_text(json.dumps(payload), encoding="utf-8")
    return payload
