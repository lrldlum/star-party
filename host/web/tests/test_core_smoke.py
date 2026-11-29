"""Smoke the real host core when it is on the branch. Skip until then."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import time
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]


def test_core_stubs_serve_the_host_page(tmp_path: Path) -> None:
    if not (REPO / "host" / "core" / "run.py").is_file():
        pytest.skip("core is not on this branch yet")
    env = os.environ.copy()
    env["STARPARTY_HOME"] = str(tmp_path)
    env["STARPARTY_PLATFORM"] = "fake"
    env["HOST_STUBS"] = "1"
    env["PYTHONPATH"] = str(REPO) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.Popen(
        ["python3", "-m", "host.core.run", "--stubs", "--no-browser", "--root", str(tmp_path)],
        cwd=REPO,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    try:
        url = _wait_for_url(proc, timeout=30)
        with urllib.request.urlopen(url, timeout=5) as response:
            body = response.read().decode("utf-8", "replace")
        assert "Open this page with the link the Star Party Host console printed" in body
    finally:
        _stop(proc)


def _wait_for_url(proc: subprocess.Popen[str], timeout: float) -> str:
    assert proc.stdout is not None
    deadline = time.time() + timeout
    collected = ""
    while time.time() < deadline:
        if proc.poll() is not None:
            rest = proc.stdout.read() or ""
            raise AssertionError(_redact(collected + rest)[-1000:])
        line = proc.stdout.readline()
        if not line:
            time.sleep(0.05)
            continue
        collected += line
        match = re.search(r"http://127\.0\.0\.1:\d+/host/?", line)
        if match:
            return match.group(0) if match.group(0).endswith("/") else match.group(0) + "/"
    raise AssertionError("core did not print a host URL: " + _redact(collected)[-1000:])


def _redact(text: str) -> str:
    return re.sub(r"key=[^\s&]+", "key=<redacted>", text)


def _stop(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    os.killpg(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=5)
