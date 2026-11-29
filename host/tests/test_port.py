"""Port precedence and the busy-port error. These tests never bind 8741."""

from __future__ import annotations

import socket
import time

import pytest

from host.core.ports import (
    DEFAULT_BIND_HOST,
    DEFAULT_PORT,
    PortError,
    bind_host_socket,
    busy_message,
    chosen_port,
    resolve_port,
)


def _free_port() -> int:
    for _ in range(20):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
        sock.close()
        if port != 8741 and port + 10 <= 65535:
            return port
    raise RuntimeError("could not find a free test port")


def test_default_constant_is_8741_and_loopback_only():
    assert DEFAULT_PORT == 8741
    assert DEFAULT_BIND_HOST == "127.0.0.1"
    assert resolve_port({}) == 8741
    assert resolve_port({"port": None}) == 8741


def test_precedence_env_then_config_then_default():
    assert resolve_port({"port": 2345}, {}) == 2345
    assert resolve_port({"port": 2345}, {"STARPARTY_PORT": ""}) == 2345
    assert resolve_port({"port": 2345}, {"STARPARTY_PORT": "   "}) == 2345
    assert resolve_port({"port": 2345}, {"STARPARTY_PORT": "3456"}) == 3456
    assert resolve_port({}, {"STARPARTY_PORT": "3456"}) == 3456


def test_invalid_env_does_not_fall_through_to_8741():
    with pytest.raises(PortError) as exc:
        resolve_port({"port": 2345}, {"STARPARTY_PORT": "nope"})
    assert "STARPARTY_PORT" in str(exc.value)
    assert "config.json" in str(exc.value)


def test_port_in_use_fails_quickly_and_names_the_override():
    port = _free_port()
    assert port != 8741
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    holder.bind(("127.0.0.1", port))
    holder.listen(1)
    started = time.monotonic()
    try:
        with pytest.raises(PortError) as exc:
            bind_host_socket("127.0.0.1", port, fallback=False)
    finally:
        holder.close()
    assert time.monotonic() - started < 5
    message = str(exc.value)
    assert message == busy_message(port, False)
    assert "STARPARTY_PORT" in message
    assert "config.json" in message
    assert "next 10" not in message


def test_fallback_uses_a_later_port_and_does_not_hang():
    port = _free_port()
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    holder.bind(("127.0.0.1", port))
    holder.listen(1)
    sock = None
    started = time.monotonic()
    try:
        sock = bind_host_socket("127.0.0.1", port, fallback=True)
        chosen = chosen_port(sock)
    finally:
        holder.close()
        if sock is not None:
            sock.close()
    assert time.monotonic() - started < 5
    assert chosen != port
    assert chosen != 8741
    assert 1 <= chosen - port <= 10


def test_blocking_opener_stops_within_the_deadline():
    calls = []

    def slow(host, port, timeout_s):
        calls.append(port)
        time.sleep(0.3)
        raise OSError("still busy")

    started = time.monotonic()
    with pytest.raises(PortError) as exc:
        bind_host_socket("127.0.0.1", 25000, fallback=True, timeout_s=0.5, opener=slow)
    assert time.monotonic() - started < 5
    assert calls
    assert len(calls) < 11
    assert 8741 not in calls
    assert "STARPARTY_PORT" in str(exc.value)


def test_port_zero_is_ephemeral_and_not_8741():
    sock = bind_host_socket("127.0.0.1", 0, fallback=False)
    try:
        chosen = chosen_port(sock)
    finally:
        sock.close()
    assert chosen != 0
    assert chosen != 8741


def test_refuses_wildcard_bind():
    with pytest.raises(PortError):
        bind_host_socket("0.0.0.0", _free_port(), fallback=False)
