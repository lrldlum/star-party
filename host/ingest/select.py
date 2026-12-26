"""Choose the SMB puller or the folder watcher from the saved ecosystem."""

from __future__ import annotations

from pathlib import Path

from app.ecosystems import (
    DEFAULT_ECOSYSTEM_ID,
    adapter_for,
    apply_smb_config,
    folder_hints,
    get_ecosystem,
    labels_for,
)


def current_ecosystem_id(state=None) -> str | None:
    """Host user's saved ecosystem, or config override. None keeps the ASIAIR default."""
    config = getattr(state, "config", None) or {}
    block = config.get("asiair") or {}
    override = (block.get("ecosystem") or config.get("ecosystem") or "").strip().lower()
    if override:
        return override
    try:
        from sqlalchemy import select

        from app.db import session
        from app.models import User

        db = session()
        try:
            host = db.scalar(select(User).where(User.email == "host@localhost"))
            eco = getattr(host, "ecosystem_id", None) if host is not None else None
            return str(eco).strip().lower() if eco else None
        finally:
            db.close()
    except Exception:
        return None


def select_adapter(ecosystem_id: str | None, preferred: str | None = None) -> str:
    return adapter_for(ecosystem_id, preferred)


def host_adapter(config: dict | None, ecosystem_id: str | None) -> str:
    """SMB by default. A Seestar (or other dual-adapter rig) can watch a saved folder."""
    eco_id = (ecosystem_id or "").strip().lower() or None
    block = config or {}
    preferred = (block.get("adapter") or "").strip().lower() or None
    if eco_id and eco_id != DEFAULT_ECOSYSTEM_ID and preferred not in {"smb", "folder"}:
        if block.get("folder_fallback") or block.get("watch_folder"):
            preferred = "folder"
    return select_adapter(eco_id, preferred)


def apply_host_ecosystem(config: dict | None, ecosystem_id: str | None) -> dict:
    return apply_smb_config(config, ecosystem_id)


def _watch_folder(config: dict, ecosystem_id: str | None, root: Path) -> Path | None:
    raw = (config or {}).get("folder_fallback") or (config or {}).get("watch_folder")
    if raw:
        return Path(str(raw))
    hints = folder_hints(ecosystem_id).get("folder_hints") or []
    for hint in hints:
        candidate = Path(hint)
        if candidate.is_dir():
            return candidate
        under_root = Path(root) / hint
        if under_root.is_dir():
            return under_root
    return None


def select_source(config: dict, platform, data_dir: Path, root: Path, *, ecosystem_id: str | None = None,
                  transport=None, clock=None):
    """Build the ingest source for this ecosystem.

    Unset or asiair returns the existing ASIAIR SMB puller with no hint changes.
    Other SMB ecosystems reuse that puller with their share and discovery hints.
    Folder ecosystems use the local folder watcher (FITS and XISF).
    """
    eco_id = (ecosystem_id or (config or {}).get("ecosystem") or "").strip().lower() or None
    adapter = host_adapter(config or {}, eco_id)
    if adapter == "folder":
        from host.ingest.folder import FolderWatchSource

        folder = _watch_folder(config or {}, eco_id, Path(root))
        if folder is None:
            # No folder yet: keep a watcher pointed at the first hint under the host root
            # so Connect can start once the user (or config) names the capture folder.
            hints = folder_hints(eco_id).get("folder_hints") or ["captures"]
            folder = Path(root) / hints[0]
        labels = labels_for(eco_id)
        interval = float((config or {}).get("scan_interval_s") or 2.0)
        return FolderWatchSource(folder, Path(data_dir), interval_s=interval, device_name=labels["short"])

    from host.asiair import create_source

    smb_cfg = apply_host_ecosystem(config or {}, eco_id or DEFAULT_ECOSYSTEM_ID)
    return create_source(smb_cfg, platform, Path(data_dir), Path(root), transport=transport, clock=clock)


def ecosystem_status(ecosystem_id: str | None) -> dict:
    eco = get_ecosystem(ecosystem_id)
    labels = labels_for(ecosystem_id)
    return {
        "ecosystem_id": eco["id"] if eco else None,
        "adapter": select_adapter(ecosystem_id),
        "labels": labels,
        "onboarding_required": eco is None,
    }
