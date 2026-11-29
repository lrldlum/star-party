from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional, Protocol

from host.contracts.types import DiscoveryVia, FrameSink

@dataclass
class AsiairStatus:
    state: Literal["idle", "searching", "connected", "reconnecting", "error"] = "idle"
    address: Optional[str] = None            # "10.0.0.1" or "192.168.1.50"
    via: Optional[DiscoveryVia] = None
    share: Optional[str] = None              # the active share, e.g. "EMMC Images"
    shares: list[str] = field(default_factory=list)
    frames_seen_new: int = 0                 # new lights detected this session
    frames_pulled: int = 0                   # lights copied off the ASIAIR this session
    frames_skipped_calibration: int = 0
    frames_skipped_duplicate: int = 0
    last_frame_at: Optional[float] = None    # when the last frame was pulled (epoch s)
    current_file: Optional[str] = None
    current_bytes: int = 0
    current_total: int = 0
    reconnect_attempt: int = 0
    next_retry_in_s: Optional[float] = None
    paused_reason: Optional[Literal["disk_full", "user"]] = None
    last_error: Optional[str] = None         # plain words: "Cannot see an ASIAIR on this network. Join its Wi-Fi (ASIAIR_...) or check the address."
    steps: list[dict] = field(default_factory=list)  # last discovery steps: {"method","host","ok","detail"}

class AsiairSource(Protocol):
    """Read-only. Implementations may only read: no write/delete/rename/mkdir/marker/settings call on the share (section 8)."""
    def start(self, sink: FrameSink, manual_host: Optional[str] = None) -> None: ...   # "Connect to ASIAIR": discover, pick share, watch, pull, reconnect forever until stop()
    def stop(self) -> None: ...
    def status(self) -> AsiairStatus: ...
    def pause(self, reason: str = "user") -> None: ...    # core calls pause("disk_full")/resume() on the cap
    def resume(self) -> None: ...
