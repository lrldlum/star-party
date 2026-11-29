"""Listen-port precedence and the bounded 'port in use' failure."""

from __future__ import annotations

import socket
import time
from pathlib import Path

import pytest

from host.network import create_manager, resolve_port
from host.network.ports import PortInUseError
from host.network.tests.fakes import FakePlatform, Lan, free_port

# The default host port is named here and nowhere else in the tests.
# Nothing in this module binds it.
_DEFAULT = 8741


def test_precedence_env_then_config_then_argument_then_default(monkeypatch) -> None:
    monkeypatch.delenv("STARPARTY_PORT", raising=False)
    assert resolve_port({}) == _DEFAULT
    assert resolve_port({"port": None}) == _DEFAULT

    config_port = free_port()
    argument = free_port()
    assert resolve_port({"port": config_port}, fallback=argument) == config_port
    assert resolve_port({}, fallback=argument) == argument
    assert resolve_port({"port": str(config_port)}) == config_port

    env_port = free_port()
    monkeypatch.setenv("STARPARTY_PORT", f"  {env_port} ")
    assert resolve_port({"port": config_port}, fallback=argument) == env_port

    monkeypatch.setenv("STARPARTY_PORT", "   ")
    assert resolve_port({"port": config_port}) == config_port


def test_invalid_port_raises_immediately(monkeypatch) -> None:
    monkeypatch.setenv("STARPARTY_PORT", "nope")
    with pytest.raises(ValueError, match="STARPARTY_PORT"):
        resolve_port({})
    monkeypatch.delenv("STARPARTY_PORT", raising=False)
    for bad in (0, 65536, -1, True, False, "8741.5", "1.2"):
        with pytest.raises(ValueError):
            resolve_port({"port": bad})


def test_manager_uses_resolved_port_for_bind_lan_and_ignores_a_stale_argument(
    monkeypatch,
) -> None:
    monkeypatch.delenv("STARPARTY_PORT", raising=False)
    config_port = free_port()
    argument = free_port()
    platform = FakePlatform([Lan("192.168.1.20", "eth0")])
    manager = create_manager({"port": config_port}, platform, argument)
    manager.set_lan_mode(True)
    assert manager.port == config_port
    assert manager.bind_addresses() == [
        ("127.0.0.1", config_port),
        ("192.168.1.20", config_port),
    ]
    assert manager.lan_info().url == f"http://192.168.1.20:{config_port}"
    env_port = free_port()
    monkeypatch.setenv("STARPARTY_PORT", str(env_port))
    overridden = create_manager({"port": config_port}, platform, argument)
    assert overridden.port == env_port
    assert overridden.bind_addresses() == [("127.0.0.1", env_port)]


def test_busy_port_fails_within_five_seconds() -> None:
    held = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    held.bind(("127.0.0.1", 0))
    held.listen(1)
    port = int(held.getsockname()[1])
    manager = create_manager({"port": port}, FakePlatform(), port)
    try:
        started = time.monotonic()
        with pytest.raises(PortInUseError) as caught:
            manager.check_listen_port(timeout_s=5)
        elapsed = time.monotonic() - started
        assert elapsed < 5
        assert str(port) in str(caught.value)
        assert "in use" in str(caught.value)
        assert "config.json" in str(caught.value)
    finally:
        held.close()
    manager.check_listen_port(timeout_s=5)
    again = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        again.bind(("127.0.0.1", port))
    finally:
        again.close()


def test_listen_check_skips_a_lan_address_that_is_not_local() -> None:
    port = free_port()
    platform = FakePlatform([Lan("192.168.50.50", "eth0")])
    manager = create_manager({"port": port, "lan_mode": True}, platform, port)
    manager.check_listen_port(timeout_s=5)


def test_other_tests_do_not_mention_the_default_port() -> None:
    """The suite must not bind or even name the default port outside this file."""
    here = Path(__file__).resolve().parent
    for path in here.glob("*.py"):
        if path.name == "test_port.py":
            continue
        text = path.read_text(encoding="utf-8")
        assert "8741" not in text, path.name
