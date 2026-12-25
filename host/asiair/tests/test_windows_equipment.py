import ipaddress
import json
import socket
import subprocess
from unittest.mock import MagicMock

import pytest

from host.asiair import windows_equipment as equipment
from host.platform import windows_firewall as firewall


def adapter_rows():
    common = dict(prefix=24, wifi=False, gateway="192.0.2.1", index=2)
    return [
        dict(common, ip="192.0.2.4", name="Ethernet", metric=10),
        dict(common, ip="192.0.2.5", name="Wi-Fi", wifi=True, metric=30, index=3, gateway=None),
        *(dict(common, ip="192.0.2.9", name=name, metric=1) for name in
          ["VPN", "Hyper-V", "WSL", "Vast", "Docker", "VirtualBox"]),
    ]


def picked():
    return equipment.select_adapters(adapter_rows(), None)[0]


def test_physical_route_and_hotspot_precedence(monkeypatch):
    assert [str(a.ip.ip) for a in equipment.select_adapters(adapter_rows(), None)] == ["192.0.2.4", "192.0.2.5"]
    assert equipment.select_adapters(adapter_rows(), "ASIAIR_fixture")[0].wifi
    rows = adapter_rows()
    rows[1]["gateway"] = "192.0.2.1"
    monkeypatch.setattr(equipment, "ASIAIR_GATEWAY", "192.0.2.1")
    assert equipment.select_adapters(rows, None)[0].wifi


@pytest.mark.parametrize(("raw", "expected"), [
    (" 192.0.2.10:445 ", "192.0.2.10"),
    ("ASIAIR.local.", "asiair.local"),
    ("rig-1", "rig-1"),
])
def test_manual_address_normalizes(raw, expected):
    assert equipment.manual_address(raw) == expected


@pytest.mark.parametrize("raw", [
    "", "http://asiair.local", "192.0.2.300", "192.0.2.1:80", "192.0.2.1:",
    "fe80::1", "asiair.local/Images", "asiair..local", "-asiair", "0.0.0.0", "255.255.255.255",
])
def test_invalid_manual_address_stops_before_network(raw, monkeypatch):
    monkeypatch.setattr(equipment, "network", lambda: pytest.fail("unexpected network call"))
    assert equipment.request("connect", raw) == {"error": "invalid"}


def test_udp_uses_selected_adapter_and_accepts_only_matching_reply(monkeypatch):
    sock = MagicMock()
    sock.__enter__.return_value = sock
    response = dict(id=37, method="scan_air", code=0,
                    result=dict(ip="192.0.2.10", model="Plus", name="ASIAIR Plus"))
    sock.recvfrom.side_effect = [
        (json.dumps(dict(response, id=13)).encode(), ("192.0.2.10", 4720)),
        (json.dumps(response).encode(), ("198.51.100.10", 4720)),
        (json.dumps(response).encode(), ("192.0.2.10", 4720)),
        TimeoutError,
    ]
    monkeypatch.setattr(equipment.socket, "socket", lambda *_: sock)
    monkeypatch.setattr(equipment.secrets, "randbelow", lambda _: 37)
    assert equipment.broadcast(picked()) == [equipment.Candidate("192.0.2.10", "ASIAIR Plus", True)]
    sock.bind.assert_called_once_with(("192.0.2.4", 0))
    packet, destination = sock.sendto.call_args.args
    assert destination == ("192.0.2.255", 4720)
    assert json.loads(packet)["method"] == "scan_air"
    sock.__exit__.assert_called_once()


def test_sweep_bounds_hosts_and_checks_api_with_smb(monkeypatch):
    connect = MagicMock()
    calls = []

    def dial(target, *, timeout, source_address):
        calls.append(target)
        assert timeout <= 0.6 and source_address == ("192.0.2.4", 0)  # Dec 13: Wi-Fi ASIAIR needs > 0.2 s
        if target[0] != "192.0.2.10":
            raise TimeoutError
        return connect

    monkeypatch.setattr(socket, "create_connection", dial)
    monkeypatch.setattr(equipment, "netbios_names", lambda *_args, **_kwargs: [])
    assert equipment.sweep(picked()) == [equipment.Candidate("192.0.2.10", api=True)]
    assert len(calls) == 253 * 3
    assert all(ipaddress.IPv4Address(host) in ipaddress.IPv4Network("192.0.2.0/24") for host, _ in calls)
    assert connect.__exit__.call_count == 3


def test_timed_out_worker_keeps_verified_results(monkeypatch):
    monkeypatch.setattr(equipment, "network", lambda: ([picked()], None))
    seen = {}

    class Proc:
        def communicate(self, input=None, timeout=None):
            # Dec 13: a real ASIAIR login takes 5-11 s, so the budget is up to 30 s.
            if timeout is not None:
                seen["timeout"] = timeout
                raise subprocess.TimeoutExpired("worker", timeout, output=b'{"host":"192.0.2.10","name":"ASIAIR"}\n{')
            return b'{"host":"192.0.2.10","name":"ASIAIR"}\n{', b""

        def kill(self):
            seen["killed"] = True

        def poll(self):
            return None

    monkeypatch.setattr(equipment.subprocess, "Popen", lambda *args, **kwargs: Proc())
    assert equipment.request("discover") == {"devices": [{"host": "192.0.2.10", "name": "ASIAIR"}]}
    assert seen["timeout"] <= 30
    assert seen["killed"] is True


def test_wrong_network_and_unavailable_storage_are_distinct(monkeypatch, capsys):
    def resolve(host, *_args):
        return [("", "", "", "", (host, 445))]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(equipment, "tcp_open", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(equipment, "verify", lambda *_args, **_kwargs: None)
    equipment.worker("connect", "198.51.100.10", [picked()], None)
    assert json.loads(capsys.readouterr().out) == {"error": "wrong_network"}
    equipment.worker("connect", "192.0.2.10", [picked()], None)
    assert json.loads(capsys.readouterr().out) == {"error": "shares"}


def test_tcp_probe_tries_three_times_for_about_one_and_a_half_seconds():
    seen = []

    def open_fn(_adapter, host, _port, timeout=0):
        seen.append((host, timeout))
        return len(seen) == 3

    assert equipment.tcp_probe(picked(), "192.0.2.10", 445, open_fn=open_fn) is True
    assert seen == [("192.0.2.10", 1.5), ("192.0.2.10", 1.5), ("192.0.2.10", 1.5)]


def test_a_name_falls_back_to_the_system_resolver_after_the_first_address_misses(capsys, monkeypatch):
    monkeypatch.setattr(equipment, "mdns", lambda *_args, **_kwargs: [equipment.Candidate("192.0.2.14")])
    monkeypatch.setattr(equipment, "locally_resolved", lambda *_args, **_kwargs: "192.0.2.20")

    def probe(_adapter, host, _port):
        return host == "192.0.2.20"

    monkeypatch.setattr(equipment, "tcp_probe", probe)
    monkeypatch.setattr(equipment, "verify", lambda hit, manual=False: {"host": hit.host, "name": "ASIAIR"})
    equipment.worker("connect", "asiair.local", [picked()], None)
    assert json.loads(capsys.readouterr().out) == {"host": "192.0.2.20", "name": "ASIAIR"}


def test_remembers_only_the_verified_address(tmp_path):
    assert equipment.last_device(tmp_path) is None
    equipment.remember_device(tmp_path, {"host": "192.0.2.10", "name": "ASIAIR"})
    assert equipment.last_device(tmp_path) == {"host": "192.0.2.10"}
    assert [item.name for item in tmp_path.iterdir()] == ["equipment-asiair.json"]


def test_firewall_distinguishes_explicit_repair_from_managed_policy(monkeypatch):
    windows = MagicMock(side_effect=["managed", "firewall", "", ""])
    monkeypatch.setattr(equipment, "powershell", windows)
    assert firewall.repair() is False
    assert windows.call_count == 1
    assert firewall.repair() is True
    assert "-Verb RunAs" in windows.call_args_list[2].args[0]


def test_default_inbound_policy_is_not_evidence_of_a_block():
    assert "DefaultInboundAction" not in firewall.CHECK
    assert firewall.CHECK.count("$needsAllow = $true") == 1
    assert firewall.CHECK.index("$rule.Action -eq 'Block'") < firewall.CHECK.index("$needsAllow = $true")
