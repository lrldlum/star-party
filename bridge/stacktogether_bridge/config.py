from __future__ import annotations

import json
from pathlib import Path

CONFIG_PATH = Path.home() / ".config" / "stacktogether" / "bridge.json"


def load() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    return json.loads(CONFIG_PATH.read_text())


def save(data: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(data, indent=2))


def seen_path() -> Path:
    return CONFIG_PATH.parent / "uploaded-sha256.txt"


def already_uploaded(digest: str) -> bool:
    path = seen_path()
    if not path.exists():
        return False
    return digest in path.read_text().split()


def remember(digest: str) -> None:
    path = seen_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(digest + "\n")
