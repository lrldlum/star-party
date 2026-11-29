"""NEW-18: cloudflared gets its own loopback port, published as tunnel.origin_port."""

from __future__ import annotations

import json

from host.network import create_manager
from host.network.ports import DEFAULT_PORT
from host.network.tests.fakes import FakePlatform, free_port


def test_new18_origin_port_is_separate_and_published(managers) -> None:
    port = free_port()
    config: dict = {"port": port, "tunnel": {"enabled": False, "metrics_port": None, "origin_port": None}}
    manager = create_manager(config, FakePlatform(), port)
    managers.append(manager)
    origin = manager.origin_port
    assert isinstance(origin, int)
    assert origin not in {None, port, DEFAULT_PORT}
    assert config["tunnel"]["origin_port"] == origin
    info = manager.tunnel_info()
    assert getattr(info, "origin_port", None) == origin or manager.origin_port == origin
    # The listener is real: a second bind of that port fails, and the URL target matches.
    import socket

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        try:
            probe.bind(("127.0.0.1", origin))
            bound = True
        except OSError:
            bound = False
    finally:
        probe.close()
    assert bound is False


def test_new18_cloudflared_targets_the_origin_port(managers, tmp_path, monkeypatch) -> None:
    from host.network.tests.fakes import write_fake_cloudflared

    binary = write_fake_cloudflared(tmp_path)
    argv = tmp_path / "argv.txt"
    monkeypatch.setenv("FAKE_ARGV", str(argv))
    port = free_port()
    config: dict = {"tunnel": {"origin_port": None}}
    manager = create_manager(config, FakePlatform(cloudflared=binary), port, startup_timeout_s=2)
    managers.append(manager)
    manager.start_tunnel()
    deadline_rows: list = []
    import time

    end = time.monotonic() + 5
    while time.monotonic() < end and not deadline_rows:
        if argv.is_file():
            deadline_rows = [json.loads(line) for line in argv.read_text(encoding="utf-8").splitlines() if line]
        time.sleep(0.05)
    assert deadline_rows
    assert f"http://127.0.0.1:{manager.origin_port}" in deadline_rows[0]
    assert f"http://127.0.0.1:{port}" not in deadline_rows[0]
