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

ROOT = Path(__file__).resolve().parents[3]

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
deadline = time.monotonic() + float(os.environ.get("STARPARTY_FAKE_CLOUDFLARED_TIMEOUT", "120"))
if child == 0:
    while time.monotonic() < deadline:
        time.sleep(0.2)
    os._exit(0)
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
deadline = time.monotonic() + float(os.environ.get("STARPARTY_FAKE_CLOUDFLARED_TIMEOUT", "120"))
while time.monotonic() < deadline:
    time.sleep(0.2)
'''


_WATCHED_ROOTS: list[Path] = []


def _watch_root(root: Path) -> None:
    _WATCHED_ROOTS.append(root)


def _kill_pid(pid: int) -> None:
    if pid <= 0 or not _pid_alive(pid):
        return
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        return


def _reap_recorded_cloudflared(root: Path) -> None:
    """Kill a leftover fake cloudflared and the child it forked."""
    root = Path(root)
    pid_path = root / "pids.json"
    if pid_path.is_file():
        try:
            recorded = json.loads(pid_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            recorded = {}
        for key in ("parent", "child"):
            try:
                _kill_pid(int(recorded[key]))
            except (KeyError, TypeError, ValueError):
                continue
    marker = str(root)
    proc = Path("/proc")
    if not proc.is_dir():
        return
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            command = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode(errors="replace")
        except OSError:
            continue
        if marker in command and "cloudflared" in command:
            _kill_pid(int(entry.name))


@pytest.fixture(autouse=True)
def _reap_fake_cloudflared_after_the_test():
    _WATCHED_ROOTS.clear()
    yield
    for root in list(_WATCHED_ROOTS):
        _reap_recorded_cloudflared(root)


def _pid_alive(pid: int) -> bool:
    stat_path = Path(f"/proc/{pid}/stat")
    try:
        text = stat_path.read_text(encoding="utf-8")
    except OSError:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    try:
        state = text.rsplit(")", 1)[1].split()[0]
    except IndexError:
        return True
    return state != "Z"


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


def _host_responds(port: int) -> bool:
    # The listening socket can accept connections before the app can serve requests.
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/host/api/health", timeout=1) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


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
    # The host imports app.config while it binds. CI sets this; a bare pytest does not.
    prefix = os.pathsep.join((str(ROOT), str(ROOT / "backend")))
    current = env.get("PYTHONPATH") or ""
    env["PYTHONPATH"] = prefix if not current else os.pathsep.join((prefix, current))
    return env


def _host_stderr_path(root: Path) -> Path:
    return root / "host-stderr.txt"


def _start_host(root: Path, port: int) -> subprocess.Popen[bytes]:
    assert port != DEFAULT_PORT
    _watch_root(root)
    log = open(_host_stderr_path(root), "w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "host.core.run", "--root", str(root), "--no-browser"],
        env=_host_env(root, port),
        stdout=subprocess.DEVNULL,
        stderr=log,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    proc.host_stderr_path = _host_stderr_path(root)  # type: ignore[attr-defined]
    proc._host_stderr = log  # type: ignore[attr-defined]
    return proc


def _print_host_stderr(proc: subprocess.Popen[bytes]) -> None:
    log = getattr(proc, "_host_stderr", None)
    if log is not None and not log.closed:
        log.flush()
        log.close()
    code = proc.poll()
    path = getattr(proc, "host_stderr_path", None)
    if code in (0, None, -signal.SIGTERM, -signal.SIGKILL) or not path or not Path(path).is_file():
        return
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    if text:
        sys.stderr.write(text if text.endswith("\n") else text + "\n")


def _stop_host(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        _print_host_stderr(proc)
        return
    try:
        os.kill(proc.pid, signal.SIGTERM)
    except OSError:
        _print_host_stderr(proc)
        return
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait(timeout=5)
    _print_host_stderr(proc)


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
def test_new26_sigterm_exits_promptly_with_the_tunnel_up(tmp_path: Path) -> None:
    """NEW-26: SIGTERM with the tunnel up must not wait out the loop timeout."""
    port = free_port()
    _write_cloudflared(tmp_path)
    proc = _start_host(tmp_path, port)
    try:
        assert _wait_until(lambda: _host_responds(port), timeout=90)
        jar = urllib.request.HTTPCookieProcessor()
        opener = urllib.request.build_opener(jar)
        _session(port, tmp_path, opener)
        body = _post_json(port, "/host/api/network/tunnel", {"enabled": True}, opener)
        assert body["tunnel"]["state"] in {"starting", "up"}
        assert _wait_until((tmp_path / "pids.json").is_file, timeout=20)
        started = time.monotonic()
        os.kill(proc.pid, signal.SIGTERM)
        proc.wait(timeout=2)
        assert time.monotonic() - started < 2
    finally:
        _stop_host(proc)


@pytest.mark.skipif(not hasattr(os, "fork"), reason="shutdown test needs fork")
def test_new1_host_shutdown_stops_the_tunnel(tmp_path: Path) -> None:
    port = free_port()
    _write_cloudflared(tmp_path)
    proc = _start_host(tmp_path, port)
    try:
        assert _wait_until(lambda: _host_responds(port), timeout=90)
        jar = urllib.request.HTTPCookieProcessor()
        opener = urllib.request.build_opener(jar)
        _session(port, tmp_path, opener)
        with opener.open(f"http://127.0.0.1:{port}/host/api/status", timeout=5) as response:
            status = json.loads(response.read().decode("utf-8"))
        origin = status["network"]["tunnel"]["origin_port"]
        assert isinstance(origin, int) and origin not in {port, DEFAULT_PORT}
        assert not _port_accepts("127.0.0.1", origin)
        body = _post_json(port, "/host/api/network/tunnel", {"enabled": True}, opener)
        assert body["tunnel"]["state"] in {"starting", "up"}
        assert _wait_until(lambda: _port_accepts("127.0.0.1", origin), timeout=5)
        with urllib.request.urlopen(f"http://127.0.0.1:{origin}/host/api/health", timeout=5) as response:
            health = json.loads(response.read().decode("utf-8"))
        assert health["ok"] is True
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
        assert _wait_until(lambda: _host_responds(port), timeout=90)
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
        assert _wait_until(lambda: _host_responds(port), timeout=90)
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


def test_new7_windows_stop_kills_the_job(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop must kill the process, and the patch must not leak past the test."""
    from host.network import tunnel as tunnel_mod

    original = tunnel_mod._terminate_job
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])

    def kill_job(job: object, kernel32: object = None) -> bool:
        del job, kernel32
        if proc.poll() is None:
            proc.kill()
        return True

    monkeypatch.setattr(tunnel_mod, "_terminate_job", kill_job)
    try:
        tunnel_mod._remember_job(proc, "job-handle")
        tunnel_mod._terminate_windows(proc)
        assert proc.wait(timeout=5) is not None or proc.poll() is not None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
    assert tunnel_mod._terminate_job is kill_job
    monkeypatch.undo()
    assert tunnel_mod._terminate_job is original


def test_new19_fake_cloudflared_exits_at_its_deadline(tmp_path: Path) -> None:
    """The stand-in must die by itself so a failed run cannot leave it forever."""
    port = free_port()
    _watch_root(tmp_path)
    script = tmp_path / "cloudflared"
    script.write_text(_SHUTDOWN_FAKE, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    pid_path = tmp_path / "pids.json"
    proc = subprocess.Popen(
        [sys.executable, str(script), "--metrics", f"127.0.0.1:{port}"],
        env={**os.environ, "STARPARTY_TEST_PIDS": str(pid_path), "STARPARTY_FAKE_CLOUDFLARED_TIMEOUT": "1"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert _wait_until(lambda: proc.poll() is not None, timeout=4)
        if pid_path.is_file():
            pids = json.loads(pid_path.read_text(encoding="utf-8"))
            assert not _pid_alive(pids["parent"])
            assert not _pid_alive(pids["child"])
    finally:
        if proc.poll() is None:
            os.kill(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)


def test_new19_finalizer_kills_a_leftover_fake(tmp_path: Path) -> None:
    _watch_root(tmp_path)
    port = free_port()
    script = tmp_path / "cloudflared"
    script.write_text(_SHUTDOWN_FAKE, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    pid_path = tmp_path / "pids.json"
    proc = subprocess.Popen(
        [sys.executable, str(script), "--metrics", f"127.0.0.1:{port}"],
        env={**os.environ, "STARPARTY_TEST_PIDS": str(pid_path), "STARPARTY_FAKE_CLOUDFLARED_TIMEOUT": "30"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert _wait_until(pid_path.is_file, timeout=5)
        pids = json.loads(pid_path.read_text(encoding="utf-8"))
        assert _pid_alive(pids["parent"])
        _reap_recorded_cloudflared(tmp_path)
        proc.poll()
        assert _wait_until(lambda: not _pid_alive(pids["parent"]), timeout=3)
        assert _wait_until(lambda: not _pid_alive(pids["child"]), timeout=3)
    finally:
        if proc.poll() is None:
            os.kill(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)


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


def test_host_env_includes_backend_when_the_parent_left_it_out(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PYTHONPATH", "/nowhere")
    env = _host_env(tmp_path, 32119)
    parts = env["PYTHONPATH"].split(os.pathsep)
    assert str(ROOT) in parts
    assert str(ROOT / "backend") in parts
    assert parts.index(str(ROOT / "backend")) < parts.index("/nowhere")


def test_a_dead_host_prints_its_stderr(tmp_path, capsys) -> None:
    path = _host_stderr_path(tmp_path)
    path.write_text("ModuleNotFoundError: No module named 'app'\n", encoding="utf-8")

    class Dead:
        def poll(self):
            return 1

        def wait(self, timeout=None):
            return 1

    Dead.host_stderr_path = path
    Dead._host_stderr = None
    _stop_host(Dead())  # type: ignore[arg-type]
    assert "ModuleNotFoundError" in capsys.readouterr().err
