"""The running host core serves host/web/static at /host/ on a free port."""

from __future__ import annotations

import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import warnings
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def test_core_prefers_the_web_page() -> None:
    saved = list(sys.path)
    try:
        for entry in (str(REPO), str(REPO / "backend")):
            if entry not in sys.path:
                sys.path.insert(0, entry)
        from host.core.app import _static_index, _static_root

        assert _static_root().resolve() == (REPO / "host" / "web" / "static").resolve()
        html = _static_index()
        assert "Connect to ASIAIR" in html
        assert "Open this page with the link the Star Party Host console printed" in html
        assert "__STARPARTY_PORT__" in html
        assert "This host is running on port" not in html
    finally:
        sys.path[:] = saved


def test_core_stubs_serve_the_host_page(tmp_path: Path) -> None:
    assert (REPO / "host" / "core" / "run.py").is_file()
    env = os.environ.copy()
    env["STARPARTY_HOME"] = str(tmp_path)
    env["STARPARTY_PLATFORM"] = "fake"
    env["HOST_STUBS"] = "1"
    env["STARPARTY_PORT"] = "0"
    env["PYTHONUNBUFFERED"] = "1"
    env["STACK_FAKE_CUPY"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(
        [str(REPO), str(REPO / "backend"), env.get("PYTHONPATH", "")]
    )
    proc = subprocess.Popen(
        [sys.executable, "-m", "host.core.run", "--stubs", "--no-browser", "--root", str(tmp_path)],
        cwd=REPO,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    port = 0
    try:
        url = _wait_for_url(proc, timeout=90)
        port = int(url.rsplit(":", 1)[1].split("/", 1)[0])
        assert port > 0
        assert port != 8741
        with urllib.request.urlopen(url, timeout=10) as response:
            body = response.read().decode("utf-8", "replace")
            ctype = response.headers.get("Content-Type", "")
        assert "text/html" in ctype
        assert "Open this page with the link the Star Party Host console printed" in body
        assert "Connect to ASIAIR" in body
        assert f"Listening on port {port}" in body
        css = urllib.request.urlopen(url + "css/host.css", timeout=10)
        assert css.status == 200
        assert css.headers.get("Content-Type", "").startswith("text/css")
        assert b"color-scheme" in css.read()
        script = urllib.request.urlopen(url + "js/app.js", timeout=10)
        assert script.status == 200
        assert "javascript" in script.headers.get("Content-Type", "")
        assert b"/host/api/status" in script.read()
        warnings.warn(
            f"host-web smoke: python -m host.core.run served the web UI at {url}",
            UserWarning,
            stacklevel=1,
        )
    finally:
        _stop(proc)
    if port:
        _assert_port_closed(port)


def _wait_for_url(proc: subprocess.Popen[str], timeout: float) -> str:
    assert proc.stdout is not None
    deadline = time.time() + timeout
    collected = ""
    while time.time() < deadline:
        if proc.poll() is not None:
            rest = proc.stdout.read() or ""
            raise AssertionError("core exited: " + _redact(collected + rest)[-1200:])
        line = proc.stdout.readline()
        if not line:
            time.sleep(0.05)
            continue
        collected += line
        match = re.search(r"http://127\.0\.0\.1:\d+/host/", line)
        if match and "key=" not in line:
            return match.group(0)
    raise AssertionError("core did not print a host URL: " + _redact(collected)[-1200:])


def _redact(text: str) -> str:
    return re.sub(r"key=[^\s&#]+", "key=<redacted>", text)


def _stop(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    os.killpg(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=5)


def _assert_port_closed(port: int) -> None:
    """Nothing is still accepting connections. TIME_WAIT may keep the port unbindable."""
    deadline = time.time() + 3
    while time.time() < deadline:
        sock = socket.socket()
        sock.settimeout(0.2)
        try:
            listening = sock.connect_ex(("127.0.0.1", port)) == 0
        finally:
            sock.close()
        if not listening:
            return
        time.sleep(0.1)
    raise AssertionError("core is still listening")
