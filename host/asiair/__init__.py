"""ASIAIR read-only source. `create_source` is the factory core calls."""

from __future__ import annotations

from pathlib import Path

from host.asiair.clock import Clock
from host.asiair.source import AsiairSourceImpl


def create_source(config: dict, platform, data_dir: Path, root: Path, *, transport=None, clock: Clock | None = None):
    """Build the ASIAIR engine.

    `config` is the ``asiair`` block of config.json. `transport` and `clock`
    are test seams; core calls this with the four positional arguments.
    """
    return AsiairSourceImpl(
        config=config or {},
        platform=platform,
        data_dir=Path(data_dir),
        root=Path(root),
        transport=transport,
        clock=clock,
    )
