"""The manager uses core's resolved port, and a busy port fails within 5 seconds."""

from __future__ import annotations

import socket
import time
from pathlib import Path

import pytest

from host.core.factories import load_network
from host.core.ports import PortError, busy_message, resolve_port
from host.network import create_manager
from host.network import resolve_port as network_resolve_port
from host.network.tests.fakes import FakePlatform, Lan, free_port

# The default host port is named here and nowhere else in the network tests.
# Nothing in this module binds it.
_DEFAULT = 8741


def test_network_reexports_core_resolver() -> None:
    assert network_resolve_port is resolve_port


def test_manager_and_factory_use_the_port_core_resolved(monkeypatch) -> None:
    monkeypatch.delenv("STARPARTY_PORT", raising=False)
    config_port = free_port()
    assert resolve_port({}) == _DEFAULT
    assert resolve_port({"port": None}) == _DEFAULT
    assert resolve_port({"port": config_port}) == config_port
    assert resolve_port({"port": str(config_port)}) == config_port

    env_port = free_port()
    monkeypatch.setenv("STARPARTY_PORT", f"  {env_port} ")
    assert resolve_port({"port": config_port}) == env_port
    platform = FakePlatform([Lan("192.168.1.20", "eth0")])
    manager = create_manager({"port": config_port}, platform, env_port)
    manager.set_lan_mode(True)
    assert manager.port == env_port
    assert manager.bind_addresses() == [
        ("127.0.0.1", env_port),
        ("192.168.1.20", env_port),
    ]
    assert manager.lan_info().url == f"http://192.168.1.20:{env_port}"
    wired = load_network({"port": config_port}, platform, env_port)
    assert wired.port == env_port
    assert wired.bind_addresses()[0] == ("127.0.0.1", env_port)


def test_fallback_port_is_not_replaced_by_config(monkeypatch) -> None:
    """Core may bind the next free port. The manager must keep that port."""
    monkeypatch.delenv("STARPARTY_PORT", raising=False)
    requested = free_port()
    chosen = free_port()
    while chosen == requested:
        chosen = free_port()
    platform = FakePlatform([Lan("10.1.2.3", "eth0")])
    manager = create_manager(
        {"port": requested, "port_fallback": True}, platform, chosen
    )
    manager.set_lan_mode(True)
    assert manager.port == chosen
    assert manager.bind_addresses() == [
        ("127.0.0.1", chosen),
        ("10.1.2.3", chosen),
    ]
    assert manager.lan_info().url == f"http://10.1.2.3:{chosen}"
    wired = load_network({"port": requested}, platform, chosen)
    assert wired.port == chosen


def test_invalid_port_is_core_port_error() -> None:
    with pytest.raises(PortError, match="STARPARTY_PORT"):
        resolve_port({"port": 2345}, {"STARPARTY_PORT": "nope"})
    for bad in (65536, -1, True, False, "1.2"):
        with pytest.raises(PortError):
            resolve_port({"port": bad})


def test_busy_port_fails_within_five_seconds() -> None:
    held = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    held.bind(("127.0.0.1", 0))
    held.listen(1)
    port = int(held.getsockname()[1])
    manager = create_manager({"port": port}, FakePlatform(), port)
    try:
        started = time.monotonic()
        with pytest.raises(PortError) as caught:
            manager.check_listen_port(timeout_s=5)
        elapsed = time.monotonic() - started
        assert elapsed < 5
        assert str(caught.value) == busy_message(port, False)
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
        if path.name == "test_network_port.py":
            continue
        text = path.read_text(encoding="utf-8")
        assert "8741" not in text, path.name
