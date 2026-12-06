"""NetworkManager: bind list, LAN choice, invite links, QR, and the quick tunnel.

``on_change`` is a plain observer. Register a callback with no arguments; it
runs after ``bind_addresses()`` has changed so core can rebind the extra
socket. The callback should call ``bind_addresses()`` to read the new list.
It must not call ``set_lan_mode``. This method is not on the frozen protocol
in DESIGN.md 3.4; it is extra behaviour documented here and in README.md.
"""

from __future__ import annotations

import errno
import logging
import threading
import time
from collections.abc import Callable, Mapping

from host.contracts.network import LanInfo, TunnelInfo
from host.core.ports import (
    DEFAULT_PORT,
    DEFAULT_UPLOADER_PORT,
    PortError,
    bind_host_socket,
    busy_message,
    chosen_port,
    parse_port,
    resolve_uploader_port,
)
from host.core.stubs import NoPrivateAddress
from host.network.clock import RealClock
from host.network.lan import choose_lan, select_candidates
from host.network.ports import PortInUseError, probe_bind
from host.network.qr import qr_svg
from host.network.tunnel import DEFAULT_STARTUP_TIMEOUT_S, TunnelSupervisor

_LOG = logging.getLogger("host.network")


class NetworkManager:
    """LAN bind list plus the cloudflared quick-tunnel supervisor."""

    def __init__(
        self,
        *,
        config: Mapping[str, object],
        platform: object,
        port: int,
        clock: RealClock | None = None,
        startup_timeout_s: float = DEFAULT_STARTUP_TIMEOUT_S,
    ) -> None:
        self._config = config
        self._platform = platform
        self.port = port
        self._lan_on = False
        self._chosen: str | None = None
        self._candidates: list[str] = []
        self._listeners: list[Callable[[], None]] = []
        self._lock = threading.RLock()
        self._origin_sock = None
        self._origin_port: int | None = None
        self._origin_live = False
        self._choose_origin()
        self._tunnel = TunnelSupervisor(
            port=self._origin_port if self._origin_port is not None else port,
            config=config,
            cloudflared_path=self._cloudflared_path,
            clock=clock,
            startup_timeout_s=startup_timeout_s,
        )

    def bind_addresses(self) -> list[tuple[str, int]]:
        """``127.0.0.1`` plus the chosen LAN address when LAN mode is on.

        Never ``0.0.0.0``, never IPv6, never a public address. Same port.
        """
        with self._lock:
            addresses: list[tuple[str, int]] = [("127.0.0.1", self.port)]
            if self._lan_on and self._chosen:
                addresses.append((self._chosen, self.port))
        for host, _port in addresses:
            if host in {"0.0.0.0", "::"} or ":" in host:
                raise RuntimeError("refusing a non-IPv4 bind")
        return addresses

    def set_lan_mode(self, enabled: bool, address: str | None = None) -> LanInfo:
        """Turn the extra LAN socket on or off.

        Raises ``NoPrivateAddress`` when LAN mode cannot be enabled. Core maps
        that exception to HTTP 409.
        """
        with self._lock:
            candidates = select_candidates(self._platform.lan_addresses())
            if not enabled:
                changed = self._lan_on or self._chosen is not None
                self._lan_on = False
                self._chosen = None
                self._candidates = candidates
            else:
                try:
                    chosen = choose_lan(candidates, address)
                except ValueError as exc:
                    raise NoPrivateAddress(str(exc)) from exc
                changed = (not self._lan_on) or self._chosen != chosen
                self._lan_on = True
                self._chosen = chosen
                self._candidates = candidates
            listeners = list(self._listeners) if changed else []
            info = self._lan_info()
        for callback in listeners:
            callback()
        return info

    def on_change(self, callback: Callable[[], None]) -> None:
        """Register a no-argument observer called when the bind list changes."""
        with self._lock:
            self._listeners.append(callback)

    def lan_info(self) -> LanInfo:
        with self._lock:
            self._candidates = select_candidates(self._platform.lan_addresses())
            return self._lan_info()

    def start_tunnel(self) -> TunnelInfo:
        """Start the quick tunnel without blocking until the URL appears."""
        self._listen_origin()
        if self._origin_port is not None:
            self._tunnel.use_port(self._origin_port)
        self._notify()
        self._tunnel.start()
        if self.tunnel_info().state == "error":
            self._quiet_origin()
        return self.tunnel_info()

    def stop_tunnel(self) -> TunnelInfo:
        """Stop the tunnel process tree and close the origin listener.

        The process is already stopped before the origin socket is closed. A
        slow close, while stalled connections are still on that port, must not
        turn the host's tunnel-off call into a 500.
        """
        self._tunnel.stop()
        try:
            self._quiet_origin()
        except Exception:
            _LOG.exception("tunnel origin did not close cleanly after stop")
        return self.tunnel_info()

    def serving_origin(self) -> int | None:
        """Port to serve for cloudflared. None while the tunnel is off."""
        if not self._origin_live:
            return None
        return self._origin_port

    def _notify(self) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for callback in listeners:
            callback()

    def tunnel_info(self) -> TunnelInfo:
        state, url, error, restarts = self._tunnel.snapshot()
        return TunnelInfo(state=state, url=url, error=error, restarts=restarts)

    def invite_links(self, token: str) -> dict[str, str | None]:
        """``{"lan": url or None, "tunnel": url or None}`` for this invite token."""
        with self._lock:
            lan = None
            if self._lan_on and self._chosen:
                lan = f"http://{self._chosen}:{self.port}/join?invite={token}"
        _state, url, _error, _restarts = self._tunnel.snapshot()
        tunnel = f"{url}/join?invite={token}" if _state == "up" and url else None
        return {"lan": lan, "tunnel": tunnel}

    def qr_svg(self, text: str) -> str:
        """Self-contained SVG QR. No network call. At most 512 characters."""
        return qr_svg(text)

    def hints(self) -> dict[str, str | None]:
        """Plain-language hints. This does not change the firewall or the OS."""
        firewall = self._platform.firewall_hint(self.port)
        local_fn = getattr(self._platform, "local_network_hint", None)
        local = local_fn() if callable(local_fn) else None
        return {"firewall": firewall, "local_network": local}

    def check_listen_port(self, timeout_s: float = 5.0) -> None:
        """Raise ``PortInUseError`` within ``timeout_s`` if the listen port is taken.

        Call this before core binds the HTTP server. It checks ``127.0.0.1``
        and, when LAN mode is on, the chosen LAN address. An address that is
        not assigned on this computer is skipped. The probe does not keep
        the socket and does not change the firewall.
        """
        hosts = ["127.0.0.1"]
        with self._lock:
            if self._lan_on and self._chosen:
                hosts.append(self._chosen)
        deadline = time.monotonic() + timeout_s
        for host in hosts:
            left = deadline - time.monotonic()
            if left <= 0:
                raise PortInUseError(busy_message(self.port, False))
            try:
                probe_bind(host, self.port, timeout_s=left)
            except OSError as exc:
                if exc.errno in {errno.EADDRNOTAVAIL, 10049}:
                    continue
                raise

    def close(self) -> None:
        """Stop the tunnel and release the origin listener if the server did not take it."""
        self.stop_tunnel()
        self._release_origin_socket()

    def __del__(self) -> None:
        self._release_origin_socket()

    @property
    def origin_port(self) -> int | None:
        """Loopback port cloudflared targets. Core reads the same value at ``tunnel.origin_port``."""
        return self._origin_port

    def take_origin_socket(self):
        """Hand the listening origin socket to the HTTP server. One caller."""
        sock = self._origin_sock
        self._origin_sock = None
        return sock

    def _choose_origin(self) -> None:
        """Remember a runtime origin port. Do not listen, and do not edit config."""
        pinned = _pinned_origin(self._config, self.port)
        if pinned is not None:
            try:
                probe = bind_host_socket("127.0.0.1", pinned, fallback=False)
            except (OSError, PortError):
                _LOG.warning(
                    "tunnel.origin_port %s is in use. Using an ephemeral port.", pinned
                )
            else:
                self._origin_port = chosen_port(probe)
                probe.close()
                return
        self._origin_port = self._ephemeral_origin()

    def _listen_origin(self) -> None:
        if self._origin_live:
            return
        port = self._origin_port
        sock = None
        if port is not None:
            try:
                sock = bind_host_socket("127.0.0.1", port, fallback=False)
            except (OSError, PortError):
                _LOG.warning(
                    "tunnel.origin_port %s is in use. Using an ephemeral port.", port
                )
                sock = None
        if sock is None:
            port = self._ephemeral_origin()
            sock = bind_host_socket("127.0.0.1", port, fallback=False)
            port = chosen_port(sock)
        self._origin_sock = sock
        self._origin_port = port
        self._origin_live = True

    def _reserved_ports(self) -> set[int]:
        return _reserved_ports(self._config, self.port)

    def _ephemeral_origin(self) -> int:
        for _ in range(8):
            candidate = bind_host_socket("127.0.0.1", 0, fallback=False)
            chosen = chosen_port(candidate)
            candidate.close()
            if chosen not in self._reserved_ports():
                return chosen
        raise PortError("tunnel.origin_port: could not choose an ephemeral port.")

    def _quiet_origin(self) -> None:
        self._origin_live = False
        self._release_origin_socket()
        self._notify()

    def _release_origin_socket(self) -> None:
        sock = self._origin_sock
        self._origin_sock = None
        if sock is None:
            return
        try:
            sock.close()
        except OSError:
            return

    @property
    def metrics_port(self) -> int | None:
        """Localhost metrics port chosen for the current tunnel, if any."""
        return self._tunnel.metrics_port

    @property
    def tunnel_pid(self) -> int | None:
        """PID of the running tunnel process, or None."""
        return self._tunnel.pid

    @property
    def backoff_waits(self) -> list[float]:
        """Backoff delays requested so far, in seconds."""
        return self._tunnel.backoffs

    def _cloudflared_path(self):
        return self._platform.cloudflared_path()

    def _lan_info(self) -> LanInfo:
        chosen = self._chosen if self._lan_on else None
        url = f"http://{chosen}:{self.port}" if self._lan_on and chosen else None
        return LanInfo(
            enabled=self._lan_on,
            addresses=list(self._candidates),
            chosen=chosen,
            url=url,
        )


def _reserved_ports(config: Mapping[str, object] | None, host_port: int) -> set[int]:
    """Ports a tunnel origin must not use.

    Always includes 8741, the host port that is actually bound, and the
    uploader port that is actually in use (config or env, else 8742).
    """
    reserved = {DEFAULT_PORT, int(host_port)}
    try:
        reserved.add(int(resolve_uploader_port(config)))
    except Exception:
        reserved.add(DEFAULT_UPLOADER_PORT)
    return {port for port in reserved if port > 0}


def _clash_names(port: int, config: Mapping[str, object] | None, host_port: int) -> str:
    """Which reserved port a pin collides with: host, uploader, or the default host port."""
    names: list[str] = []
    if port == DEFAULT_PORT:
        names.append(f"the default host port {DEFAULT_PORT}")
    if port == int(host_port):
        names.append("host")
    try:
        uploader = int(resolve_uploader_port(config))
    except Exception:
        uploader = DEFAULT_UPLOADER_PORT
    if port == uploader:
        names.append("uploader")
    return ", ".join(names) if names else "a reserved port"


def _pinned_origin(config: Mapping[str, object], host_port: int) -> int | None:
    """``tunnel.origin_port`` when the user set a usable pin. None means ephemeral.

    A reserved pin (8741, the live host port, or the live uploader port) is
    treated like a busy pin: warn and let the caller pick an ephemeral port.
    Startup must not crash.
    """
    tunnel = config.get("tunnel") if isinstance(config, Mapping) else None
    if not isinstance(tunnel, Mapping) or "origin_port" not in tunnel:
        return None
    raw = tunnel.get("origin_port")
    if raw is None or raw in (0, "0", ""):
        return None
    if isinstance(raw, str) and raw.strip() in {"", "0"}:
        return None
    port = parse_port(raw, "tunnel.origin_port")
    if port == 0:
        return None
    if port in _reserved_ports(config, host_port):
        _LOG.warning(
            "tunnel.origin_port %s clashes with %s. Using an ephemeral port.",
            port,
            _clash_names(port, config, host_port),
        )
        return None
    return port


def build_manager(
    config: Mapping[str, object] | None,
    platform: object,
    port: int,
    *,
    clock: RealClock | None = None,
    startup_timeout_s: float = DEFAULT_STARTUP_TIMEOUT_S,
) -> NetworkManager:
    """Construct a manager and apply ``lan_mode`` from config when it is on."""
    if config is None:
        config = {}
    # ``port`` is the port core already resolved and, if needed, fell back to.
    # Do not read config["port"] again: that would undo the fallback.
    resolved = parse_port(port, "port")
    manager = NetworkManager(
        config=config,
        platform=platform,
        port=resolved,
        clock=clock,
        startup_timeout_s=startup_timeout_s,
    )
    if config.get("lan_mode"):
        raw_address = config.get("lan_address")
        address = raw_address if isinstance(raw_address, str) else None
        manager.set_lan_mode(True, address)
    return manager


__all__ = ["NetworkManager", "build_manager"]
