"""Which Live View URL the room should load.

The raw URL keeps the PR #22 shape: ``/live/preview.jpg?v=<render version>&t=``.
The processed URL uses the same token and its own ``v`` so a new processed
frame is fetched and an unchanged one stays cached. When processed was asked
for but no good frame exists yet, the raw URL is what Live View shows.
"""

from __future__ import annotations

from pathlib import Path

from .publish import read_state
from .settings import read_stack_settings


def processed_version(root: Path) -> int:
    root = Path(root)
    state = read_state(root)
    if not state.get("ok"):
        return 0
    jpg = root / "outputs" / "processed_preview.jpg"
    png = root / "outputs" / "processed_preview.png"
    if not jpg.is_file() and not png.is_file():
        return 0
    try:
        return int(state.get("version") or 0)
    except (TypeError, ValueError):
        return 0


def choose_live_preview(stack_id: str, root: Path, raw_version: int) -> dict:
    from app.engine_routes import live_preview_token

    root = Path(root)
    token = live_preview_token(stack_id)
    raw = f"/api/stacks/{stack_id}/live/preview.jpg?v={int(raw_version)}&t={token}"
    version = processed_version(root)
    processed = None
    if version > 0:
        processed = f"/api/stacks/{stack_id}/live/processed.jpg?v={version}&t={token}"
    want = read_stack_settings(root).get("view") == "processed"
    use = want and processed is not None
    return {
        "preview_url": processed if use else raw,
        "raw_preview_url": raw,
        "processed_preview_url": processed,
        "preview_view": "processed" if use else "raw",
    }
