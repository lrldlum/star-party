"""GET /api/version: which build is running. No secrets: only the git commit and the image tag."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter

router = APIRouter(tags=["version"])
_FILE = Path(__file__).resolve().parent / "build_info.json"


def build_info() -> dict:
    info: dict = {}
    try:
        import json
        info = json.loads(_FILE.read_text())
    except (OSError, ValueError):
        info = {}
    commit = os.environ.get("STARPARTY_COMMIT") or info.get("commit") or None
    tag = os.environ.get("STARPARTY_IMAGE_TAG") or info.get("image_tag") or None
    return {"commit": commit, "image_tag": tag}


@router.get("/api/version")
def version() -> dict:
    return build_info()
