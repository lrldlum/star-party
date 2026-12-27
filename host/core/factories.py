"""Factories from DESIGN.md 3.13. A missing package becomes the core stub."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from host.core.stubs import StubAsiairSource, StubNetworkManager, StubUploader

log = logging.getLogger("starparty.host")


def _force_stubs() -> bool:
    return os.environ.get("HOST_STUBS") == "1"


def _import_asiair():
    from host.asiair import create_source

    return create_source


def load_asiair(
    config: dict, platform, data_dir: Path, root: Path, *, stubs: bool = False
):
    if stubs or _force_stubs():
        return StubAsiairSource()
    try:
        from host.ingest.select import current_ecosystem_id, select_adapter, select_source

        asiair_cfg = (config or {}).get("asiair") or {}
        from host.ingest.select import host_adapter

        eco_id = current_ecosystem_id()
        if eco_id and host_adapter(asiair_cfg, eco_id) == "folder":
            return select_source(asiair_cfg, platform, Path(data_dir), Path(root), ecosystem_id=eco_id)
        create_source = _import_asiair()
        from host.ingest.select import apply_host_ecosystem

        source = create_source(
            apply_host_ecosystem(asiair_cfg, eco_id), platform, Path(data_dir), Path(root)
        )
        from host.asiair.locate_live import attach_locator

        attach_locator(source)
        return source
    except (ImportError, NotImplementedError) as exc:
        log.error(
            "ASIAIR library did not load (%s: %s). Star Party will not pull frames.",
            type(exc).__name__,
            exc,
        )
        raise


def autostart_desktop_asiair(state) -> bool:
    """The v5 window never posts /host/api/asiair/connect. Start the puller unless config turns it off."""
    block = (getattr(state, "config", None) or {}).get("asiair") or {}
    if block.get("enabled") is False:
        return False
    sink = getattr(state, "frame_sink", None)
    start = getattr(sink, "start", None)
    if callable(start):
        start()
    ensure_ingest_source(state)
    state.asiair.start(sink, manual_host=block.get("manual_host") or remembered_asiair_host(state))
    return True


def ensure_ingest_source(state) -> None:
    """Swap the puller when onboarding picked a folder-watcher ecosystem."""
    if getattr(state, "asiair", None) is None:
        return
    from host.core.stubs import StubAsiairSource

    if isinstance(state.asiair, StubAsiairSource):
        return
    from host.ingest.folder import FolderWatchSource
    from host.ingest.select import current_ecosystem_id, select_adapter, select_source

    eco_id = current_ecosystem_id(state)
    from host.ingest.select import host_adapter

    wants_folder = bool(eco_id) and host_adapter((getattr(state, "config", None) or {}).get("asiair") or {}, eco_id) == "folder"
    is_folder = isinstance(state.asiair, FolderWatchSource)
    if wants_folder == is_folder:
        if not wants_folder and eco_id:
            # SMB ecosystem may have changed (ASIAIR -> StellaVita). Rebuild with the new hints.
            current_eco = getattr(state.asiair, "_cfg", {}).get("ecosystem")
            if (current_eco or "asiair") == eco_id or (eco_id == "asiair" and not current_eco):
                return
        else:
            return
    try:
        state.asiair.stop()
    except Exception:
        pass
    config = getattr(state, "config", None) or {}
    platform = getattr(state, "platform", None)
    data_dir = getattr(state, "data_dir", None)
    root = getattr(state, "root", None)
    if data_dir is None or root is None:
        return
    if wants_folder:
        state.asiair = select_source((config.get("asiair") or {}), platform, Path(data_dir), Path(root), ecosystem_id=eco_id)
        return
    state.asiair = load_asiair(config, platform, Path(data_dir), Path(root), stubs=False)


def remembered_asiair_host(state) -> str | None:
    """The address My Equipment last verified, so the puller tries it before a full search."""
    root = getattr(state, "root", None)
    if root is None:
        return None
    try:
        from host.asiair.windows_equipment import last_device

        device = last_device(root)
    except Exception:
        return None
    return device["host"] if device else None


def point_puller_at(state, host: str) -> str:
    """After My Equipment verifies an ASIAIR, make the frame puller use it.

    Returns "started", "retargeted", "switching" (connected to a different ASIAIR; it moves at the next
    idle point, never mid-frame), "kept" (already on this device), "busy" (no worker could be started)
    or "off". Success is only reported while a worker is alive.
    """
    block = (getattr(state, "config", None) or {}).get("asiair") or {}
    if block.get("enabled") is False:
        return "off"
    source = state.asiair
    sink = getattr(state, "frame_sink", None)
    start = getattr(sink, "start", None)
    if callable(start):
        start()
    retarget = getattr(source, "retarget", None)
    if callable(retarget):
        result = retarget(host)
        if result != "stopped":
            return result
    source.start(sink, manual_host=host)
    running = getattr(source, "is_running", None)
    if callable(running) and not running():
        return "busy"
    return "started"


def load_network(config: dict, platform, port: int, *, stubs: bool = False):
    """Return the real network manager, or the stub when it cannot be imported.

    ``port`` is the port ``host.core.ports`` already chose (``resolve_port``,
    then ``chosen_port`` after a bind). The manager uses that value for the
    localhost bind and the LAN bind. The tunnel origin is a different
    loopback port: ``manager.origin_port`` and ``config["tunnel"]["origin_port"]``.
    It does not resolve the host port again.
    """
    if stubs or _force_stubs():
        return StubNetworkManager(port, platform)
    try:
        from host.network import create_manager

        return create_manager(config, platform, port)
    except (ImportError, NotImplementedError):
        return StubNetworkManager(port, platform)


def load_uploader(root: Path, platform, config: dict, *, stubs: bool = False):
    if stubs or _force_stubs():
        return StubUploader()
    try:
        from host.uploader import create_uploader

        return create_uploader(Path(root), platform, config)
    except (ImportError, NotImplementedError):
        return StubUploader()
