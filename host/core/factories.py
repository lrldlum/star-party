"""Factories from DESIGN.md 3.13. A missing package becomes the core stub."""

from __future__ import annotations

import os
from pathlib import Path

from host.core.stubs import StubAsiairSource, StubNetworkManager, StubUploader


def _force_stubs() -> bool:
    return os.environ.get("HOST_STUBS") == "1"


def load_asiair(
    config: dict, platform, data_dir: Path, root: Path, *, stubs: bool = False
):
    if stubs or _force_stubs():
        return StubAsiairSource()
    try:
        from host.asiair import create_source

        return create_source(
            (config or {}).get("asiair") or {}, platform, Path(data_dir), Path(root)
        )
    except (ImportError, NotImplementedError):
        return StubAsiairSource()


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
