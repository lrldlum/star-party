"""Adapter detection without the slow NetAdapter cmdlets (they took 10-25 s on the TUF). Documentation addresses only."""
from types import SimpleNamespace

from host.asiair import windows_equipment as we

ROUTES = """
===========================================================================
IPv4 Route Table
===========================================================================
Active Routes:
Network Destination        Netmask          Gateway       Interface  Metric
          0.0.0.0          0.0.0.0      192.0.2.1      192.0.2.50     35
          0.0.0.0          0.0.0.0      192.0.2.1      192.0.2.50     45
          0.0.0.0          0.0.0.0   198.51.100.1  198.51.100.7     25
===========================================================================
"""


def _ip(ip, prefix):
    return SimpleNamespace(ip=ip, network_prefix=prefix)


def test_default_routes_keep_the_lowest_metric():
    assert we.parse_default_routes(ROUTES) == {"192.0.2.50": ("192.0.2.1", 35), "198.51.100.7": ("198.51.100.1", 25)}


def test_fast_rows_pick_the_physical_wifi_and_drop_virtual_adapters():
    adapters = [
        SimpleNamespace(nice_name="Intel(R) Wi-Fi 6 AX201 160MHz", index=12, ips=[_ip("192.0.2.50", 24), _ip(("fe80::1", 0, 12), 64)]),
        SimpleNamespace(nice_name="vEthernet (WSL (Hyper-V firewall))", index=40, ips=[_ip("198.51.100.7", 20)]),
        SimpleNamespace(nice_name="Software Loopback Interface 1", index=1, ips=[_ip("127.0.0.1", 8)]),
    ]
    rows = we.fast_rows(adapters, ROUTES)
    assert len(rows) == 3  # IPv6 skipped
    picked = we.select_adapters(rows, None)
    assert [str(a.ip.ip) for a in picked] == ["192.0.2.50"]
    assert picked[0].wifi and picked[0].gateway == "192.0.2.1" and picked[0].ip.network.prefixlen == 24


def test_network_uses_the_fast_path_without_powershell(monkeypatch):
    monkeypatch.setattr(we, "fast_rows", lambda: [{"ip": "192.0.2.50", "prefix": 24, "index": 3, "name": "Ethernet",
                                                   "description": "Realtek PCIe GbE", "gateway": "192.0.2.1", "metric": 25, "wifi": False}])
    monkeypatch.setattr(we, "_run", lambda *a, **k: SimpleNamespace(stdout="", returncode=0))
    monkeypatch.setattr(we, "network_powershell", lambda: (_ for _ in ()).throw(AssertionError("PowerShell should not run")))
    adapters, ssid = we.network()
    assert [str(a.ip.ip) for a in adapters] == ["192.0.2.50"] and ssid is None


def test_network_falls_back_to_powershell_when_fast_path_is_empty(monkeypatch):
    monkeypatch.setattr(we, "fast_rows", lambda: [])
    monkeypatch.setattr(we, "_run", lambda *a, **k: SimpleNamespace(stdout="", returncode=0))
    monkeypatch.setattr(we, "network_powershell", lambda: (["fallback"], None))
    assert we.network() == (["fallback"], None)
