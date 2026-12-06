from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol

from host.contracts.types import FrameSink

@dataclass(frozen=True)
class UploadTarget:
    base_url: str          # "http://192.168.1.20:8741" or "https://xxxx.trycloudflare.com"
    invite_token: str      # "spi_..." (3.7); redeemed once for a device token
class Uploader(FrameSink, Protocol):
    def configure(self, target: UploadTarget) -> None: ...                   # redeems the invite (POST /host/api/public/redeem), stores the device token under <root>/uploader/
    def target(self) -> Optional[UploadTarget]: ...
    def retry_failed(self) -> None: ...
