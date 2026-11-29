"""Status-port override. These tests never bind 8741 or 8742.

Fail-before: a taken port used to exit with "Close the other Star Party uploader"
and did not name STARPARTY_UPLOADER_PORT. The assertion below failed on that message.
"""

from __future__ import annotations

import socket
import time

import pytest

from host.uploader.http_uploader import create_uploader
from host.uploader.tests.fake_platform import FakePlatform

FORBIDDEN = {8741, 8742}


def _free_port() -> int:
    for _ in range(30):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
        sock.close()
        if port not in FORBIDDEN:
            return port
    raise RuntimeError("could not find a free test port")


def test_port_in_use_fails_within_5s_and_names_the_env_var(tmp_path):
    port = _free_port()
    assert port not in FORBIDDEN
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    holder.bind(("127.0.0.1", port))
    holder.listen(1)
    uploader = create_uploader(tmp_path / "uploader", FakePlatform(tmp_path), {"uploader": {}})
    started = time.monotonic()
    try:
        with pytest.raises(SystemExit) as exc:
            uploader.open_page(port)
    finally:
        holder.close()
        uploader.stop()
    assert time.monotonic() - started < 5
    message = str(exc.value)
    assert "STARPARTY_UPLOADER_PORT" in message
    assert str(port) in message
    assert uploader.port not in FORBIDDEN or uploader._httpd is None


def test_precedence_env_then_status_port_then_8742():
    from host.uploader.ports import PortError, resolve_status_port

    assert resolve_status_port({}) == 8742
    assert resolve_status_port({"uploader": {"status_port": None}}) == 8742
    assert resolve_status_port({"uploader": {"status_port": 2345}}) == 2345
    assert resolve_status_port({"uploader": {"status_port": 2345}}, {"STARPARTY_UPLOADER_PORT": ""}) == 2345
    assert resolve_status_port({"uploader": {"status_port": 2345}}, {"STARPARTY_UPLOADER_PORT": "   "}) == 2345
    assert resolve_status_port({"uploader": {"status_port": 2345}}, {"STARPARTY_UPLOADER_PORT": "3456"}) == 3456
    assert resolve_status_port({}, {"STARPARTY_UPLOADER_PORT": "3456"}) == 3456
    with pytest.raises(PortError) as exc:
        resolve_status_port({"uploader": {"status_port": 2345}}, {"STARPARTY_UPLOADER_PORT": "nope"})
    assert "STARPARTY_UPLOADER_PORT" in str(exc.value)
    assert "8742" not in str(exc.value)


def test_blocking_bind_returns_within_5s_and_names_the_env_var():
    from host.uploader.ports import PortError, bind_status_socket

    def stuck(host: str, port: int, timeout_s: float) -> socket.socket:
        time.sleep(30)
        raise OSError("still busy")

    started = time.monotonic()
    with pytest.raises(PortError) as exc:
        bind_status_socket(25000, timeout_s=0.4, opener=stuck)
    assert time.monotonic() - started < 5
    assert "STARPARTY_UPLOADER_PORT" in str(exc.value)
    assert "25000" in str(exc.value)


def test_open_page_uses_env_and_not_the_default_ports(tmp_path, monkeypatch):
    port = _free_port()
    monkeypatch.setenv("STARPARTY_UPLOADER_PORT", str(port))
    uploader = create_uploader(
        tmp_path / "uploader",
        FakePlatform(tmp_path),
        {"uploader": {"status_port": 2345}},
    )
    try:
        uploader.open_page()
        assert uploader.port == port
        assert uploader.port not in FORBIDDEN
        assert uploader._httpd.server_address[0] == "127.0.0.1"
    finally:
        uploader.stop()
