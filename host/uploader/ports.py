"""Uploader status-page port. Matches the host listen-port rule.

Precedence, highest first: ``STARPARTY_UPLOADER_PORT``, then config
``uploader.status_port``, then 8742. An invalid environment value is an error
and does not fall through to 8742. A busy port fails within 5 seconds. The
message names ``STARPARTY_UPLOADER_PORT``. The uploader does not pick another
port. Port 0 lets the OS choose a free port, and that choice is never 8741
or 8742.
"""

from __future__ import annotations

import os
import socket
import threading
import time
from typing import Callable, Mapping, Optional

DEFAULT_PORT = 8742
ENV_NAME = "STARPARTY_UPLOADER_PORT"
BIND_HOST = "127.0.0.1"
BIND_TIMEOUT_S = 5.0
_RESERVED = {8741, 8742}

Opener = Callable[[str, int, float], socket.socket]


class PortError(RuntimeError):
    """The status port cannot be used. The message is safe to show."""


def parse_port(value: object, source: str) -> int:
    try:
        if isinstance(value, bool) or (isinstance(value, str) and not value.strip()):
            raise ValueError
        port = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise PortError(
            f"{source} is not a valid port ({value!r}). "
            f"Set {ENV_NAME} or change status_port in config.json."
        ) from None
    if port < 0 or port > 65535:
        raise PortError(
            f"{source} is not a valid port ({port}). "
            f"Set {ENV_NAME} or change status_port in config.json."
        )
    return port


def _uploader_block(config: Optional[Mapping]) -> Mapping:
    if not isinstance(config, Mapping):
        return {}
    block = config.get("uploader")
    if isinstance(block, Mapping):
        return block
    if "status_port" in config:
        return config
    return {}


def resolve_status_port(config: Optional[Mapping] = None, env: Optional[Mapping[str, str]] = None) -> int:
    """Return the requested status port. Does not bind a socket."""
    environ = os.environ if env is None else env
    raw = environ.get(ENV_NAME)
    if raw is not None and str(raw).strip() != "":
        return parse_port(str(raw).strip(), ENV_NAME)
    block = _uploader_block(config)
    if "status_port" not in block:
        return DEFAULT_PORT
    value = block.get("status_port")
    if value is None or (isinstance(value, str) and not value.strip()):
        return DEFAULT_PORT
    return parse_port(value, "status_port")


def busy_message(port: int) -> str:
    return f"Port {port} is in use. Set {ENV_NAME} or change status_port in config.json."


def _real_open(host: str, port: int, timeout_s: float) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(max(0.01, timeout_s))
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        sock.listen(128)
        sock.settimeout(None)
        return sock
    except Exception:
        sock.close()
        raise


def bind_status_socket(
    port: int,
    *,
    timeout_s: float = BIND_TIMEOUT_S,
    opener: Optional[Opener] = None,
) -> socket.socket:
    """Bind 127.0.0.1 or raise PortError within ``timeout_s``. Never hangs.

    ``opener`` is a test seam. The default opener binds a real TCP socket.
    The caller owns the returned socket.
    """
    if port == 0 and opener is None:
        deadline = time.monotonic() + timeout_s
        last: Optional[BaseException] = None
        for _ in range(8):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                sock = _open_within(0, remaining, opener)
            except PortError as exc:
                last = exc
                continue
            chosen = int(sock.getsockname()[1])
            if chosen not in _RESERVED:
                return sock
            sock.close()
        raise PortError(busy_message(port)) from last
    return _open_within(port, timeout_s, opener)


def _open_within(port: int, timeout_s: float, opener: Optional[Opener]) -> socket.socket:
    open_socket = opener or _real_open
    result: dict = {}

    def work() -> None:
        try:
            result["sock"] = open_socket(BIND_HOST, port, max(0.01, timeout_s))
        except Exception as exc:
            result["err"] = exc

    thread = threading.Thread(target=work, name="uploader-bind", daemon=True)
    thread.start()
    thread.join(timeout_s)
    if thread.is_alive() or "sock" not in result:
        raise PortError(busy_message(port)) from result.get("err")
    return result["sock"]
