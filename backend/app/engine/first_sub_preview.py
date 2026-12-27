"""Persist a stretched preview of the first accepted light (Sub #1).

The file is written once, via Windows-safe ``atomic_replace``, and later lights
never overwrite it. Live View uses it as the left side of the compare wipe.
"""
from __future__ import annotations

import logging
import os
import threading
import uuid
from pathlib import Path

import numpy as np

from .atomic_io import atomic_replace
from .outputs import to_uint8
from .stretch import live_autostretch

log = logging.getLogger(__name__)

FIRST_SUB_PREVIEW_NAME = "first_sub_preview.jpg"
FIRST_SUB_PREVIEW_MAX_EDGE = 1200


def first_sub_preview_path(root) -> Path:
    return Path(root) / "outputs" / FIRST_SUB_PREVIEW_NAME


def first_sub_preview_available(root) -> bool:
    return first_sub_preview_path(root).is_file()


def _first_accepted_id(session) -> str | None:
    recorded = ((session.m.get("first_sub_preview") or {}).get("sub"))
    if recorded and recorded in (session.m.get("subs") or {}):
        return str(recorded)
    ids = session.accepted_ids(include_excluded=True)
    return ids[0] if ids else None


def _write_jpeg_atomic(path: Path, display: np.ndarray) -> None:
    from PIL import Image

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rgb = np.clip(np.nan_to_num(np.asarray(display, dtype=np.float32)), 0.0, 1.0)
    if rgb.ndim == 2:
        rgb = np.repeat(rgb[..., None], 3, axis=2)
    img = Image.fromarray(to_uint8(rgb), "RGB")
    if max(img.size) > FIRST_SUB_PREVIEW_MAX_EDGE:
        img.thumbnail((FIRST_SUB_PREVIEW_MAX_EDGE, FIRST_SUB_PREVIEW_MAX_EDGE), Image.LANCZOS)
    tmp = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp.jpg"
    )
    try:
        img.save(tmp, "JPEG", quality=85)
        atomic_replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def persist_first_sub_preview(session) -> Path | None:
    """Write Sub #1's stretched preview if it is not already on disk. Never overwrites."""
    dest = first_sub_preview_path(session.root)
    if dest.is_file():
        return dest
    if getattr(session, "frames_cleared", lambda: False)():
        return None
    sid = _first_accepted_id(session)
    if not sid:
        return None
    try:
        small = np.asarray(session._small_cache(sid), dtype=np.float32)
    except (FileNotFoundError, OSError, ValueError):
        return None
    try:
        from .session import preview_source

        display, _live = live_autostretch(preview_source(small))
        _write_jpeg_atomic(dest, display)
    except Exception:
        log.exception("first-sub preview failed for %s", sid)
        dest.unlink(missing_ok=True)
        return None
    try:
        with session._locked():
            session.m["first_sub_preview"] = {
                "sub": sid,
                "file": FIRST_SUB_PREVIEW_NAME,
            }
    except Exception:
        log.exception("could not record first-sub preview in the manifest")
    return dest if dest.is_file() else None


def processed_preview_path(root) -> Path | None:
    outputs = Path(root) / "outputs"
    for name in ("display_preview.jpg", "display_preview.png"):
        path = outputs / name
        if path.is_file():
            return path
    enhanced = outputs / "enhanced"
    if enhanced.is_dir():
        best = None
        for folder in enhanced.glob("v*"):
            preview = folder / "preview.jpg"
            if folder.name[1:].isdigit() and preview.is_file():
                version = int(folder.name[1:])
                if best is None or version > best[0]:
                    best = (version, preview)
        if best:
            return best[1]
    return None


def stack_compare_fields(session, *, preview_token: str | None = None, rendered: int = 0,
                         has_preview: bool = False) -> dict:
    """Fields for GET /api/stacks/{id} and the party live payload."""
    persist_first_sub_preview(session)
    stack_id = session.root.name
    available = first_sub_preview_available(session.root)
    token_q = f"?t={preview_token}" if preview_token else ""
    first_url = None
    if available and preview_token:
        first_url = f"/api/stacks/{stack_id}/first-sub-preview{token_q}"
    raw_url = None
    if has_preview and preview_token:
        raw_url = f"/api/stacks/{stack_id}/live/preview.jpg?v={int(rendered)}&t={preview_token}"
    processed_url = None
    processed = processed_preview_path(session.root)
    if processed is not None and preview_token:
        if processed.name.startswith("display_preview"):
            version = int(((session.m.get("display_look") or {}).get("applied_version")) or 0)
            try:
                from .display_look import read_look
                version = int(read_look(session.root).get("applied_version") or 0)
            except Exception:
                pass
            processed_url = f"/api/stacks/{stack_id}/live/display.jpg?v={version}&t={preview_token}"
        else:
            version = int(processed.parent.name[1:] or 0)
            processed_url = f"/api/stacks/{stack_id}/enhance/preview.jpg?v={version}&t={preview_token}"
    accepted = 0
    try:
        accepted = len(session.accepted_ids())
    except Exception:
        accepted = 0
    mode = None
    if available:
        mode = "first-sub"
    elif raw_url and processed_url:
        mode = "raw-processed"
    return {
        "first_sub_preview_available": available,
        "first_sub_preview_url": first_url,
        "raw_preview_url": raw_url,
        "processed_preview_url": processed_url,
        "compare_mode": mode,
        "compare_subs": accepted,
    }
