"""Quit must return within 2 seconds, and a light still in register must still be on disk."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from host.tests.test_gui_flow import _fits

ROOT = Path(__file__).resolve().parents[2]
_CHILD = textwrap.dedent(
    r"""
    import atexit, os, sys, threading, time
    from pathlib import Path

    root = Path(sys.argv[1])
    block = sys.argv[2] == "block"
    stuck = sys.argv[2] == "stuck"

    def _atexit_mark():
        try:
            (root / "atexit-ran").write_text("1", encoding="utf-8")
        except Exception:
            pass

    atexit.register(_atexit_mark)
    os.chdir("/workspace")
    sys.path[:0] = ["/workspace", "/workspace/backend"]
    os.environ["HOST_MODE"] = "1"
    os.environ["STARPARTY_PLATFORM"] = "fake"
    os.environ["STARPARTY_PORT"] = "0"
    os.environ["STACK_FAKE_CUPY"] = "1"
    os.environ["STACK_BACKEND"] = "cpu"
    os.environ["BACKGROUND_INTEGRATE"] = "1"
    if block or stuck:
        import app.engine.session as session_mod
        real = session_mod.StackSession.add_sub

        def blocked(self, *args, **kwargs):
            Path(sys.argv[3]).write_text(threading.current_thread().name)
            if stuck:
                # A pool thread is not a daemon. Quit may os._exit only after cleanup.
                threading.Thread(target=time.sleep, args=(60,), name="ThreadPoolExecutor-0_0").start()
            time.sleep(30)
            return real(self, *args, **kwargs)

        session_mod.StackSession.add_sub = blocked
    from host.core.run import main
    sys.exit(main(["--root", str(root), "--no-browser"]))
    """
)
_RECOVER = textwrap.dedent(
    r"""
    import os, sys, time
    from pathlib import Path

    root = Path(sys.argv[1])
    stack_id = sys.argv[2]
    digest = sys.argv[3]
    os.environ["HOST_MODE"] = "1"
    os.environ["STARPARTY_PLATFORM"] = "fake"
    os.environ["STACK_FAKE_CUPY"] = "1"
    os.environ["STACK_BACKEND"] = "cpu"
    os.environ["BACKGROUND_INTEGRATE"] = "1"
    os.environ["DATABASE_URL"] = "sqlite:///" + str((root / "data" / "db" / "host.sqlite").resolve())
    os.environ["DATA_DIR"] = str((root / "data").resolve())
    os.environ["JWT_SECRET"] = "recover-quit-test-0123456789abcdef"
    sys.path[:0] = ["/workspace", "/workspace/backend"]
    from host.core.app import build_state
    from host.core.config import load_config
    from host.core.ingest import HostIngest
    from host.core.secrets import load_or_create_secrets
    from host.platform.fake import FakePlatform
    from app.engine.session import StackSession
    from app.engine_routes import stacks_root

    state = build_state(
        root=root,
        config=load_config(root / "config.json"),
        secrets_data=load_or_create_secrets(root / "secrets.json"),
        port=9,
        platform=FakePlatform(),
        stubs=True,
        data_dir=root / "data",
    )
    HostIngest(state).start()
    deadline = time.time() + 20
    count = 0
    while time.time() < deadline:
        manifest = StackSession(stacks_root() / stack_id).m
        count = sum(1 for sub in manifest["subs"].values() if sub.get("sha256") == digest)
        if count >= 1:
            break
        time.sleep(0.1)
    print(count)
    """
)


def _config(root: Path, folder: Path) -> None:
    cfg = {
        "schema_version": 1,
        "port": 0,
        "port_fallback": True,
        "disk_cap_gb": 0,
        "min_free_gb": 0,
        "lan_mode": False,
        "tunnel": {"enabled": False},
        "stack_backend": "cpu",
        "asiair": {
            "enabled": True,
            "folder_fallback": str(folder),
            "manual_only": True,
            "scan_interval_s": 0.2,
            "settle_polls": 1,
            "settle_interval_s": 0.05,
            "settle_max_wait_s": 1,
            "backfill_minutes": 100000,
        },
    }
    (root / "config.json").write_text(json.dumps(cfg), encoding="utf-8")


def _call(base: str, path: str, method: str = "GET", body: dict | None = None, cookie: str | None = None):
    import urllib.error
    import urllib.request

    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if cookie:
        req.add_header("Cookie", cookie)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode(), resp.headers.get("Set-Cookie")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(), exc.headers.get("Set-Cookie")


def _start(tmp_path: Path, *, mode: str) -> tuple[subprocess.Popen, str, str]:
    root = tmp_path / "home"
    folder = tmp_path / "usb"
    root.mkdir()
    folder.mkdir()
    _config(root, folder)
    flag = tmp_path / "in-register"
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(ROOT / "backend")])
    env["STARPARTY_PLATFORM"] = "fake"
    proc = subprocess.Popen(
        [sys.executable, "-c", _CHILD, str(root), mode, str(flag)],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    text = ""
    deadline = time.monotonic() + 40
    assert proc.stdout is not None
    while time.monotonic() < deadline:
        line = proc.stdout.readline()
        if not line:
            if proc.poll() is not None:
                break
            continue
        text += line
        if "Sign in at " in text and "Star Party Host is at " in text:
            url = text.split("Star Party Host is at ", 1)[1].splitlines()[0].strip()
            return proc, url.split("/host/")[0], text
    proc.kill()
    proc.wait(timeout=5)
    raise AssertionError("host did not start:\n" + text)


def _sign_in(base: str, text: str) -> str:
    key = text.split("#key=", 1)[1].splitlines()[0].strip()
    status, _raw, header = _call(base, "/host/api/session", "POST", {"key": key})
    assert status == 200, status
    assert header
    return header.split(";", 1)[0]


def _light(folder: Path) -> None:
    dest = folder / "Autorun" / "Light" / "M42" / "Light_M42_60.0s_Bin1_gain100_0001.fit"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(_fits())
    os.utime(dest, None)


def _queued(root: Path) -> Path:
    return root / "data" / "spool" / "queued"


def _sidecars(root: Path) -> list[Path]:
    queued = _queued(root)
    return sorted(queued.glob("*.json")) if queued.is_dir() else []


def _spool_snapshot(root: Path) -> dict[str, int]:
    queued = _queued(root)
    if not queued.is_dir():
        return {}
    return {path.name: path.stat().st_size for path in queued.iterdir() if path.is_file()}


def _recover(root: Path, stack_id: str, digest: str) -> int:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(ROOT / "backend")])
    done = subprocess.run(
        [sys.executable, "-c", _RECOVER, str(root), stack_id, digest],
        cwd=str(ROOT),
        env=env,
        text=True,
        capture_output=True,
        timeout=40,
    )
    assert done.returncode == 0, done.stderr
    return int(done.stdout.strip().splitlines()[-1])


def _assert_cleanup(root: Path, *, normal: bool) -> None:
    marker = root / "logs" / "quit-cleanup"
    assert marker.is_file(), "Quit did not record tunnel, spool, and log cleanup"
    text = marker.read_text(encoding="utf-8")
    assert "tunnel" in text and "spool" in text and "log" in text
    logged = (root / "logs" / "host.log").read_text(encoding="utf-8")
    assert "host quit cleanup" in logged
    if normal:
        assert (root / "atexit-ran").is_file(), "Quit used os._exit and skipped normal cleanup"


def _quit(proc: subprocess.Popen) -> float:
    started = time.monotonic()
    proc.send_signal(15)
    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
        pytest.fail(f"SIGTERM did not exit within 2s (waited {time.monotonic() - started:.2f}s)")
    return time.monotonic() - started


def test_sigterm_with_the_puller_running_exits_within_2s(tmp_path: Path):
    """A connected ASIAIR keeps a non-daemon thread. Quit has to stop it."""
    proc, base, text = _start(tmp_path, mode="block")
    try:
        cookie = _sign_in(base, text)
        status, raw, _ = _call(base, "/host/api/party", "PUT", {"name": "Cherry", "target": "M42"}, cookie)
        assert status == 200, raw
        stack_id = json.loads(raw)["party"]["stack_id"]
        status, raw, _ = _call(base, "/host/api/asiair/connect", "POST", {}, cookie)
        assert status == 202, raw
        _light(tmp_path / "usb")
        flag = tmp_path / "in-register"
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and not flag.exists():
            if proc.poll() is not None:
                raise AssertionError("host exited before the frame registered")
            time.sleep(0.05)
        assert flag.is_file()
        left = _sidecars(tmp_path / "home")
        assert left, "the in-flight light has no sidecar"
        digest = json.loads(left[0].read_text(encoding="utf-8"))["sha256"]
        before = _spool_snapshot(tmp_path / "home")
        assert any(name.startswith(digest) and not name.endswith(".json") for name in before)
        assert any(name.startswith(digest) and name.endswith(".json") for name in before)
        assert all(size > 0 for size in before.values())
        elapsed = _quit(proc)
        proc = None
        assert elapsed <= 2.0
        assert _spool_snapshot(tmp_path / "home") == before
        _assert_cleanup(tmp_path / "home", normal=True)
        assert _recover(tmp_path / "home", stack_id, digest) == 1
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_sigterm_during_register_exits_within_2s_and_keeps_the_light(tmp_path: Path):
    """Disconnect stops the puller, but an in-flight register must not hold Quit."""
    proc, base, text = _start(tmp_path, mode="block")
    try:
        cookie = _sign_in(base, text)
        status, raw, _ = _call(base, "/host/api/party", "PUT", {"name": "Cherry", "target": "M42"}, cookie)
        assert status == 200, raw
        stack_id = json.loads(raw)["party"]["stack_id"]
        status, raw, _ = _call(base, "/host/api/asiair/connect", "POST", {}, cookie)
        assert status == 202, raw
        _light(tmp_path / "usb")
        flag = tmp_path / "in-register"
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and not flag.exists():
            if proc.poll() is not None:
                raise AssertionError("host exited before the frame registered")
            time.sleep(0.05)
        assert flag.is_file()
        status, raw, _ = _call(base, "/host/api/asiair/disconnect", "POST", {}, cookie)
        assert status == 200, raw
        left = _sidecars(tmp_path / "home")
        assert left, "the in-flight light has no sidecar"
        digest = json.loads(left[0].read_text(encoding="utf-8"))["sha256"]
        before = _spool_snapshot(tmp_path / "home")
        assert any(name.startswith(digest) and not name.endswith(".json") for name in before)
        assert any(name.startswith(digest) and name.endswith(".json") for name in before)
        elapsed = _quit(proc)
        proc = None
        assert elapsed <= 2.0
        assert _spool_snapshot(tmp_path / "home") == before
        _assert_cleanup(tmp_path / "home", normal=True)
        assert _recover(tmp_path / "home", stack_id, digest) == 1
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_sigterm_with_a_stuck_pool_thread_still_cleans_up(tmp_path: Path):
    """A non-daemon pool thread may force os._exit, but only after tunnel, spool, and log cleanup."""
    proc, base, text = _start(tmp_path, mode="stuck")
    try:
        cookie = _sign_in(base, text)
        status, raw, _ = _call(base, "/host/api/party", "PUT", {"name": "Cherry", "target": "M42"}, cookie)
        assert status == 200, raw
        stack_id = json.loads(raw)["party"]["stack_id"]
        status, raw, _ = _call(base, "/host/api/asiair/connect", "POST", {}, cookie)
        assert status == 202, raw
        _light(tmp_path / "usb")
        flag = tmp_path / "in-register"
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and not flag.exists():
            if proc.poll() is not None:
                raise AssertionError("host exited before the frame registered")
            time.sleep(0.05)
        assert flag.is_file()
        left = _sidecars(tmp_path / "home")
        digest = json.loads(left[0].read_text(encoding="utf-8"))["sha256"]
        before = _spool_snapshot(tmp_path / "home")
        elapsed = _quit(proc)
        proc = None
        assert elapsed <= 2.0
        assert _spool_snapshot(tmp_path / "home") == before
        _assert_cleanup(tmp_path / "home", normal=False)
        assert _recover(tmp_path / "home", stack_id, digest) == 1
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
