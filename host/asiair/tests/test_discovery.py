"""Discovery order, mirroring discovery.ts: manualOnly, hotspot, bonjour, mdns, gateway, sweep."""

from __future__ import annotations

from host.asiair.discovery import ASIAIR_GATEWAY, BonjourHit, DiscoveryEnv, RealTransport, discover
from host.asiair.errors import SmbLoginError
from host.asiair.tests.support import FakeTransport, HostBox


def _env(transport: FakeTransport, **kwargs) -> DiscoveryEnv:
    base = dict(
        transport=transport,
        ssid=None,
        gateway=None,
        local_ips=[],
        mdns_names=["asiair.local"],
        bonjour_timeout_s=0,
        probe_timeout_s=0.2,
        sweep_timeout_s=0.2,
    )
    base.update(kwargs)
    return DiscoveryEnv(**base)


def _box():
    return HostBox({"EMMC Images": object(), "Udisk Images": object()})


def test_manual_only_probes_the_typed_address_and_nothing_else():
    transport = FakeTransport()
    result = discover(
        _env(
            transport,
            ssid="ASIAIR_123",
            local_ips=["192.168.40.170"],
            manual_host="192.168.1.40",
            manual_only=True,
            mdns_names=["asiair.local"],
        )
    )
    assert result.found is None
    assert transport.probes == ["192.168.1.40"]
    assert result.steps[0]["method"] == "manual"
    assert result.steps[0]["ok"] is False


def test_hotspot_is_first_when_the_ssid_matches_and_stops_when_it_answers():
    transport = FakeTransport({ASIAIR_GATEWAY: _box(), "192.168.1.1": _box()})
    result = discover(_env(transport, ssid="ASIAIR_7F2A", gateway="192.168.1.1", local_ips=["10.0.0.23"]))
    assert result.found is not None
    assert result.found.host == ASIAIR_GATEWAY
    assert result.found.via == "hotspot"
    assert result.found.shares[0] == "EMMC Images"
    assert transport.probes == [ASIAIR_GATEWAY]


def test_local_10_net_tries_the_hotspot_without_an_ssid():
    transport = FakeTransport({ASIAIR_GATEWAY: _box()})
    result = discover(_env(transport, ssid=None, local_ips=["10.0.0.50"]))
    assert result.found is not None
    assert result.found.via == "hotspot"


def test_bonjour_rejects_a_nas_and_takes_the_asiair_named_service_first():
    nas = HostBox({"Public": object()})
    asiair = _box()
    transport = FakeTransport({"127.0.0.22": nas, "127.0.0.23": asiair})
    # Listed NAS first. The ASIAIR-named service is sorted ahead of it.
    transport.bonjour_services = [
        BonjourHit("127.0.0.22", name="Living Room NAS"),
        BonjourHit("127.0.0.23", name="ASIAIR_smb"),
    ]
    result = discover(_env(transport, mdns_names=[], gateway="127.0.0.99"))
    assert result.found is not None
    assert result.found.host == "127.0.0.23"
    assert result.found.via == "bonjour"
    assert transport.probes[0] == "127.0.0.23"
    # The NAS is not selected. A later step is not required once the ASIAIR answered.


def test_bonjour_nas_without_an_asiair_name_is_rejected_then_the_real_host_is_used():
    nas = HostBox({"Public": object()})
    asiair = _box()
    transport = FakeTransport({"127.0.0.22": nas, "127.0.0.23": asiair})
    # The service label is not ASIAIR. The NetBIOS name is, so this host is still the one.
    transport.names["127.0.0.23"] = "ASIAIR_7F2A"
    transport.bonjour_services = [
        BonjourHit("127.0.0.22", name="Living Room NAS"),
        BonjourHit("127.0.0.23", name="smb-7f2a"),
    ]
    result = discover(_env(transport, mdns_names=[], gateway="127.0.0.99"))
    assert result.found is not None
    assert result.found.host == "127.0.0.23"
    assert result.found.via == "bonjour"
    decoy = next(step for step in result.steps if step["host"] == "127.0.0.22")
    assert decoy["ok"] is False
    assert "not an ASIAIR" in decoy["detail"]


def test_mdns_runs_after_bonjour_and_before_the_gateway():
    transport = FakeTransport({"asiair.local": _box(), "192.168.1.1": _box()})
    result = discover(_env(transport, gateway="192.168.1.1", mdns_names=["asiair.local"]))
    assert result.found is not None
    assert result.found.host == "asiair.local"
    assert result.found.via == "mdns"
    methods = [step["method"] for step in result.steps]
    assert methods.index("bonjour") < methods.index("mdns")
    assert "gateway" not in methods


def test_gateway_is_used_when_bonjour_and_mdns_miss():
    transport = FakeTransport({"192.168.1.1": _box()})
    transport.names["192.168.1.1"] = "ASIAIR"
    result = discover(_env(transport, gateway="192.168.1.1", mdns_names=["asiair.local"]))
    assert result.found is not None
    assert result.found.via == "gateway"
    assert result.found.host == "192.168.1.1"


def test_sweep_skips_a_decoy_and_finds_the_asiair_with_bounded_concurrency():
    nas = HostBox({"Public": object()})
    asiair = _box()
    transport = FakeTransport({"127.0.0.22": nas, "127.0.0.23": asiair})
    transport.names["127.0.0.23"] = "ASIAIR_7F2A"
    transport.probe_delay = 0.002
    result = discover(
        _env(
            transport,
            gateway="127.0.0.99",
            mdns_names=[],
            local_ips=["127.0.0.5"],
            sweep_workers=32,
        )
    )
    assert result.found is not None
    assert result.found.host == "127.0.0.23"
    assert result.found.via == "subnet"
    # The named ASIAIR ranks ahead of the NAS, so the decoy may not be opened.
    assert all(step["host"] != "127.0.0.22" or (step["ok"] is False) for step in result.steps)
    assert "127.0.0.5" not in transport.probes
    assert transport.max_inflight <= 32
    assert transport.max_inflight > 1


def test_nothing_found_records_every_step():
    transport = FakeTransport()
    result = discover(_env(transport, gateway="127.0.0.99", mdns_names=[], local_ips=[]))
    assert result.found is None
    assert result.steps
    assert all(set(step) >= {"method", "host", "ok", "detail"} for step in result.steps)


def test_smb_without_an_asiair_share_is_not_a_host():
    transport = FakeTransport({"10.0.0.1": HostBox({"Public": object(), "homes": object()})})
    result = discover(_env(transport, ssid="ASIAIR_X", mdns_names=[], gateway=None, local_ips=[]))
    assert result.found is None
    assert any(not step["ok"] and "not an ASIAIR" in step["detail"] for step in result.steps)


def test_netbios_answer_yields_the_workstation_name():
    from host.asiair.discovery import _nbns_names

    # One name "ASIAIR_7F2A" (15 bytes) plus the suffix and flags, after a tiny header.
    label = b"ASIAIR_7F2A".ljust(15)
    rdata = bytes([1]) + label + b"\x00\x04\x00"
    packet = b"\x00" * 12 + b"\x00" + rdata
    # The parser expects a question and an answer. Feed it the rdata path via a crafted skip.
    # A packet that is only the rdata is too short and yields nothing.
    assert _nbns_names(packet) == []
    question = b"\x12\x34\x00\x00\x00\x01\x00\x01\x00\x00\x00\x00"
    # question name is a pointer-less single empty label, then type/class, then answer pointer, type, class, ttl, rdlength
    body = (
        question
        + b"\x00\x00\x21\x00\x01"
        + b"\xc0\x0c\x00\x21\x00\x01\x00\x00\x00\x00"
        + len(rdata).to_bytes(2, "big")
        + rdata
    )
    assert _nbns_names(body) == ["ASIAIR_7F2A"]


def test_login_failure_is_not_an_asiair(monkeypatch):
    box = HostBox({})
    box.login_error = "guest refused"
    # matching_shares raises SmbLoginError via _login. HostBox.login_error path uses _login.
    transport = FakeTransport({ASIAIR_GATEWAY: box})

    def boom(names):
        raise SmbLoginError("guest refused")

    box.matching_shares = boom
    result = discover(_env(transport, ssid="ASIAIR_X", mdns_names=[], local_ips=[]))
    assert result.found is None
    assert any("SMB login failed" in step["detail"] for step in result.steps)


def test_station_mode_tries_asiair_names_and_does_not_wait_on_bonjour():
    """The TUF's ASIAIR answered asiair.local and asiair.lan. _smb._tcp did not."""
    env = DiscoveryEnv(transport=RealTransport())
    assert env.mdns_names[:2] == ["asiair.local", "asiair.lan"]
    assert env.bonjour_timeout_s == 0
    assert RealTransport().bonjour(0) == []
