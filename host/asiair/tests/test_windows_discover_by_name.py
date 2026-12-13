"""Find my ASIAIR also asks the Windows resolver for asiair.local (documentation addresses, no network)."""
import ipaddress

from host.asiair import windows_equipment as we


def test_candidates_include_the_windows_resolver_hit(monkeypatch):
    adapter = we.Adapter(ipaddress.IPv4Interface("192.0.2.50/24"), 3, "192.0.2.1", 25, True)
    for name in ("broadcast", "mdns", "sweep"):
        monkeypatch.setattr(we, name, lambda *a, **k: [])
    monkeypatch.setattr(we, "tcp_open", lambda *a, **k: False)
    monkeypatch.setattr(we, "locally_resolved", lambda name, adapters: "192.0.2.77" if name == "asiair.local" else None)
    hits = we.candidates(adapter, None)
    assert [(h.host, h.named) for h in hits] == [("192.0.2.77", True)]


def test_resolver_hits_outside_the_adapter_are_ignored(monkeypatch):
    adapter = we.Adapter(ipaddress.IPv4Interface("192.0.2.50/24"), 3, "", 25, True)
    for name in ("broadcast", "mdns", "sweep"):
        monkeypatch.setattr(we, name, lambda *a, **k: [])
    monkeypatch.setattr(we, "tcp_open", lambda *a, **k: False)
    monkeypatch.setattr(we, "locally_resolved", lambda name, adapters: None)
    assert we.candidates(adapter, None) == []
