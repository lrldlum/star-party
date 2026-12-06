"""A busy port must fail the process within 5 seconds, including on Windows.

Windows SO_REUSEADDR lets a second listener bind a port that is already in use,
so the check used to pass and the host kept running. The Windows bind uses
SO_EXCLUSIVEADDRUSE instead.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_windows_bind_is_exclusive(monkeypatch):
    import host.core.ports as ports

    recorded = []

    class Sock:
        def settimeout(self, _timeout):
            return None

        def setsockopt(self, _level, opt, _value):
            recorded.append(opt)

        def bind(self, _addr):
            return None

        def listen(self, _backlog):
            return None

        def close(self):
            return None

    monkeypatch.setattr(ports.socket, "socket", lambda *_a, **_k: Sock())
    monkeypatch.setattr(ports.sys, "platform", "win32")
    monkeypatch.setattr(ports.socket, "SO_EXCLUSIVEADDRUSE", 77, raising=False)
    ports._real_open("127.0.0.1", 0, 1.0)
    assert 77 in recorded
    assert ports.socket.SO_REUSEADDR not in recorded


def test_busy_port_exits_within_five_seconds_with_the_exact_message(tmp_path):
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.bind(("127.0.0.1", 0))
    port = holder.getsockname()[1]
    holder.listen(1)
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(ROOT / "backend")])
    env["STARPARTY_PLATFORM"] = "fake"
    env["STARPARTY_PORT"] = str(port)
    env.pop("HOST_MODE", None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "host.core.run", "--root", str(tmp_path), "--no-browser", "--stubs"],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise AssertionError("host did not exit within 5 seconds")
    finally:
        holder.close()
    message = f"Port {port} is in use. Set STARPARTY_PORT or change the port in config.json."
    assert proc.returncode == 1
    assert message in err
    assert "Traceback" not in err
    assert message not in out
