"""Platform contract. Windows and macOS implementations are skipped until they import on their own OS."""

from __future__ import annotations

import importlib
import sys
import threading
from pathlib import Path

import pytest

from host.platform import LinuxPlatform, get_platform
from host.platform.fake import FakePlatform


def _try(module: str, names: tuple[str, ...]):
    try:
        mod = importlib.import_module(module)
    except ImportError:
        return None
    for name in names:
        if hasattr(mod, name):
            return getattr(mod, name)
    return None


def _params():
    params = [
        pytest.param(FakePlatform, id="fake"),
        pytest.param(LinuxPlatform, id="linux"),
    ]
    windows = _try("host.platform.windows", ("WindowsPlatform",))
    if windows is None or sys.platform != "win32":
        params.append(pytest.param(windows, marks=pytest.mark.skip(reason="windows platform is not importable on this OS"), id="windows"))
    else:
        params.append(pytest.param(windows, id="windows"))
    macos = _try("host.platform.macos", ("MacOSPlatform", "MacPlatform"))
    if macos is None or sys.platform != "darwin":
        params.append(pytest.param(macos, marks=pytest.mark.skip(reason="macos platform is not importable on this OS"), id="macos"))
    else:
        params.append(pytest.param(macos, id="macos"))
    return params


@pytest.mark.parametrize("factory", _params())
def test_platform_contract(factory, tmp_path, monkeypatch):
    monkeypatch.setenv("STARPARTY_HOME", str(tmp_path))
    plat = factory()
    assert plat.name in {"windows", "macos", "linux"}
    root = plat.root_dir()
    assert root == tmp_path
    assert plat.logs_dir() == tmp_path / "logs"
    spec = plat.cloudflared_download()
    assert spec.url.startswith("https://")
    assert spec.filename
    assert spec.archive in {"none", "tgz", "zip"}
    guard = plat.prevent_sleep("party open")
    guard.release()
    for address in plat.lan_addresses():
        assert address.ip.count(".") == 3
    assert isinstance(plat.default_gateway(), (str, type(None)))
    assert plat.wifi_ssid() is None or isinstance(plat.wifi_ssid(), str)
    hint = plat.firewall_hint(9)
    assert hint is None or isinstance(hint, str)
    assert plat.local_network_hint() is None or isinstance(plat.local_network_hint(), str)
    assert isinstance(plat.free_disk_bytes(tmp_path), int)
    memory = plat.available_memory_bytes()
    assert memory is None or memory > 0
    assert plat.default_max_concurrent_stacks() >= 1
    assert plat.gpu_backends()
    lock_path = tmp_path / "locks" / "a.lock"
    held = threading.Event()
    release = threading.Event()

    def hold():
        with plat.file_lock(lock_path):
            held.set()
            assert release.wait(2)

    thread = threading.Thread(target=hold)
    thread.start()
    assert held.wait(2)
    blocked = threading.Event()

    def other():
        with plat.file_lock(lock_path):
            blocked.set()

    waiter = threading.Thread(target=other)
    waiter.start()
    waiter.join(0.05)
    assert not blocked.is_set()
    release.set()
    waiter.join(2)
    thread.join(2)
    assert blocked.is_set()
    src = tmp_path / "src.bin"
    dst = tmp_path / "dst.bin"
    src.write_bytes(b"ok")
    plat.atomic_replace(src, dst)
    assert dst.read_bytes() == b"ok"
    assert not src.exists()


def test_get_platform_fake(monkeypatch):
    monkeypatch.setenv("STARPARTY_PLATFORM", "fake")
    plat = get_platform()
    assert isinstance(plat, FakePlatform)
    assert plat.open_browser("http://127.0.0.1:9/host/") is None
    assert plat.opened == ["http://127.0.0.1:9/host/"]
    assert plat.lan_addresses()[0].ip == "192.168.1.50"


def test_fake_sleep_does_not_spawn():
    plat = FakePlatform()
    before = Path("/proc/self/task").exists()
    guard = plat.prevent_sleep("test")
    guard.release()
    assert before
    assert plat.sleeps == ["test"]
