"""Bind list: localhost by default, one LAN address when LAN mode is on."""

from __future__ import annotations

from host.network import create_manager
from host.network.tests.fakes import FakePlatform, Lan, free_port


def test_default_bind_is_localhost_only() -> None:
    port = free_port()
    platform = FakePlatform([Lan("192.168.1.20", "eth0")])
    manager = create_manager({"port": port}, platform, port)
    assert manager.bind_addresses() == [("127.0.0.1", port)]
    assert manager.lan_info().enabled is False
    assert manager.lan_info().url is None


def test_lan_on_adds_one_address_and_off_removes_it() -> None:
    port = free_port()
    platform = FakePlatform(
        [
            Lan("10.0.0.5", "eth0"),
            Lan("192.168.1.20", "eth1"),
            Lan("0.0.0.0", "any"),
            Lan("::1", "lo"),
        ]
    )
    manager = create_manager({"port": port}, platform, port)
    seen: list[list[tuple[str, int]]] = []
    manager.on_change(lambda: seen.append(manager.bind_addresses()))

    info = manager.set_lan_mode(True)
    assert manager.bind_addresses() == [
        ("127.0.0.1", port),
        ("192.168.1.20", port),
    ]
    assert info.url == f"http://192.168.1.20:{port}"
    assert seen == [[("127.0.0.1", port), ("192.168.1.20", port)]]

    manager.set_lan_mode(True, "192.168.1.20")
    assert len(seen) == 1

    manager.set_lan_mode(False)
    assert manager.bind_addresses() == [("127.0.0.1", port)]
    assert manager.lan_info().chosen is None
    assert seen[-1] == [("127.0.0.1", port)]

    manager.set_lan_mode(False)
    assert len(seen) == 2


def test_bind_list_never_contains_wildcard_or_ipv6() -> None:
    port = free_port()
    platform = FakePlatform(
        [
            Lan("0.0.0.0", "any"),
            Lan("::", "any6"),
            Lan("2001:db8::1", "eth0"),
            Lan("192.168.1.20", "eth1"),
        ]
    )
    manager = create_manager({"port": port, "lan_mode": True}, platform, port)
    found = manager.bind_addresses()
    hosts = [host for host, _bound in found]
    assert "0.0.0.0" not in hosts
    assert "::" not in hosts
    assert all(":" not in host for host in hosts)
    assert hosts == ["127.0.0.1", "192.168.1.20"]
    assert all(bound == port for _host, bound in found)


def test_config_lan_mode_is_applied_at_construction() -> None:
    port = free_port()
    platform = FakePlatform([Lan("192.168.1.20", "eth0")])
    manager = create_manager(
        {"port": port, "lan_mode": True, "lan_address": "192.168.1.20"},
        platform,
        port,
    )
    assert manager.bind_addresses() == [
        ("127.0.0.1", port),
        ("192.168.1.20", port),
    ]


def test_same_port_on_every_socket() -> None:
    port = free_port()
    platform = FakePlatform([Lan("10.1.2.3", "eth0"), Lan("192.168.0.8", "eth1")])
    manager = create_manager({"port": port}, platform, port)
    manager.set_lan_mode(True)
    ports = {bound for _host, bound in manager.bind_addresses()}
    assert ports == {port}
