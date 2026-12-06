"""Canned, deterministic stand-ins used when a factory is missing or HOST_STUBS=1.

The ASIAIR stub walks a fixed timeline from its clock: searching, then
connected with a rising frame count, then reconnecting, then connected again.
"""

from __future__ import annotations

import time
from typing import Callable, Optional

from host.contracts.asiair import AsiairStatus
from host.contracts.network import LanInfo, TunnelInfo
from host.contracts.types import PulledFrame, SinkStatus
from host.contracts.uploader import UploadTarget


class NoPrivateAddress(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class StubAsiairSource:
    def __init__(self, clock: Optional[Callable[[], float]] = None) -> None:
        self._clock = clock or time.monotonic
        self._t0: Optional[float] = None
        self._frozen: float = 0.0
        self._started = False
        self._paused: Optional[str] = None
        self._manual: Optional[str] = None
        self._sink = None

    def start(self, sink, manual_host: Optional[str] = None) -> None:
        self._sink = sink
        self._manual = manual_host
        self._started = True
        self._paused = None
        self._t0 = self._clock()
        self._frozen = 0.0
        if sink is not None:
            sink.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._started = False
        self._paused = None
        if self._sink is not None:
            self._sink.stop()

    def pause(self, reason: str = "user") -> None:
        if self._started and self._paused is None and self._t0 is not None:
            self._frozen = max(0.0, self._clock() - self._t0)
        self._paused = "disk_full" if reason == "disk_full" else "user"

    def resume(self) -> None:
        if self._paused is not None and self._t0 is not None:
            self._t0 = self._clock() - self._frozen
        self._paused = None

    def _elapsed(self) -> Optional[float]:
        if not self._started or self._t0 is None:
            return None
        if self._paused is not None:
            return self._frozen
        return max(0.0, self._clock() - self._t0)

    def status(self) -> AsiairStatus:
        elapsed = self._elapsed()
        if elapsed is None:
            return AsiairStatus(state="idle")
        if elapsed < 1:
            state, frames = "searching", 0
        elif elapsed < 3:
            state, frames = "connected", max(1, int(elapsed))
        elif elapsed < 4:
            state, frames = "reconnecting", 2
        else:
            state, frames = "connected", int(elapsed)
        address = self._manual or "10.0.0.1"
        connected = state in {"connected", "reconnecting"}
        return AsiairStatus(
            state=state,  # type: ignore[arg-type]
            address=address,
            via="manual" if self._manual else "hotspot",
            share="EMMC Images" if connected else None,
            shares=["EMMC Images", "Udisk Images"] if connected else [],
            frames_seen_new=frames,
            frames_pulled=frames,
            last_frame_at=self._clock() if frames else None,
            current_file="Light_0001.fits" if state == "connected" and frames else None,
            current_bytes=frames * 1000,
            current_total=frames * 1000,
            reconnect_attempt=1 if state == "reconnecting" else 0,
            next_retry_in_s=4.0 if state == "reconnecting" else None,
            paused_reason=self._paused,  # type: ignore[arg-type]
            last_error=None,
            steps=[{"method": "stub", "host": address, "ok": connected, "detail": state}],
        )


class StubNetworkManager:
    def __init__(self, port: int, platform) -> None:
        self.port = int(port)
        self.platform = platform
        self._lan = LanInfo(enabled=False, addresses=self._candidates())
        self._tunnel = TunnelInfo()

    def _candidates(self) -> list[str]:
        return [item.ip for item in self.platform.lan_addresses() if item.is_private and not _link_local(item.ip)]

    def bind_addresses(self) -> list[tuple[str, int]]:
        binds = [("127.0.0.1", self.port)]
        if self._lan.enabled and self._lan.chosen:
            binds.append((self._lan.chosen, self.port))
        return binds

    def set_lan_mode(self, enabled: bool, address: Optional[str] = None) -> LanInfo:
        if not enabled:
            self._lan = LanInfo(enabled=False, addresses=self._candidates())
            return self._lan
        candidates = self._candidates()
        if not candidates:
            raise NoPrivateAddress("No private network address is available.")
        chosen = address or candidates[0]
        if chosen not in candidates:
            raise NoPrivateAddress(f"{chosen} is not one of this computer's private addresses.")
        self._lan = LanInfo(
            enabled=True,
            addresses=candidates,
            chosen=chosen,
            url=f"http://{chosen}:{self.port}",
        )
        return self._lan

    def lan_info(self) -> LanInfo:
        return self._lan

    def start_tunnel(self) -> TunnelInfo:
        self._tunnel = TunnelInfo(state="starting", restarts=self._tunnel.restarts)
        return self._tunnel

    def stop_tunnel(self) -> TunnelInfo:
        self._tunnel = TunnelInfo(state="off", restarts=self._tunnel.restarts)
        return self._tunnel

    def tunnel_info(self) -> TunnelInfo:
        return self._tunnel

    def invite_links(self, token: str) -> dict[str, Optional[str]]:
        lan = f"{self._lan.url}/join?invite={token}" if self._lan.enabled and self._lan.url else None
        tunnel = None
        if self._tunnel.state == "up" and self._tunnel.url:
            tunnel = f"{self._tunnel.url}/join?invite={token}"
        return {"lan": lan, "tunnel": tunnel}

    def qr_svg(self, text: str) -> str:
        safe = (
            (text or "")
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
        )
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
            '<rect width="64" height="64" fill="#ffffff"/>'
            f"<desc>{safe}</desc></svg>"
        )


class StubUploader:
    def __init__(self) -> None:
        self._status = SinkStatus()
        self._target: Optional[UploadTarget] = None
        self._seen: set[str] = set()

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None

    def accept(self, frame: PulledFrame) -> None:
        if frame.sha256 in self._seen:
            return
        self._seen.add(frame.sha256)
        self._status.uploaded += 1
        self._status.last_ok_at = time.time()
        self._status.last_error = None

    def status(self) -> SinkStatus:
        return self._status

    def configure(self, target: UploadTarget) -> None:
        self._target = target

    def target(self) -> Optional[UploadTarget]:
        return self._target

    def retry_failed(self) -> None:
        self._status.failed = 0
        self._status.last_error = None


def _link_local(ip: str) -> bool:
    parts = ip.split(".")
    try:
        return int(parts[0]) == 169 and int(parts[1]) == 254
    except (ValueError, IndexError):
        return False
