"""LAN address selection against a fake platform."""

from __future__ import annotations

import pytest

from host.core.stubs import NoPrivateAddress
from host.network import create_manager
from host.network.lan import LINK_LOCAL_ONLY, NO_LAN_ADDRESS
from host.network.tests.fakes import FakePlatform, Lan, free_port


def _mgr(addresses: list[Lan]):
    port = free_port()
    platform = FakePlatform(addresses)
    return create_manager({"port": port}, platform, port), port


def test_prefers_192_168_then_10_then_17216() -> None:
    manager, port = _mgr(
        [
            Lan("10.1.2.3", "eth0"),
            Lan("172.16.5.5", "eth1"),
            Lan("192.168.1.20", "eth2"),
            Lan("192.168.1.50", "eth3"),
        ]
    )
    info = manager.set_lan_mode(True)
    assert info.chosen == "192.168.1.20"
    assert info.addresses[0] == "192.168.1.20"
    assert info.url == f"http://192.168.1.20:{port}"
    assert info.enabled is True


def test_keeps_platform_order_inside_one_class() -> None:
    manager, _port = _mgr(
        [
            Lan("192.168.1.50", "eth0"),
            Lan("192.168.1.20", "eth1"),
        ]
    )
    assert manager.set_lan_mode(True).chosen == "192.168.1.50"


def test_ignores_virtual_adapters_when_a_physical_one_exists() -> None:
    manager, _port = _mgr(
        [
            Lan("192.168.99.1", "docker0"),
            Lan("192.168.1.9", "vEthernet (Default Switch)"),
            Lan("10.0.0.5", "eth0"),
            Lan("172.16.0.9", "utun3"),
            Lan("10.0.0.9", "awdl0"),
        ]
    )
    info = manager.set_lan_mode(True)
    assert info.chosen == "10.0.0.5"
    assert info.addresses == ["10.0.0.5"]


def test_uses_a_virtual_adapter_when_it_is_the_only_one() -> None:
    manager, _port = _mgr(
        [
            Lan("8.8.8.8", "eth0", is_private=False),
            Lan("192.168.99.1", "docker0"),
        ]
    )
    info = manager.set_lan_mode(True)
    assert info.chosen == "192.168.99.1"
    assert info.addresses == ["192.168.99.1"]


def test_link_local_is_not_auto_selected_and_can_be_picked() -> None:
    manager, port = _mgr(
        [
            Lan("169.254.1.1", "eth0"),
            Lan("169.254.1.2", "eth1"),
        ]
    )
    with pytest.raises(NoPrivateAddress, match="link-local"):
        manager.set_lan_mode(True)
    assert manager.lan_info().enabled is False
    info = manager.set_lan_mode(True, "169.254.1.2")
    assert info.chosen == "169.254.1.2"
    assert info.url == f"http://169.254.1.2:{port}"
    assert LINK_LOCAL_ONLY.startswith("Only a link-local address")


def test_link_local_is_dropped_when_a_private_address_exists() -> None:
    manager, _port = _mgr(
        [
            Lan("169.254.1.1", "eth0"),
            Lan("10.0.0.8", "eth1"),
        ]
    )
    info = manager.set_lan_mode(True)
    assert info.addresses == ["10.0.0.8"]
    with pytest.raises(NoPrivateAddress, match="not one of the available"):
        manager.set_lan_mode(True, "169.254.1.1")


def test_no_address_raises() -> None:
    for addresses in (
        [],
        [Lan("127.0.0.1", "lo")],
        [Lan("8.8.8.8", "eth0")],
        [Lan("172.15.0.1", "eth0")],
        [Lan("172.32.0.1", "eth0")],
        [Lan("0.0.0.0", "eth0")],
        [Lan("fe80::1", "eth0")],
        [Lan("::1", "lo")],
    ):
        manager, _port = _mgr(addresses)
        with pytest.raises(NoPrivateAddress) as caught:
            manager.set_lan_mode(True)
        assert str(caught.value) == NO_LAN_ADDRESS


def test_explicit_address_must_be_a_candidate() -> None:
    manager, _port = _mgr([Lan("192.168.1.20", "eth0")])
    with pytest.raises(NoPrivateAddress, match="not one of the available"):
        manager.set_lan_mode(True, "10.1.1.1")
    assert manager.lan_info().enabled is False


def test_explicit_address_normalizes() -> None:
    manager, _port = _mgr([Lan("192.168.1.20", "eth0")])
    info = manager.set_lan_mode(True, "192.168.001.020")
    assert info.chosen == "192.168.1.20"


def test_private_range_wins_over_a_false_is_private_flag() -> None:
    manager, _port = _mgr([Lan("10.9.9.9", "eth0", is_private=False)])
    assert manager.set_lan_mode(True).chosen == "10.9.9.9"


def test_duplicate_ips_are_listed_once() -> None:
    manager, _port = _mgr(
        [
            Lan("192.168.1.20", "eth0"),
            Lan("192.168.1.20", "eth1"),
        ]
    )
    assert manager.set_lan_mode(True).addresses == ["192.168.1.20"]
