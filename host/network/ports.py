"""Listen-port resolution and a bounded bind probe.

Precedence, highest first: ``STARPARTY_PORT``, then ``config["port"]``, then
the port argument the caller already resolved, then 8741.

The probe is how core fails fast before it binds the HTTP server. It never
waits longer than the timeout (5 seconds by default) and it does not keep
the socket.
"""

from __future__ import annotations

import errno
import os
import socket
import threading
from collections.abc import Mapping

DEFAULT_PORT = 8741
_MIN_PORT = 1
_MAX_PORT = 65535


class PortInUseError(RuntimeError):
    """The listen port is already taken. The message is safe to show as-is."""


def resolve_port(
    config: Mapping[str, object] | None = None,
    *,
    fallback: object | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    """Resolve the host listen port.

    ``STARPARTY_PORT`` wins, then ``config["port"]`` when the key is present
    and not null, then ``fallback`` (the ``port`` argument core passes in),
    then 8741. An empty ``STARPARTY_PORT`` is treated as unset.
    """
    env = os.environ if environ is None else environ
    raw_env = env.get("STARPARTY_PORT")
    if raw_env is not None and str(raw_env).strip() != "":
        return parse_port(str(raw_env).strip(), "STARPARTY_PORT")
    if config is not None and "port" in config and config.get("port") is not None:
        return parse_port(config.get("port"), "config port")
    if fallback is not None:
        return parse_port(fallback, "port")
    return DEFAULT_PORT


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
    return parse_port(raw, "tunnel.metrics_port")


def parse_port(value: object, source: str) -> int:
    """Return ``value`` as a TCP port, or raise ``ValueError``."""
    if isinstance(value, bool):
        raise ValueError(f"{source} must be an integer from 1 to 65535.")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
    else:
        raise ValueError(f"{source} must be an integer from 1 to 65535.")
    if number < _MIN_PORT or number > _MAX_PORT:
        raise ValueError(f"{source} must be an integer from 1 to 65535.")
    return number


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

    ``PortInUseError`` means the address is already taken. Any other OS error
    (for example the address is not assigned on this computer) propagates.
    The socket is closed on every path. Nothing is left listening.
    """
    if timeout_s <= 0:
        raise PortInUseError(_in_use_message(port))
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
        raise PortInUseError(_in_use_message(port))
    err = box[0]
    if err is None:
        return
    if isinstance(err, OSError) and err.errno in _addr_in_use_errnos():
        raise PortInUseError(_in_use_message(port)) from err
    raise err


def _in_use_message(port: int) -> str:
    return (
        f"Port {port} is in use. Close the other Star Party or set port in config.json"
    )


def _addr_in_use_errnos() -> set[int]:
    found = {errno.EADDRINUSE}
    # Windows WSAEADDRINUSE. errno.EADDRINUSE is already 10048 there.
    found.add(10048)
    return found
