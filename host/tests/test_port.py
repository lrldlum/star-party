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


def test_ready_file_is_the_bound_port(tmp_path, monkeypatch):
    """A harness waits on the ready file instead of polling for a listener."""
    from host.core.run import publish_bound_port

    ready = tmp_path / "ready"
    monkeypatch.setenv("STARPARTY_READY_FILE", str(ready))
    sock = bind_host_socket("127.0.0.1", 0, fallback=False)
    try:
        port = chosen_port(sock)
        publish_bound_port(port)
        assert ready.read_text() == f"{port}\n"
        assert port != 0
    finally:
        sock.close()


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


def test_fallback_applies_to_the_env_port():
    requested = 25000
    assert requested != 8741
    calls = []

    def opener(host, port, timeout_s):
        calls.append(port)
        if port == requested:
            raise OSError("busy")
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind((host, 0))
        return sock

    cfg = {"port": 1111, "port_fallback": True}
    env = {"STARPARTY_PORT": str(requested)}
    assert resolve_port(cfg, env) == requested
    from host.core.ports import port_fallback_enabled
    sock = bind_host_socket("127.0.0.1", resolve_port(cfg, env), fallback=port_fallback_enabled(cfg), opener=opener)
    sock.close()
    assert calls[0] == requested
    assert calls[1] == requested + 1
    assert requested + 10 >= calls[-1] >= requested + 1


def test_smb_uploader_and_metrics_precedence():
    from host.core.ports import resolve_metrics_port, resolve_smb_port, resolve_uploader_port
    assert resolve_smb_port({}) == 445
    assert resolve_smb_port({"asiair": {"smb_port": 1445}}) == 1445
    assert resolve_smb_port({"asiair": {"smb_port": 1445}}, {"STARPARTY_ASIAIR_SMB_PORT": "2445"}) == 2445
    assert resolve_uploader_port({}) == 8742
    assert resolve_uploader_port({"uploader": {"status_port": 9000}}) == 9000
    assert resolve_uploader_port({"status_port": 9001, "uploader": {"status_port": 9000}}) == 9001
    assert resolve_uploader_port({"status_port": 9001}, {"STARPARTY_UPLOADER_PORT": "9002"}) == 9002
    assert resolve_metrics_port({"tunnel": {}}) is None
    assert resolve_metrics_port({"tunnel": {"metrics_port": None}}) is None
    assert resolve_metrics_port({"tunnel": {"metrics_port": 20391}}) == 20391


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
