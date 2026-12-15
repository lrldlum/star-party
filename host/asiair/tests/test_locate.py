"""Each discovery step, using documentation addresses only."""

from __future__ import annotations

import hashlib
import json
import time

import pytest

from host.asiair.copying import pull_resumable, verify_local_copy
from host.asiair.errors import SmbLinkError, SmbTimeoutError
from host.asiair.locate import (
    candidate_ips,
    confirmed_scan,
    first_reachable,
    live_plan,
    mac_for_ip,
    parse_neighbors,
    scan_subnet,
)
from host.asiair.locate_live import attach_locator
from host.asiair.tuner import ReadTuner
from host.asiair.windows_equipment import last_device, remember_device

SAVED = "192.0.2.10"
MOVED = "192.0.2.30"
NAMED = "192.0.2.20"
SCANNED = "192.0.2.40"
OTHER = "192.0.2.41"
GATEWAY = "192.0.2.1"
MAC = "00-00-5E-00-53-01"


def test_last_known_ip_is_tried_before_anything_else():
    order = candidate_ips(
        saved_ip=SAVED,
        saved_mac=MAC,
        neighbors={MAC: MOVED},
        name_ips=[NAMED],
        scan_ips=[SCANNED],
        on_hotspot=True,
        gateway=GATEWAY,
    )
    assert [via for _ip, via in order] == ["saved-ip", "mdns", "mac", "scan", "hotspot"]
    assert order[0] == (SAVED, "saved-ip")
    reached = first_reachable(order, lambda ip: ip == SAVED)
    assert reached == (SAVED, "saved-ip")


def test_a_failed_saved_ip_uses_the_resolved_name_not_the_hostname():
    order = candidate_ips(saved_ip=SAVED, name_ips=[NAMED])
    reached = first_reachable(order, lambda ip: ip == NAMED)
    assert reached == (NAMED, "mdns")
    assert all(ip.count(".") == 3 for ip, _via in order)
    assert "asiair.local" not in [ip for ip, _via in order]


def test_a_changed_ip_is_found_from_the_saved_mac():
    text = "\n".join([
        "Interface: 192.0.2.4 --- 0x3",
        f"  {MOVED}           {MAC.lower()}     dynamic",
        "  192.0.2.1           00:00:5e:00:53:ff     dynamic",
        "  incomplete",
    ])
    neighbors = parse_neighbors(text)
    assert neighbors[MAC] == MOVED
    assert mac_for_ip(neighbors, MOVED) == MAC
    # A Get-NetNeighbor style row uses the same two fields.
    assert parse_neighbors(f"{MOVED}  {MAC}")[MAC] == MOVED
    order = candidate_ips(saved_ip=SAVED, saved_mac=MAC, neighbors=neighbors, name_ips=[])
    assert first_reachable(order, lambda ip: ip == MOVED) == (MOVED, "mac")


def test_the_subnet_scan_is_capped_and_a_hit_must_be_an_asiair():
    calls = []

    early = "192.0.2.2"

    def tcp(ip: str) -> bool:
        calls.append(ip)
        time.sleep(0.05)
        return ip in (early, OTHER)

    started = time.monotonic()
    hosts = [f"192.0.2.{i}" for i in range(1, 80)]
    found = confirmed_scan(hosts, tcp, lambda ip: ip == early, workers=4, budget_s=0.35)
    elapsed = time.monotonic() - started
    assert early in found
    assert OTHER not in found
    assert elapsed < 1.5
    assert len(calls) < len(hosts)


def test_hotspot_gateway_is_only_the_last_step(tmp_path):
    off = candidate_ips(saved_ip=SAVED, on_hotspot=False, gateway=GATEWAY)
    assert all(via != "hotspot" for _ip, via in off)
    on = candidate_ips(on_hotspot=True, gateway=GATEWAY)
    assert on[-1] == (GATEWAY, "hotspot")
    steps = []

    def resolve():
        steps.append("mdns")
        return [NAMED]

    def neighbors():
        steps.append("mac")
        return {MAC: MOVED}

    def scan():
        steps.append("scan")
        return [SCANNED]

    plan = list(live_plan(
        saved_ip=SAVED,
        saved_mac=MAC,
        resolve_name=resolve,
        read_neighbors=neighbors,
        scan=scan,
        on_hotspot=True,
        gateway=GATEWAY,
    ))
    assert plan == [SAVED, NAMED, MOVED, SCANNED, GATEWAY]
    assert steps == ["mdns", "mac", "scan"]
    # The user data file keeps the IP and the MAC. A bad MAC is ignored, not stored.
    remember_device(tmp_path, {"host": SAVED, "mac": MAC})
    assert last_device(tmp_path) == {"host": SAVED, "mac": MAC}
    raw = json.loads((tmp_path / "equipment-asiair.json").read_text(encoding="utf-8"))
    assert raw == {"host": SAVED, "mac": MAC}
    remember_device(tmp_path, {"host": MOVED, "mac": "not-a-mac"})
    assert last_device(tmp_path) == {"host": MOVED}


def test_the_live_locator_yields_the_same_order_without_a_hostname(tmp_path):
    class Platform:
        def wifi_ssid(self):
            return "ASIAIR_TEST"

        def default_gateway(self):
            return GATEWAY

        def lan_addresses(self):
            return []

    class Source:
        _root = tmp_path
        _platform = Platform()
        _address = SAVED

        def _call(self, obj, name):
            return getattr(obj, name)()

        def _lan_ips(self):
            return []

    remember_device(tmp_path, {"host": SAVED, "mac": MAC})
    table = f"{MOVED} {MAC}\n"
    scanned = []

    def scan():
        scanned.append("ran")
        return [SCANNED]

    source = Source()
    attach_locator(
        source,
        run_arp=lambda: table,
        resolve=lambda: [NAMED],
        scan=scan,
    )
    # Stop after the saved IP. The scan must not have started.
    plan = source._locate()
    assert next(plan) == SAVED
    assert scanned == []
    assert list(plan)[0] == NAMED
    assert "asiair.local" not in list(source._locate())


def test_a_stalled_6_mib_read_resumes_and_is_checked_before_use(tmp_path):
    stall_at = 6 << 20
    payload = b"S" * (stall_at + 1024)
    spool = tmp_path / "Light_0001.fit"
    opens = {"n": 0}
    sought = []

    class Reader:
        def __init__(self, generation: int):
            self.generation = generation
            self.pos = 0

        def seek(self, offset: int) -> None:
            self.pos = offset
            sought.append(offset)

        def read(self, count: int) -> bytes:
            if self.generation == 0 and self.pos >= stall_at:
                raise SmbTimeoutError("stalled at 6 MiB")
            take = min(count, len(payload) - self.pos)
            chunk = payload[self.pos:self.pos + take]
            self.pos += take
            return chunk

        def close(self) -> None:
            return None

    def open_remote():
        generation = opens["n"]
        opens["n"] += 1
        return Reader(generation)

    rediscovered = []

    def on_reconnect(delay, is_timeout):
        rediscovered.append((delay, is_timeout))

    copied = pull_resumable(
        open_remote,
        spool,
        size=len(payload),
        tuner=ReadTuner(1 << 20),
        backoff_s=[0],
        sleep=lambda _seconds: False,
        on_reconnect=on_reconnect,
        link_retries=3,
    )
    assert rediscovered and rediscovered[0][1] is True
    assert sought == [stall_at]
    assert spool.stat().st_size == len(payload)
    assert copied.sha256 == hashlib.sha256(payload).hexdigest()
    assert copied.resumed is True
    assert verify_local_copy(spool, len(payload)) is None
    # A short file is not a frame. The puller adds it to the stack only after this check passes.
    spool.write_bytes(payload[:1024])
    assert verify_local_copy(spool, len(payload))

    class Short:
        def seek(self, _offset: int) -> None:
            return None

        def read(self, _count: int) -> bytes:
            return b""

        def close(self) -> None:
            return None

    with pytest.raises(SmbLinkError):
        pull_resumable(
            lambda: Short(),
            spool,
            size=len(payload),
            tuner=ReadTuner(1 << 20),
            backoff_s=[0],
            sleep=lambda _seconds: False,
            link_retries=0,
        )


def test_find_worker_uses_puller_order_with_neighbor_fallback(monkeypatch, capsys):
    import ipaddress
    from types import SimpleNamespace
    from host.asiair import locate_live as live, windows_equipment as we

    adapter = we.Adapter(ipaddress.IPv4Interface("192.0.2.50/24"), 1, GATEWAY, 1, True)
    events = []

    def lookup(name, *args):
        events.append(name)
        return [(None, None, None, None, (NAMED if name.endswith("local") else OTHER, 445))]

    monkeypatch.setattr(live, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(live, "ASIAIR_GATEWAY", GATEWAY)
    monkeypatch.setattr(live.socket, "getaddrinfo", lookup)
    monkeypatch.setattr(live, "_arp_command", lambda: events.append("arp") or "")
    monkeypatch.setattr(we, "powershell", lambda cmd, timeout: events.append(cmd.split()[0]) or f"{MOVED} {MAC}")
    monkeypatch.setattr(live, "scan_local", lambda ips: events.append("scan") or [SCANNED])
    monkeypatch.setattr(we, "tcp_open", lambda adapter, host, *a, **kw: events.append(host) or True)
    monkeypatch.setattr(we, "verify", lambda hit: {"host": hit.host} if hit.host == GATEWAY else None)
    we.worker("discover", "", [adapter], "ASIAIR", {"host": SAVED, "mac": MAC})
    assert events == [SAVED, "asiair.local", "asiair.lan", NAMED, OTHER, "arp",
                      "Get-NetNeighbor", MOVED, "scan", SCANNED, GATEWAY]
    assert json.loads(capsys.readouterr().out) == {"host": GATEWAY}
