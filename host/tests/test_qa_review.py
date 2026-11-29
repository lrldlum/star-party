"""QA review of core (a37d340): flush, limits, disk, upload cap, tunnel rate, secrets."""

from __future__ import annotations

import io
import os
import queue
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from host.core.app import build_state, create_app
from host.core.config import default_config, save_config
from host.core.disk import DiskMonitor
from host.core.secrets import SecretError, load_or_create_secrets
from host.core.stubs import StubAsiairSource, StubUploader
from host.platform.fake import FakePlatform


def test_start_lines_are_flushed(tmp_path):
    """The URLs must reach a pipe before the process exits.

    A pipe is block-buffered, so print() without flush stays invisible while
    the server is still running. This runs in a child so importing the backend
    app does not steal logging from later tests.
    """
    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(root), str(root / "backend")])
    env["STARPARTY_PLATFORM"] = "fake"
    env["STARPARTY_PORT"] = "0"
    proc = subprocess.Popen(
        [sys.executable, "-m", "host.core.run", "--root", str(tmp_path), "--no-browser", "--stubs"],
        cwd=str(root),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    lines: queue.Queue[str | None] = queue.Queue()

    def _read() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=_read, daemon=True).start()
    text = ""
    deadline = time.monotonic() + 60
    try:
        while time.monotonic() < deadline:
            try:
                line = lines.get(timeout=0.5)
            except queue.Empty:
                if proc.poll() is not None:
                    break
                continue
            if line is None:
                break
            text += line
            if "Star Party Host is at " in text and "Sign in at " in text and proc.poll() is None:
                return
    finally:
        proc.kill()
        proc.wait(timeout=15)
    raise AssertionError("start lines were not flushed while the host was still running:\n" + text)


def test_config_limits_drive_size_extension_and_member_rate(tmp_path, monkeypatch):
    monkeypatch.setenv("HOST_MODE", "1")
    from host.core.disk import install_monitor
    from host.core.limits import enforce_host_upload, reset_limits
    reset_limits()
    install_monitor(DiskMonitor(
        tmp_path,
        lambda: {
            "disk_cap_gb": 0,
            "min_free_gb": 0,
            "limits": {"max_upload_mb": 1, "allowed_ext": [".fits"], "member_uploads_per_min": 1},
        },
        lambda _path: 10 ** 15,
        StubAsiairSource(),
    ))
    assert enforce_host_upload("light.fits", 100, "guest") == "light.fits"
    with pytest.raises(HTTPException) as rate:
        enforce_host_upload("next.fits", 100, "guest")
    assert rate.value.status_code == 429
    with pytest.raises(HTTPException) as ext:
        enforce_host_upload("light.fit", 100, "other")
    assert ext.value.status_code == 415
    with pytest.raises(HTTPException) as size:
        enforce_host_upload("big.fits", 1024 * 1024 + 1, "third")
    assert size.value.status_code == 413


def test_note_write_counts_until_the_thirty_second_rescan(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    times = {"t": 100.0}
    monitor = DiskMonitor(
        data,
        lambda: {"disk_cap_gb": 0, "min_free_gb": 0},
        lambda _path: 10 ** 15,
        StubAsiairSource(),
        interval_s=30,
        clock=lambda: times["t"],
    )
    assert monitor.snapshot()["used_bytes"] == 0
    monitor.note_write(25)
    assert monitor.snapshot()["used_bytes"] == 25
    (data / "frame.fits").write_bytes(b"x" * 10)
    times["t"] = 130.0
    assert monitor.recheck()["used_bytes"] == 10


def test_recheck_resumes_ingest_and_the_thread_ticks(tmp_path):
    asiair = StubAsiairSource()
    asiair.start(StubUploader())
    state = {"full": True}
    monitor = DiskMonitor(
        tmp_path,
        lambda: {"disk_cap_gb": 0, "min_free_gb": 5 if state["full"] else 0},
        lambda _path: 0,
        asiair,
        interval_s=0.05,
    )
    assert monitor.recheck()["full"] is True
    assert asiair.status().paused_reason == "disk_full"
    state["full"] = False
    assert monitor.recheck()["full"] is False
    assert asiair.status().paused_reason is None
    calls = {"n": 0}
    real = monitor.snapshot

    def wrapped(*args, **kwargs):
        calls["n"] += 1
        return real(*args, **kwargs)

    monitor.snapshot = wrapped
    monitor.start()
    try:
        deadline = time.monotonic() + 2
        while calls["n"] < 1 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert calls["n"] >= 1
    finally:
        monitor.stop()


def test_content_length_and_the_copy_stop_at_the_cap(tmp_path, monkeypatch):
    monkeypatch.setenv("HOST_MODE", "1")
    from host.core.disk import install_monitor
    install_monitor(DiskMonitor(
        tmp_path,
        lambda: {"disk_cap_gb": 0, "min_free_gb": 0, "limits": {"max_upload_mb": 1}},
        lambda _path: 10 ** 15,
        StubAsiairSource(),
    ))
    from app.engine_routes import _copy_capped, _reject_declared_length

    class Req:
        headers = {"content-length": str(2 * 1024 * 1024)}

    with pytest.raises(HTTPException) as declared:
        _reject_declared_length(Req())
    assert declared.value.status_code == 413
    src = io.BytesIO(b"x" * 50)
    dest = tmp_path / "partial.fits"
    with pytest.raises(HTTPException) as copied:
        _copy_capped(src, dest, 10, 1)
    assert copied.value.status_code == 413
    assert not dest.exists()


def _client(tmp_path, monkeypatch):
    monkeypatch.setenv("STARPARTY_PUBLIC_PER_TOKEN", "2")
    monkeypatch.setenv("STARPARTY_PUBLIC_GLOBAL", "50")
    cfg = default_config()
    cfg["port"] = 32111
    cfg["disk_cap_gb"] = 0
    cfg["min_free_gb"] = 0
    save_config(tmp_path / "config.json", cfg)
    secrets = load_or_create_secrets(tmp_path / "secrets.json")
    state = build_state(
        root=tmp_path, config=cfg, secrets_data=secrets, port=32111, platform=FakePlatform(), stubs=False,
    )
    client = TestClient(create_app(state, mount_backend=False), base_url="http://127.0.0.1:32111")
    client.host_state = state
    return client


def test_tunnel_gets_use_connecting_ip_and_lan_uses_the_client(tmp_path, monkeypatch):
    """Tunnel guests are keyed by Cf-Connecting-IP. The main port ignores that header."""
    client = _client(tmp_path, monkeypatch)
    origin = client.host_state.network.origin_port
    assert client.host_state.tunnel_origin_port == origin
    assert origin not in {32111, 8741}
    tunnel = TestClient(client.app, base_url=f"http://127.0.0.1:{origin}")

    def hit(ip):
        return tunnel.get("/health", headers={"Cf-Connecting-Ip": ip}).status_code

    assert hit("203.0.113.5") == 200
    assert hit("203.0.113.5") == 200
    assert hit("203.0.113.5") == 429
    assert hit("203.0.113.9") == 200
    codes = [
        client.get("/host/api/health", headers={"Cf-Connecting-Ip": f"203.0.113.{n}"}).status_code
        for n in (5, 9, 7)
    ]
    assert codes == [200, 200, 429]
    assert client.get("/host/api/health").status_code == 429


def test_secrets_temp_is_opened_0600_and_corrupt_json_exits(tmp_path, monkeypatch):
    opened = []
    real_open = os.open

    def wrapped(path, flags, mode=0o777, *args, **kwargs):
        opened.append((os.fsdecode(path), mode & 0o777))
        return real_open(path, flags, mode, *args, **kwargs)

    monkeypatch.setattr(os, "open", wrapped)
    path = tmp_path / "secrets.json"
    load_or_create_secrets(path)
    assert any(name.endswith("secrets.json.tmp") and mode == 0o600 for name, mode in opened)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600

    bad = tmp_path / "broken"
    bad.mkdir()
    (bad / "secrets.json").write_text("{", encoding="utf-8")
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    err = io.StringIO()
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setenv("STARPARTY_PLATFORM", "fake")
    from host.core.run import main
    assert main(["--root", str(bad), "--no-browser", "--stubs"]) == 1
    text = err.getvalue()
    assert "secrets.json" in text
    assert "Traceback" not in text
    with pytest.raises(SecretError):
        load_or_create_secrets(bad / "secrets.json")


def test_replacing_a_master_fits_never_yields_a_torn_file(tmp_path):
    import numpy as np
    from astropy.io import fits
    from app.engine.outputs import write_master_fits

    path = tmp_path / "master.fits"
    image = np.zeros((64, 64), np.float32)
    write_master_fits(path, image, meta={"filter": "OLD", "object": "M42"})
    stop = threading.Event()
    errors: list = []

    def reader():
        while not stop.is_set():
            try:
                with fits.open(path, memmap=False) as handle:
                    filt = str(handle[0].header.get("FILTER"))
                    data = handle[0].data
                    if filt not in {"OLD", "HaRGB"} or data is None or tuple(data.shape) != (64, 64):
                        errors.append(("bad", filt, None if data is None else data.shape))
            except Exception as exc:
                errors.append(type(exc).__name__)

    thread = threading.Thread(target=reader)
    thread.start()
    try:
        for i in range(20):
            write_master_fits(path, np.full((64, 64), i, np.float32), meta={"filter": "HaRGB", "object": "M42"})
    finally:
        stop.set()
        thread.join()
    assert errors == []
    with fits.open(path, memmap=False) as handle:
        assert handle[0].header["FILTER"] == "HaRGB"
