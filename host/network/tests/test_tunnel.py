"""Quick-tunnel manager against a fake cloudflared executable."""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from pathlib import Path

import pytest

from host.network import create_manager
from host.network.ports import DEFAULT_PORT
from host.network.tests.fakes import (
    FakePlatform,
    Lan,
    free_port,
    write_fake_cloudflared,
)
from host.network.tunnel import backoff_seconds


class ScriptedClock:
    """Records backoff sleeps and blocks until ``release`` or cancel."""

    def __init__(self) -> None:
        self.slept: list[float] = []
        self._release = threading.Event()

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float, cancel: threading.Event | None = None) -> None:
        self.slept.append(float(seconds))
        while True:
            if cancel is not None and cancel.is_set():
                return
            if self._release.wait(0.02):
                self._release.clear()
                return

    def release(self) -> None:
        self._release.set()


def _wait_until(predicate, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(0.01)
    raise AssertionError(f"timed out, last={last!r}")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _port_free(port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _argv(path: Path) -> list[list[str]]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    ]


@pytest.fixture
def fake_env(tmp_path, monkeypatch):
    binary = write_fake_cloudflared(tmp_path)
    argv = tmp_path / "argv.txt"
    monkeypatch.setenv("FAKE_ARGV", str(argv))
    monkeypatch.delenv("STARPARTY_PORT", raising=False)
    return binary, argv


def test_backoff_sequence_caps_at_sixty() -> None:
    assert backoff_seconds(1) == 2
    assert [backoff_seconds(n) for n in range(1, 6)] == [2, 4, 8, 16, 32]
    assert backoff_seconds(6) == 60
    assert backoff_seconds(10) == 60


def test_missing_binary_is_an_error_and_does_not_download(managers) -> None:
    port = free_port()
    platform = FakePlatform()
    manager = create_manager({"port": port}, platform, port)
    managers.append(manager)
    info = manager.start_tunnel()
    assert info.state == "error"
    assert info.error == "cloudflared is not installed. Run setup again."
    assert info.url is None
    assert platform.downloads == 0
    assert manager.tunnel_pid is None


def test_url_on_stderr_becomes_up_and_logs_only_the_url(
    managers, fake_env, caplog
) -> None:
    binary, argv = fake_env
    port = free_port()
    platform = FakePlatform(cloudflared=binary)
    manager = create_manager({"port": port}, platform, port, startup_timeout_s=2)
    managers.append(manager)
    caplog.set_level(logging.INFO, logger="host.network")
    info = manager.start_tunnel()
    assert info.state in {"starting", "up"}
    _wait_until(lambda: manager.tunnel_info().state == "up")
    ready = manager.tunnel_info()
    url = "https://alpha-beta.trycloudflare.com"
    assert ready.url == url
    assert ready.restarts == 0
    rows = _argv(argv)
    assert len(rows) == 1
    assert rows[0][1:] == [
        "tunnel",
        "--no-autoupdate",
        "--url",
        f"http://127.0.0.1:{manager.origin_port}",
        "--metrics",
        f"127.0.0.1:{manager.metrics_port}",
    ]
    assert manager.origin_port not in {None, port, DEFAULT_PORT}
    assert manager.metrics_port not in {None, port, manager.origin_port}
    assert "SECRET-DO-NOT-LOG" not in caplog.text
    assert url in caplog.text
    assert platform.downloads == 0
    manager.start_tunnel()
    assert len(_argv(argv)) == 1


def test_url_on_stdout_is_parsed(managers, fake_env, monkeypatch) -> None:
    binary, _argv_path = fake_env
    monkeypatch.setenv("FAKE_MODE", "stdout-url")
    monkeypatch.setenv("FAKE_URL", "https://from-stdout.trycloudflare.com")
    port = free_port()
    manager = create_manager(
        {"port": port}, FakePlatform(cloudflared=binary), port, startup_timeout_s=2
    )
    managers.append(manager)
    manager.start_tunnel()
    info = _wait_until(
        lambda: manager.tunnel_info().state == "up" and manager.tunnel_info()
    )
    assert info.url == "https://from-stdout.trycloudflare.com"


def test_start_is_nonblocking(managers, fake_env, monkeypatch, tmp_path) -> None:
    binary, _argv_path = fake_env
    ready = tmp_path / "ready"
    monkeypatch.setenv("FAKE_MODE", "delay")
    monkeypatch.setenv("FAKE_DELAY", "0.5")
    monkeypatch.setenv("FAKE_READY", str(ready))
    port = free_port()
    manager = create_manager(
        {"port": port}, FakePlatform(cloudflared=binary), port, startup_timeout_s=2
    )
    managers.append(manager)
    started = time.monotonic()
    info = manager.start_tunnel()
    elapsed = time.monotonic() - started
    assert elapsed < 0.4
    assert info.state == "starting"
    assert not ready.exists()
    _wait_until(lambda: manager.tunnel_info().state == "up")


def test_silence_is_an_error_after_the_injected_timeout(
    managers, fake_env, monkeypatch
) -> None:
    binary, argv = fake_env
    monkeypatch.setenv("FAKE_MODE", "silent")
    port = free_port()
    manager = create_manager(
        {"port": port}, FakePlatform(cloudflared=binary), port, startup_timeout_s=0.4
    )
    managers.append(manager)
    started = time.monotonic()
    manager.start_tunnel()
    info = _wait_until(
        lambda: manager.tunnel_info().state == "error" and manager.tunnel_info()
    )
    elapsed = time.monotonic() - started
    assert elapsed < 5
    assert info.error == "The tunnel did not start. Check the internet connection."
    assert info.url is None
    assert info.restarts == 0
    time.sleep(0.3)
    assert manager.tunnel_info().state == "error"
    assert manager.tunnel_info().restarts == 0
    pid_rows = _argv(argv)
    assert pid_rows
    # The fake was started and then killed. Nothing is still running.
    assert manager.tunnel_pid is None


def test_unexpected_exit_restarts_with_backoff_and_a_new_url(
    managers, fake_env, monkeypatch, tmp_path
) -> None:
    binary, _argv_path = fake_env
    monkeypatch.setenv("FAKE_MODE", "restart")
    monkeypatch.setenv("FAKE_STATE", str(tmp_path / "count"))
    monkeypatch.setenv("FAKE_URL2", "https://second-run.trycloudflare.com")
    clock = ScriptedClock()
    port = free_port()
    manager = create_manager(
        {"port": port},
        FakePlatform(cloudflared=binary),
        port,
        clock=clock,
        startup_timeout_s=2,
    )
    managers.append(manager)
    manager.start_tunnel()
    _wait_until(lambda: clock.slept[:1] == [2.0])
    assert manager.backoff_waits == [2.0]
    assert manager.tunnel_info().restarts == 1
    clock.release()
    info = _wait_until(
        lambda: manager.tunnel_info().state == "up" and manager.tunnel_info()
    )
    assert info.url == "https://second-run.trycloudflare.com"
    assert info.restarts == 1


def test_exit_loop_uses_the_backoff_sequence(managers, fake_env, monkeypatch) -> None:
    binary, _argv_path = fake_env
    monkeypatch.setenv("FAKE_MODE", "exit")
    clock = ScriptedClock()
    port = free_port()
    manager = create_manager(
        {"port": port},
        FakePlatform(cloudflared=binary),
        port,
        clock=clock,
        startup_timeout_s=2,
    )
    managers.append(manager)
    manager.start_tunnel()
    _wait_until(lambda: clock.slept[:1] == [2.0])
    clock.release()
    _wait_until(lambda: clock.slept[:2] == [2.0, 4.0])
    clock.release()
    _wait_until(lambda: clock.slept[:3] == [2.0, 4.0, 8.0])
    manager.stop_tunnel()
    assert manager.tunnel_info().state == "off"
    assert manager.tunnel_pid is None


@pytest.mark.skipif(not hasattr(os, "fork"), reason="process-group test needs fork")
def test_stop_kills_the_process_tree_and_frees_the_port(
    managers, fake_env, monkeypatch, tmp_path
) -> None:
    binary, _argv_path = fake_env
    monkeypatch.setenv("FAKE_MODE", "tree")
    port_file = tmp_path / "listen.txt"
    monkeypatch.setenv("FAKE_PORT_FILE", str(port_file))
    port = free_port()
    manager = create_manager(
        {"port": port}, FakePlatform(cloudflared=binary), port, startup_timeout_s=2
    )
    managers.append(manager)
    manager.start_tunnel()
    _wait_until(lambda: manager.tunnel_info().state == "up")
    # The child creates the file, then writes "<pid> <port>". exists() can
    # win the race and see an empty file.
    _wait_until(lambda: len(port_file.read_text(encoding="utf-8").split()) == 2 if port_file.exists() else False)
    child_pid_text, listen_port_text = port_file.read_text(encoding="utf-8").split()
    child_pid = int(child_pid_text)
    listen_port = int(listen_port_text)
    parent_pid = manager.tunnel_pid
    assert parent_pid is not None
    assert _pid_alive(parent_pid)
    assert _pid_alive(child_pid)
    assert not _port_free(listen_port)
    metrics = manager.metrics_port
    manager.stop_tunnel()
    assert manager.tunnel_info().state == "off"
    assert manager.tunnel_pid is None
    assert not _pid_alive(parent_pid)
    assert not _pid_alive(child_pid)
    assert _port_free(listen_port)
    if metrics is not None:
        assert _port_free(metrics)


def test_pinned_metrics_port_is_passed_through(managers, fake_env) -> None:
    binary, argv = fake_env
    port = free_port()
    metrics = free_port()
    while metrics == port:
        metrics = free_port()
    manager = create_manager(
        {"port": port, "tunnel": {"metrics_port": metrics}},
        FakePlatform(cloudflared=binary),
        port,
        startup_timeout_s=2,
    )
    managers.append(manager)
    manager.start_tunnel()
    _wait_until(lambda: manager.tunnel_info().state == "up")
    rows = _argv(argv)
    assert f"127.0.0.1:{metrics}" in rows[0]
    assert manager.metrics_port == metrics


def test_busy_metrics_port_fails_quickly_and_does_not_spawn(managers, fake_env) -> None:
    binary, argv = fake_env
    port = free_port()
    held = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    held.bind(("127.0.0.1", 0))
    held.listen(1)
    metrics = int(held.getsockname()[1])
    manager = create_manager(
        {"port": port, "tunnel": {"metrics_port": metrics}},
        FakePlatform(cloudflared=binary),
        port,
    )
    managers.append(manager)
    try:
        started = time.monotonic()
        info = manager.start_tunnel()
        elapsed = time.monotonic() - started
    finally:
        held.close()
    assert elapsed < 5
    assert info.state == "error"
    assert info.error == f"Metrics port {metrics} is in use."
    assert _argv(argv) == []
    assert manager.tunnel_pid is None


def test_invite_links_for_lan_only_tunnel_only_and_both(managers, fake_env) -> None:
    binary, _argv_path = fake_env
    port = free_port()
    platform = FakePlatform(
        [Lan("192.168.1.20", "eth0")],
        cloudflared=binary,
    )
    manager = create_manager({"port": port}, platform, port, startup_timeout_s=2)
    managers.append(manager)
    token = "spi_exampletoken"
    assert manager.invite_links(token) == {"lan": None, "tunnel": None}

    manager.set_lan_mode(True)
    assert manager.invite_links(token) == {
        "lan": f"http://192.168.1.20:{port}/join?invite={token}",
        "tunnel": None,
    }
    manager.set_lan_mode(False)
    manager.start_tunnel()
    _wait_until(lambda: manager.tunnel_info().state == "up")
    url = manager.tunnel_info().url
    assert manager.invite_links(token) == {
        "lan": None,
        "tunnel": f"{url}/join?invite={token}",
    }
    manager.set_lan_mode(True)
    assert manager.invite_links(token) == {
        "lan": f"http://192.168.1.20:{port}/join?invite={token}",
        "tunnel": f"{url}/join?invite={token}",
    }


def test_tunnel_enabled_in_config_does_not_start_by_itself(managers, fake_env) -> None:
    binary, argv = fake_env
    port = free_port()
    manager = create_manager(
        {"port": port, "tunnel": {"enabled": True}},
        FakePlatform(cloudflared=binary),
        port,
    )
    managers.append(manager)
    assert manager.tunnel_info().state == "off"
    assert _argv(argv) == []


def test_hints_are_text_only(managers) -> None:
    port = free_port()
    platform = FakePlatform()
    manager = create_manager({"port": port}, platform, port)
    managers.append(manager)
    hints = manager.hints()
    assert (
        hints["firewall"] == f"Allow Star Party Host on private networks (port {port})."
    )
    assert hints["local_network"] is None
    assert platform.hint_ports == [port]
    assert platform.downloads == 0
    assert manager.tunnel_pid is None
