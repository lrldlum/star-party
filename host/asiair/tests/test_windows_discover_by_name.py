"""Find my ASIAIR also asks the Windows resolver for asiair.local (documentation addresses, no network)."""
import ipaddress

from host.asiair import locate_live, windows_equipment as we


def test_candidates_include_the_windows_resolver_hit(monkeypatch):
    adapter = we.Adapter(ipaddress.IPv4Interface("192.0.2.50/24"), 3, "192.0.2.1", 25, True)
    hits = []
    monkeypatch.setattr(locate_live, "resolved_names", lambda: ["192.0.2.77"])
    monkeypatch.setattr(locate_live, "scan_local", lambda ips: [])
    monkeypatch.setattr(we, "tcp_open", lambda *a, **k: True)
    monkeypatch.setattr(we, "verify", hits.append)
    we.worker("discover", "", [adapter], None)
    assert [(h.host, h.named) for h in hits] == [("192.0.2.77", True)]


def test_resolver_hits_outside_the_adapter_are_ignored(monkeypatch):
    adapter = we.Adapter(ipaddress.IPv4Interface("192.0.2.50/24"), 3, "", 25, True)
    probes = []
    monkeypatch.setattr(locate_live, "resolved_names", lambda: ["198.51.100.77"])
    monkeypatch.setattr(locate_live, "scan_local", lambda ips: [])
    monkeypatch.setattr(we, "tcp_open", lambda adapter, host, *a, **k: probes.append(host))
    we.worker("discover", "", [adapter], None)
    assert not probes
