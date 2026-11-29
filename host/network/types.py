"""Fallback copies of the network dataclasses from DESIGN.md section 3.4.

`host.contracts` is owned by core. Until that package is on `host-app-alpha`,
this module is the local stand-in (same fields). `host.network.manager` uses
`host.contracts.network` when it imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional


@dataclass
class LanInfo:
    enabled: bool = False
    addresses: list[str] = field(default_factory=list)
    chosen: Optional[str] = None
    url: Optional[str] = None


@dataclass
class TunnelInfo:
    state: Literal["off", "starting", "up", "error"] = "off"
    url: Optional[str] = None
    error: Optional[str] = None
    restarts: int = 0
