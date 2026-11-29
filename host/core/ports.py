"""Listen-port selection. DESIGN.md section 3.3.

Precedence, highest first: ``STARPARTY_PORT``, then config ``port``, then 8741.
The app never binds a different port unless config ``port_fallback`` is true,
in which case it tries the next 10 ports. A busy port fails within ``timeout_s``
(default 5 seconds). Port 0 lets the OS pick a free port (tests); fallback is
not applied to it.
"""

from __future__ import annotations

import os
import socket
import sys
import time
from typing import Callable, Mapping, Optional

DEFAULT_PORT = 8741
DEFAULT_BIND_HOST = "127.0.0.1"
DEFAULT_SMB_PORT = 445
DEFAULT_UPLOADER_PORT = 8742
FALLBACK_SPAN = 10
BIND_TIMEOUT_S = 5.0

Opener = Callable[[str, int, float], socket.socket]


class PortError(RuntimeError):
    """The requested port cannot be used. The message is safe to show."""


def parse_port(value: object, source: str) -> int:
    try:
        if isinstance(value, bool) or isinstance(value, str) and not value.strip():
            raise ValueError
        port = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise PortError(
            f"{source} is not a valid port ({value!r}). "
            "Set STARPARTY_PORT or change the port in config.json."
        ) from None
    if port < 0 or port > 65535:
        raise PortError(
            f"{source} is not a valid port ({port}). "
            "Set STARPARTY_PORT or change the port in config.json."
        )
    return port


def resolve_port(config: Optional[Mapping] = None, env: Optional[Mapping[str, str]] = None) -> int:
    """Return the requested port. Does not bind a socket."""
    environ = os.environ if env is None else env
    raw = environ.get("STARPARTY_PORT")
    if raw is not None and str(raw).strip() != "":
        return parse_port(str(raw).strip(), "STARPARTY_PORT")
    cfg = dict(config or {})
    if cfg.get("port") is not None:
        return parse_port(cfg.get("port"), "config port")
    return DEFAULT_PORT


def port_fallback_enabled(config: Optional[Mapping]) -> bool:
    """True for every source of the port, including STARPARTY_PORT."""
    return bool(config) and config.get("port_fallback") is True


def _env_port(environ: Mapping[str, str], name: str) -> Optional[int]:
    raw = environ.get(name)
    if raw is None or not str(raw).strip():
        return None
    return parse_port(str(raw).strip(), name)


def _configured_port(value: object, source: str) -> Optional[int]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        return parse_port(value, source)
    except PortError:
        return None


def resolve_metrics_port(config: Optional[Mapping] = None) -> Optional[int]:
    """``tunnel.metrics_port``. None means ephemeral (the OS picks the port)."""
    tunnel = dict((config or {}).get("tunnel") or {})
    if "metrics_port" not in tunnel or tunnel.get("metrics_port") is None:
        return None
    parsed = _configured_port(tunnel.get("metrics_port"), "tunnel.metrics_port")
    return parsed


def resolve_smb_port(config: Optional[Mapping] = None, env: Optional[Mapping[str, str]] = None) -> int:
    """STARPARTY_ASIAIR_SMB_PORT, then asiair.smb_port, then 445."""
    environ = os.environ if env is None else env
    chosen = _env_port(environ, "STARPARTY_ASIAIR_SMB_PORT")
    if chosen is not None:
        return chosen
    asiair = dict((config or {}).get("asiair") or {})
    parsed = _configured_port(asiair.get("smb_port"), "asiair.smb_port")
    if parsed is not None:
        return parsed
    return DEFAULT_SMB_PORT


def resolve_uploader_port(config: Optional[Mapping] = None, env: Optional[Mapping[str, str]] = None) -> int:
    """STARPARTY_UPLOADER_PORT, then status_port, then 8742."""
    environ = os.environ if env is None else env
    chosen = _env_port(environ, "STARPARTY_UPLOADER_PORT")
    if chosen is not None:
        return chosen
    cfg = dict(config or {})
    uploader = dict(cfg.get("uploader") or {})
    for value, source in ((cfg.get("status_port"), "status_port"), (uploader.get("status_port"), "uploader.status_port")):
        parsed = _configured_port(value, source)
        if parsed is not None:
            return parsed
    return DEFAULT_UPLOADER_PORT


def candidate_ports(port: int, fallback: bool) -> list[int]:
    if port == 0 or not fallback:
        return [port]
    out = [port]
    for step in range(1, FALLBACK_SPAN + 1):
        nxt = port + step
        if nxt > 65535:
            break
        out.append(nxt)
    return out


def _real_open(host: str, port: int, timeout_s: float) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(max(0.01, timeout_s))
        # SO_REUSEADDR on Windows lets a second process bind a port that is already
        # listening, so the busy-port check would succeed. Exclusive use makes that bind fail.
        if sys.platform == "win32":
            exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if exclusive is not None:
                sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        sock.listen(128)
        sock.settimeout(0.5)
        return sock
    except Exception:
        sock.close()
        raise


def busy_message(port: int, fallback: bool) -> str:
    if fallback and port != 0:
        return (
            f"Port {port} is in use and the next {FALLBACK_SPAN} ports are also unavailable. "
            "Set STARPARTY_PORT or change the port in config.json."
        )
    return f"Port {port} is in use. Set STARPARTY_PORT or change the port in config.json."


def bind_host_socket(
    host: str,
    port: int,
    *,
    fallback: bool,
    timeout_s: float = BIND_TIMEOUT_S,
    opener: Optional[Opener] = None,
) -> socket.socket:
    """Bind one listening socket or raise PortError within ``timeout_s``.

    ``opener`` is a test seam. The default opener binds a real TCP socket.
    The caller owns the returned socket.
    """
    if host not in {"127.0.0.1"} and not _is_private(host):
        raise PortError(f"Refusing to bind {host}. The host app binds 127.0.0.1 or one private LAN address.")
    open_socket = opener or _real_open
    deadline = time.monotonic() + timeout_s
    ports = candidate_ports(port, fallback)
    last: Optional[BaseException] = None
    for candidate in ports:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            return open_socket(host, candidate, remaining)
        except OSError as exc:
            last = exc
            if not fallback or port == 0:
                break
    raise PortError(busy_message(port, fallback)) from last


def chosen_port(sock: socket.socket) -> int:
    return int(sock.getsockname()[1])


def _is_private(ip: str) -> bool:
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        a, b = int(parts[0]), int(parts[1])
    except ValueError:
        return False
    if a == 10:
        return True
    if a == 172 and 16 <= b <= 31:
        return True
    if a == 192 and b == 168:
        return True
    return False
