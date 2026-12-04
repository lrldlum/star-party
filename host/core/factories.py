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
        create_source = _import_asiair()
        return create_source(
            (config or {}).get("asiair") or {}, platform, Path(data_dir), Path(root)
        )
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
    state.asiair.start(sink, manual_host=block.get("manual_host"))
    return True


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
