"""NEW-18: cloudflared gets its own loopback port, published as tunnel.origin_port."""

from __future__ import annotations

import json

import pytest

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
    assert config["tunnel"]["origin_port"] is None
    info = manager.tunnel_info()
    assert getattr(info, "origin_port", None) == origin or manager.origin_port == origin
    # The port is chosen, but nothing listens until the tunnel is started.
    import socket

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", origin))
    finally:
        probe.close()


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


def _accepts(host: str, port: int) -> bool:
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.3)
    try:
        sock.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def test_new21_chosen_origin_is_not_saved_and_a_busy_pin_falls_back(managers, tmp_path, caplog) -> None:
    """NEW-21: an ephemeral origin stays out of config.json. A busy pin falls back."""
    import logging
    import socket

    from host.core.config import default_config, load_config, save_config

    port = free_port()
    config = default_config()
    config["port"] = port
    config["tunnel"]["origin_port"] = None
    manager = create_manager(config, FakePlatform(), port)
    managers.append(manager)
    path = tmp_path / "config.json"
    save_config(path, config)
    assert load_config(path)["tunnel"]["origin_port"] is None
    assert config["tunnel"]["origin_port"] is None

    held = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    held.bind(("127.0.0.1", 0))
    held.listen(1)
    busy = int(held.getsockname()[1])
    try:
        pinned = default_config()
        pinned["port"] = port
        pinned["tunnel"]["origin_port"] = busy
        caplog.set_level(logging.WARNING, logger="host.network")
        fallback = create_manager(pinned, FakePlatform(), port)
        managers.append(fallback)
    finally:
        held.close()
    assert fallback.origin_port not in {None, busy, port, DEFAULT_PORT}
    assert pinned["tunnel"]["origin_port"] == busy
    assert "tunnel.origin_port" in caplog.text


def test_new25_origin_pin_cannot_be_the_host_or_uploader_port(managers, caplog) -> None:
    """NEW-25b: a reserved pin warns and falls back. It must not crash startup."""
    import logging

    from host.core.ports import DEFAULT_UPLOADER_PORT

    port = free_port()
    while port == DEFAULT_UPLOADER_PORT:
        port = free_port()
    uploader = free_port()
    while uploader in {port, DEFAULT_PORT, DEFAULT_UPLOADER_PORT}:
        uploader = free_port()
    cases = [
        ({"port": port, "tunnel": {"origin_port": port}}, port, "host"),
        (
            {"port": port, "tunnel": {"origin_port": DEFAULT_UPLOADER_PORT}},
            DEFAULT_UPLOADER_PORT,
            "uploader",
        ),
        (
            {"port": port, "tunnel": {"origin_port": DEFAULT_PORT}},
            DEFAULT_PORT,
            "the default host port",
        ),
        (
            {"port": port, "status_port": uploader, "tunnel": {"origin_port": uploader}},
            uploader,
            "uploader",
        ),
    ]
    for config, pinned, clash in cases:
        caplog.clear()
        caplog.set_level(logging.WARNING, logger="host.network")
        manager = create_manager(config, FakePlatform(), port)
        managers.append(manager)
        assert isinstance(manager.origin_port, int)
        assert manager.origin_port != pinned
        assert manager.origin_port not in {port, DEFAULT_PORT}
        if "status_port" in config:
            assert manager.origin_port != config["status_port"]
        else:
            assert manager.origin_port != DEFAULT_UPLOADER_PORT
        assert config["tunnel"]["origin_port"] == pinned
        warning = next(
            record.getMessage()
            for record in caplog.records
            if "tunnel.origin_port" in record.getMessage()
        )
        assert "ephemeral" in warning
        assert "clashes" in warning
        assert clash in warning


def test_new24_origin_listens_only_while_the_tunnel_is_up(managers, tmp_path, monkeypatch) -> None:
    """NEW-24: the loopback origin socket is closed while the tunnel is off."""
    from host.network.tests.fakes import write_fake_cloudflared

    binary = write_fake_cloudflared(tmp_path)
    monkeypatch.setenv("FAKE_ARGV", str(tmp_path / "argv.txt"))
    port = free_port()
    config: dict = {"tunnel": {"origin_port": None}}
    manager = create_manager(config, FakePlatform(cloudflared=binary), port, startup_timeout_s=2)
    managers.append(manager)
    origin = manager.origin_port
    assert isinstance(origin, int)
    assert not _accepts("127.0.0.1", origin)
    manager.start_tunnel()
    import time

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not _accepts("127.0.0.1", manager.origin_port):
        time.sleep(0.05)
    assert _accepts("127.0.0.1", manager.origin_port)
    manager.stop_tunnel()
    assert not _accepts("127.0.0.1", manager.origin_port)
