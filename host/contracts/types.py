from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, ContextManager, Literal, Optional, Protocol

FrameType = Literal["light", "flat", "dark", "bias", "darkflat"]
DiscoveryVia = Literal["manual", "hotspot", "bonjour", "mdns", "gateway", "subnet"]

@dataclass(frozen=True)
class PulledFrame:
    """One finished frame, copied off the ASIAIR into the spool (or a local folder), whole and hashed."""
    local_path: Path          # under <data_dir>/spool/asiair/ (or the folder-ingest source for local mode, read-only)
    name: str                 # original file name
    size: int
    sha256: str               # hex of the full content. THE dedupe key.
    frame_type: FrameType     # decided by 3.9 (lights only reach the sink in the alpha)
    remote_key: str           # "<share>/<relative path>" or the local path; display + prefilter only
    mtime: float              # remote mtime, seconds since epoch
    rig: str = "default"

class SinkError(Exception):
    """Base. Never carries a secret."""
class SinkRetryable(SinkError):
    """Network down, server busy, 5xx, 429, disk full on host: try again later. `retry_after_s` may be set."""
    def __init__(self, msg: str, retry_after_s: float | None = None): super().__init__(msg); self.retry_after_s = retry_after_s
class SinkRejected(SinkError):
    """Permanent for this frame (not FITS, too big, party closed, invite revoked): do not retry; show msg."""

@dataclass
class SinkStatus:
    queued: int = 0
    uploading: int = 0
    uploaded: int = 0             # distinct sha256 accepted this install (survives restart via the sent-store)
    failed: int = 0
    bytes_sent_current: int = 0
    bytes_total_current: int = 0
    last_ok_at: Optional[float] = None
    last_error: Optional[str] = None   # plain words, no secrets
    paused_reason: Optional[Literal["disk_full", "server_unreachable", "invite_invalid", "user"]] = None

class FrameSink(Protocol):
    """Where pulled frames go. Two implementations: core.LocalIngest (host, in-process engine call) and
    uploader.HttpUploader (guest, HTTP to a host). Both: idempotent per sha256, a second accept() of the same sha256 is a no-op."""
    def accept(self, frame: PulledFrame) -> None: ...          # may block or enqueue; raises SinkRetryable/SinkRejected
    def status(self) -> SinkStatus: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
