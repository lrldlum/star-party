"""Bind probe and the tunnel metrics port.

The listen port is not resolved here. Core does that in ``host.core.ports``
(``STARPARTY_PORT``, then config ``port``, then 8741, then the optional
fallback) and passes the chosen port into ``create_manager``. Re-resolving
from config would undo a fallback port core already bound.

This module only checks that a port can be bound, and picks the tunnel's
local metrics port. The probe never keeps the socket.
"""

from __future__ import annotations

import errno
import socket
import threading
from collections.abc import Mapping

from host.core.ports import DEFAULT_PORT, PortError, busy_message, parse_port

# Same error core raises. Kept under the old name so callers can import either.
PortInUseError = PortError

__all__ = [
    "DEFAULT_PORT",
    "PortError",
    "PortInUseError",
    "busy_message",
    "ephemeral_port",
    "parse_port",
    "probe_bind",
    "resolve_metrics_port",
]


def resolve_metrics_port(config: Mapping[str, object] | None) -> int | None:
    """Return a pinned metrics port, or None when it should be ephemeral.

    ``config["tunnel"]["metrics_port"]`` pins ``127.0.0.1:<port>``. Missing,
    null, or 0 means the manager picks a free localhost port for that run.
    """
    if not config:
        return None
    tunnel = config.get("tunnel")
    if not isinstance(tunnel, Mapping) or "metrics_port" not in tunnel:
        return None
    raw = tunnel.get("metrics_port")
    if raw is None or raw in (0, "0", ""):
        return None
    if isinstance(raw, str) and raw.strip() in {"", "0"}:
        return None
    port = parse_port(raw, "tunnel.metrics_port")
    if port == 0:
        return None
    return port


def ephemeral_port() -> int:
    """Ask the OS for a free ``127.0.0.1`` port and release it."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def probe_bind(host: str, port: int, timeout_s: float = 5.0) -> None:
    """Bind ``host:port`` and release it, or raise within ``timeout_s``.

    ``PortError`` means the address is already taken. The message is core's
    ``busy_message``. Any other OS error (for example the address is not
    assigned on this computer) propagates. The socket is always closed.
    """
    if timeout_s <= 0:
        raise PortError(busy_message(port, False))
    box: list[BaseException | None] = [None]
    done = threading.Event()

    def attempt() -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(timeout_s)
            sock.bind((host, port))
        except BaseException as exc:  # noqa: BLE001 - captured and re-raised
            box[0] = exc
        finally:
            sock.close()
            done.set()

    worker = threading.Thread(
        target=attempt, name="host.network.bind-probe", daemon=True
    )
    worker.start()
    if not done.wait(timeout_s):
        raise PortError(busy_message(port, False))
    err = box[0]
    if err is None:
        return
    if isinstance(err, OSError) and err.errno in _addr_in_use_errnos():
        raise PortError(busy_message(port, False)) from err
    raise err


def _addr_in_use_errnos() -> set[int]:
    found = {errno.EADDRINUSE}
    # Windows WSAEADDRINUSE. errno.EADDRINUSE is already 10048 there.
    found.add(10048)
    return found
