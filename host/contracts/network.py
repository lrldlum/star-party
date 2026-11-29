from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional, Protocol

@dataclass
class LanInfo:
    enabled: bool = False
    addresses: list[str] = field(default_factory=list)   # candidates (private IPv4)
    chosen: Optional[str] = None
    url: Optional[str] = None                            # "http://192.168.1.20:8741"
@dataclass
class TunnelInfo:
    state: Literal["off", "starting", "up", "error"] = "off"
    url: Optional[str] = None                            # "https://xxxx.trycloudflare.com"
    error: Optional[str] = None
    restarts: int = 0

class NetworkManager(Protocol):
    def bind_addresses(self) -> list[tuple[str, int]]: ...                  # always includes ("127.0.0.1", port)
    def set_lan_mode(self, enabled: bool, address: Optional[str] = None) -> LanInfo: ...
    def lan_info(self) -> LanInfo: ...
    def start_tunnel(self) -> TunnelInfo: ...                                # non-blocking; state "starting" until URL parsed
    def stop_tunnel(self) -> TunnelInfo: ...
    def tunnel_info(self) -> TunnelInfo: ...
    def invite_links(self, token: str) -> dict[str, Optional[str]]: ...      # {"lan": "...|None", "tunnel": "...|None"}: f"{base}/join?invite={token}"
    def qr_svg(self, text: str) -> str: ...                                  # self-contained SVG, no network, no PIL dependency required
