"""QA NEW-1, NEW-2, and NEW-7. These fail on 58b0953 and pass after the fix.

NEW-1: host shutdown must stop cloudflared and its process group, including
the metrics listener.
NEW-2: LAN mode must serve HTTP on the chosen address.
NEW-7: Windows stop must kill the job, not only the cloudflared PID.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from host.network.ports import DEFAULT_PORT
from host.network.tests.fakes import free_port

_SHUTDOWN_FAKE = r'''#!/usr/bin/env python3
import json
import os
import socket
import sys
import time

metrics = None
args = sys.argv[1:]
for index, arg in enumerate(args):
    if arg == "--metrics" and index + 1 < len(args):
        metrics = args[index + 1]
pids = os.environ["STARPARTY_TEST_PIDS"]
child = os.fork()
if child == 0:
    while True:
        time.sleep(0.2)
listener = None
if metrics and metrics.startswith("127.0.0.1:"):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    host, port_text = metrics.rsplit(":", 1)
    listener.bind((host, int(port_text)))
    listener.listen(1)
Path = __import__("pathlib").Path
Path(pids).write_text(json.dumps({"parent": os.getpid(), "child": child}), encoding="utf-8")
sys.stderr.write("https://shutdown-test.trycloudflare.com\n")
sys.stderr.flush()
while True:
    time.sleep(0.2)
'''


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _port_accepts(host: str, port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.5)
    try:
        sock.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _wait_until(predicate, timeout: float = 60.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def _route_ip() -> str | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 9))
        ip = sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()
    if not ip or ip.startswith("127."):
        return None
    return ip


def _write_cloudflared(root: Path) -> None:
    path = root / "bin" / "cloudflared"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_SHUTDOWN_FAKE, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


def _host_env(root: Path, port: int) -> dict[str, str]:
    env = os.environ.copy()
    env["STARPARTY_HOME"] = str(root)
    env["STARPARTY_PORT"] = str(port)
    env["STARPARTY_PLATFORM"] = "linux"
    env["STARPARTY_TEST_PIDS"] = str(root / "pids.json")
    env.pop("HOST_STUBS", None)
    return env


def _start_host(root: Path, port: int) -> subprocess.Popen[bytes]:
    assert port != DEFAULT_PORT
    return subprocess.Popen(
        [sys.executable, "-m", "host.core.run", "--root", str(root), "--no-browser"],
        env=_host_env(root, port),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )


def _stop_host(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    try:
        os.kill(proc.pid, signal.SIGTERM)
    except OSError:
        return
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait(timeout=5)


def _session(port: int, root: Path, opener) -> None:
    """Sign in. The host key stays in this function and is not asserted."""
    secret = json.loads((root / "secrets.json").read_text(encoding="utf-8"))["host_key"]
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/host/api/session",
        data=json.dumps({"key": secret}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener.open(request, timeout=5) as response:
        response.read()


def _post_json(port: int, path: str, payload: dict, opener) -> dict:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener.open(request, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


@pytest.mark.skipif(not hasattr(os, "fork"), reason="shutdown test needs fork")
def test_new1_host_shutdown_stops_the_tunnel(tmp_path: Path) -> None:
    port = free_port()
    _write_cloudflared(tmp_path)
    proc = _start_host(tmp_path, port)
    try:
        assert _wait_until(lambda: _port_accepts("127.0.0.1", port), timeout=90)
        jar = urllib.request.HTTPCookieProcessor()
        opener = urllib.request.build_opener(jar)
        _session(port, tmp_path, opener)
        body = _post_json(port, "/host/api/network/tunnel", {"enabled": True}, opener)
        assert body["tunnel"]["state"] in {"starting", "up"}
        pid_path = tmp_path / "pids.json"
        assert _wait_until(pid_path.is_file, timeout=20)
        pids = json.loads(pid_path.read_text(encoding="utf-8"))
        assert _wait_until(lambda: _pid_alive(pids["parent"]) and _pid_alive(pids["child"]))
        metrics = _metrics_port(tmp_path)
        assert metrics is not None
        assert _port_accepts("127.0.0.1", metrics)
        os.kill(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            pytest.fail("host did not exit on SIGTERM")
        assert _wait_until(lambda: not _pid_alive(pids["parent"]), timeout=5)
        assert not _pid_alive(pids["child"])
        assert not _port_accepts("127.0.0.1", metrics)
    finally:
        _stop_host(proc)


@pytest.mark.skipif(not hasattr(os, "fork"), reason="parent-death test needs fork")
def test_new1_parent_death_kills_the_tunnel_group(tmp_path: Path) -> None:
    port = free_port()
    _write_cloudflared(tmp_path)
    proc = _start_host(tmp_path, port)
    try:
        assert _wait_until(lambda: _port_accepts("127.0.0.1", port), timeout=90)
        jar = urllib.request.HTTPCookieProcessor()
        opener = urllib.request.build_opener(jar)
        _session(port, tmp_path, opener)
        _post_json(port, "/host/api/network/tunnel", {"enabled": True}, opener)
        pid_path = tmp_path / "pids.json"
        assert _wait_until(pid_path.is_file, timeout=20)
        pids = json.loads(pid_path.read_text(encoding="utf-8"))
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait(timeout=5)
        assert _wait_until(lambda: not _pid_alive(pids["parent"]), timeout=5)
        assert not _pid_alive(pids["child"])
    finally:
        _stop_host(proc)


def test_new2_lan_mode_serves_the_chosen_address(tmp_path: Path) -> None:
    lan_ip = _route_ip()
    if lan_ip is None:
        pytest.skip("no non-loopback IPv4 on this machine")
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind((lan_ip, 0))
    except OSError:
        pytest.skip(f"cannot bind {lan_ip}")
    finally:
        probe.close()
    port = free_port()
    proc = _start_host(tmp_path, port)
    try:
        assert _wait_until(lambda: _port_accepts("127.0.0.1", port), timeout=90)
        jar = urllib.request.HTTPCookieProcessor()
        opener = urllib.request.build_opener(jar)
        _session(port, tmp_path, opener)
        turned_on = _post_json(
            port, "/host/api/network/lan", {"enabled": True, "address": lan_ip}, opener
        )
        assert turned_on["lan"]["chosen"] == lan_ip
        assert _wait_until(lambda: _port_accepts(lan_ip, port), timeout=5)
        with urllib.request.urlopen(f"http://{lan_ip}:{port}/host/api/health", timeout=5) as response:
            health = json.loads(response.read().decode("utf-8"))
        assert health["ok"] is True
        assert health["network"]["port"] == port
        _post_json(port, "/host/api/network/lan", {"enabled": False}, opener)
        assert _wait_until(lambda: not _port_accepts(lan_ip, port), timeout=5)
        assert _port_accepts("127.0.0.1", port)
    finally:
        _stop_host(proc)


def test_new7_windows_stop_kills_the_job() -> None:
    from host.network import tunnel as tunnel_mod

    killed: list[object] = []

    def kill_job(job: object) -> bool:
        killed.append(job)
        return True

    tunnel_mod._terminate_job = kill_job  # type: ignore[attr-defined]
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        tunnel_mod._remember_job(proc, "job-handle")
        tunnel_mod._terminate_windows(proc)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
    assert killed == ["job-handle"]


def _metrics_port(root: Path) -> int | None:
    # The fake records nothing; read the listener by scanning the pid file's sibling
    # is unnecessary. The metrics port is whatever the fake bound. Parse pids only.
    # The host does not print it. Ask the process command line.
    pid_path = root / "pids.json"
    if not pid_path.is_file():
        return None
    parent = json.loads(pid_path.read_text(encoding="utf-8"))["parent"]
    try:
        cmdline = Path(f"/proc/{parent}/cmdline").read_bytes().replace(b"\x00", b" ").decode()
    except OSError:
        return None
    marker = "--metrics 127.0.0.1:"
    if marker not in cmdline:
        return None
    return int(cmdline.split(marker, 1)[1].split()[0])
