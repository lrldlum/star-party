"""Pure-logic tests for the Windows Platform. ctypes and netsh are mocked on Linux."""

from __future__ import annotations

import os
import sys
import threading
import time
import types
from pathlib import Path

# host.platform imports fcntl at package load. Install a stand-in in this
# module only. A conftest.py here would shadow backend/tests/conftest.py
# when pytest collects both trees (`import conftest` in the backend suite).
if "fcntl" not in sys.modules:
    try:
        import fcntl  # noqa: F401
    except ModuleNotFoundError:
        _fcntl = types.ModuleType("fcntl")
        _fcntl.LOCK_SH, _fcntl.LOCK_EX, _fcntl.LOCK_NB, _fcntl.LOCK_UN = 1, 2, 4, 8

        def _flock(fd: int, operation: int) -> None:
            return None

        _fcntl.flock = _flock
        _fcntl.lockf = _flock
        sys.modules["fcntl"] = _fcntl

import pytest

from host.platform.windows import (
    CLOUDFLARED_SHA256,
    CLOUDFLARED_URL,
    ES_CONTINUOUS,
    ES_SYSTEM_REQUIRED,
    FIREWALL_HINT,
    WindowsPlatform,
    addresses_from_rows,
    is_rfc1918,
    parse_wifi_ssid,
    pick_default_gateway,
    prefix_to_netmask,
    routes_from_route_print,
    rows_from_powershell_ips,
)

REPO = Path(__file__).resolve().parents[3]


def test_rfc1918_and_link_local():
    assert is_rfc1918("10.0.0.1")
    assert is_rfc1918("172.16.0.1")
    assert is_rfc1918("172.31.255.255")
    assert is_rfc1918("192.168.1.20")
    assert not is_rfc1918("172.32.0.1")
    assert not is_rfc1918("169.254.1.1")
    assert not is_rfc1918("8.8.8.8")
    assert not is_rfc1918("127.0.0.1")
    assert not is_rfc1918("not-an-ip")


def test_prefix_to_netmask():
    assert prefix_to_netmask(24) == "255.255.255.0"
    assert prefix_to_netmask(16) == "255.255.0.0"
    assert prefix_to_netmask(8) == "255.0.0.0"
    assert prefix_to_netmask(32) == "255.255.255.255"
    assert prefix_to_netmask(0) == "0.0.0.0"


def test_addresses_drop_loopback_and_flag_private():
    rows = addresses_from_rows([
        ("127.0.0.1", "Loopback", "255.0.0.0"),
        ("10.0.0.5", "ASIAIR", "255.255.255.0"),
        ("169.254.3.4", "Link", "255.255.0.0"),
        ("8.8.8.8", "Public", "255.255.255.0"),
        ("10.0.0.5", "dup", "255.255.255.0"),
        ("nope", "x", "255.255.255.0"),
    ])
    by_ip = {row.ip: row for row in rows}
    assert set(by_ip) == {"10.0.0.5", "169.254.3.4", "8.8.8.8"}
    assert by_ip["10.0.0.5"].is_private is True
    assert by_ip["10.0.0.5"].iface == "ASIAIR"
    assert by_ip["169.254.3.4"].is_private is False
    assert by_ip["8.8.8.8"].is_private is False


def test_parse_wifi_ssid_ignores_bssid():
    text = """
    Name                   : Wi-Fi
    State                  : connected
    SSID                   : ASIAIR_1234
    BSSID                  : aa:bb:cc:dd:ee:ff
    """
    assert parse_wifi_ssid(text) == "ASIAIR_1234"
    assert parse_wifi_ssid("SSID 1 : Venue Net\nBSSID 1 : 11:22:33:44:55:66\n") == "Venue Net"
    assert parse_wifi_ssid("State : disconnected\n") is None
    assert parse_wifi_ssid("SSID : \n") is None


def test_default_gateway_picks_lowest_metric():
    text = """
Interface List
Active Routes:
Network Destination        Netmask          Gateway       Interface  Metric
          0.0.0.0          0.0.0.0      192.168.1.1     192.168.1.50     25
          0.0.0.0          0.0.0.0         10.0.0.1         10.0.0.5      50
        10.0.0.0    255.255.255.0         On-link          10.0.0.5     50
    """
    rows = routes_from_route_print(text)
    assert pick_default_gateway(rows) == "192.168.1.1"
    assert pick_default_gateway([]) is None


def test_powershell_ip_lines():
    rows = rows_from_powershell_ips("10.1.2.3|Ethernet|24\n169.254.1.2|Wi-Fi|16\nbad\n")
    assert rows == [("10.1.2.3", "Ethernet", "255.255.255.0"), ("169.254.1.2", "Wi-Fi", "255.255.0.0")]


def test_root_honours_starparty_home(monkeypatch, tmp_path):
    monkeypatch.setenv("STARPARTY_HOME", str(tmp_path / "custom"))
    platform = WindowsPlatform()
    assert platform.root_dir() == tmp_path / "custom"
    assert platform.logs_dir() == tmp_path / "custom" / "logs"


def test_root_uses_localappdata(monkeypatch, tmp_path):
    monkeypatch.delenv("STARPARTY_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert WindowsPlatform().root_dir() == tmp_path / "StarPartyHost"


def test_cloudflared_spec_and_path(tmp_path, monkeypatch):
    spec = WindowsPlatform().cloudflared_download()
    assert spec.url == CLOUDFLARED_URL
    assert spec.sha256 == CLOUDFLARED_SHA256
    assert spec.archive == "none"
    assert spec.member is None
    assert spec.filename == "cloudflared-windows-amd64.exe"
    assert spec.sha256 == CLOUDFLARED_SHA256
    assert "2026.11.2" in spec.url
    monkeypatch.setenv("STARPARTY_APP", str(tmp_path))
    assert WindowsPlatform().cloudflared_path() is None
    binary = tmp_path / "bin" / "cloudflared.exe"
    binary.parent.mkdir()
    binary.write_bytes(b"not-the-real-binary")
    assert WindowsPlatform().cloudflared_path() == binary


def test_hints_backends_and_memory_on_this_os():
    platform = WindowsPlatform()
    assert platform.name == "windows"
    assert platform.firewall_hint(8741) == FIREWALL_HINT
    assert platform.local_network_hint() is None
    assert platform.gpu_backends() == ["cuda", "cpu"]
    assert platform.default_max_concurrent_stacks() == 2
    if sys.platform == "win32":
        assert platform.available_memory_bytes() > 0
    else:
        assert platform.available_memory_bytes() is None


def test_prevent_sleep_sets_and_releases():
    seen = []
    platform = WindowsPlatform()
    platform._set_execution_state = seen.append
    guard = platform.prevent_sleep("party open")
    assert seen == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED]
    assert guard.reason == "party open"
    guard.release()
    guard.release()
    assert seen == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED, ES_CONTINUOUS]


def test_lan_addresses_and_gateway_use_injected_rows():
    platform = WindowsPlatform()
    platform._adapter_rows = lambda: [
        ("192.168.0.20", "Wi-Fi", "255.255.255.0"),
        ("127.0.0.1", "lo", "255.0.0.0"),
    ]
    found = platform.lan_addresses()
    assert [row.ip for row in found] == ["192.168.0.20"]
    assert found[0].is_private is True
    platform._route_rows = lambda: [("0.0.0.0", "0.0.0.0", "192.168.0.1", 10)]
    assert platform.default_gateway() == "192.168.0.1"
    platform._wlan_interfaces_text = lambda: "SSID : Club\nBSSID : 00:11:22:33:44:55\n"
    assert platform.wifi_ssid() == "Club"


def test_open_browser_rejects_non_http(monkeypatch):
    opened = []
    platform = WindowsPlatform()
    platform._open_url = opened.append
    platform.open_browser("https://127.0.0.1:8741/host/")
    assert opened == ["https://127.0.0.1:8741/host/"]
    with pytest.raises(ValueError):
        platform.open_browser("file:///C:/Windows")


def test_free_disk_bytes(tmp_path):
    assert WindowsPlatform().free_disk_bytes(tmp_path) > 0
    missing = tmp_path / "does" / "not" / "exist"
    assert WindowsPlatform().free_disk_bytes(missing) > 0


def test_file_lock_blocks_another_thread(tmp_path):
    platform = WindowsPlatform()
    platform._lock_fd = lambda _fd: None
    platform._unlock_fd = lambda _fd: None
    path = tmp_path / "thread.lock"
    held = threading.Event()
    release = threading.Event()

    def hold():
        with platform.file_lock(path):
            held.set()
            assert release.wait(2)

    owner = threading.Thread(target=hold)
    owner.start()
    assert held.wait(2)
    blocked = threading.Event()

    def other():
        with platform.file_lock(path):
            blocked.set()

    waiter = threading.Thread(target=other)
    waiter.start()
    waiter.join(0.05)
    assert not blocked.is_set()
    release.set()
    waiter.join(2)
    owner.join(2)
    assert blocked.is_set()


def test_file_lock_acquires_and_releases_on_error(tmp_path):
    events = []
    platform = WindowsPlatform()
    platform._lock_fd = lambda fd: events.append(("lock", fd))
    platform._unlock_fd = lambda fd: events.append(("unlock", fd))
    path = tmp_path / "locks" / "stack.lock"
    with platform.file_lock(path):
        assert path.is_file() and path.stat().st_size >= 1
        assert events[0][0] == "lock"
    assert events[-1][0] == "unlock"
    events.clear()
    with pytest.raises(RuntimeError):
        with platform.file_lock(path):
            raise RuntimeError("boom")
    assert [name for name, _fd in events] == ["lock", "unlock"]


def test_atomic_replace_retries_permission_error(tmp_path, monkeypatch):
    src = tmp_path / "src.txt"
    dst = tmp_path / "dst.txt"
    src.write_text("new", encoding="utf-8")
    dst.write_text("old", encoding="utf-8")
    calls = {"n": 0}
    real = os.replace

    def flaky(source, target):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError("in use")
        real(source, target)

    monkeypatch.setattr("host.platform.windows.os.replace", flaky)
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    WindowsPlatform().atomic_replace(src, dst)
    assert calls["n"] == 3
    assert dst.read_text(encoding="utf-8") == "new"
    assert not src.exists()


def test_atomic_replace_gives_up_after_five(tmp_path, monkeypatch):
    src = tmp_path / "src.txt"
    dst = tmp_path / "dst.txt"
    src.write_text("x", encoding="utf-8")
    calls = {"n": 0}

    def always_busy(source, target):
        calls["n"] += 1
        raise PermissionError("in use")

    monkeypatch.setattr("host.platform.windows.os.replace", always_busy)
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    with pytest.raises(PermissionError):
        WindowsPlatform().atomic_replace(src, dst)
    assert calls["n"] == 5


def test_platform_contract_methods_exist():
    required = [
        "root_dir", "logs_dir", "cloudflared_path", "cloudflared_download", "prevent_sleep",
        "lan_addresses", "default_gateway", "wifi_ssid", "firewall_hint", "local_network_hint",
        "open_browser", "free_disk_bytes", "available_memory_bytes", "file_lock", "atomic_replace",
        "default_max_concurrent_stacks", "gpu_backends",
    ]
    platform = WindowsPlatform()
    for name in required:
        assert callable(getattr(platform, name)), name


@pytest.mark.skipif(sys.platform != "win32", reason="msvcrt file lock is Windows-only")
def test_file_lock_blocks_another_process(tmp_path):
    import subprocess
    path = tmp_path / "real.lock"
    held = tmp_path / "held"
    release = tmp_path / "release"
    got = tmp_path / "got"
    holder = subprocess.Popen(
        [sys.executable, "-c", HOLD, str(REPO), str(path), str(held), str(release)],
    )
    try:
        deadline = time.time() + 15
        while not held.exists():
            if holder.poll() is not None or time.time() > deadline:
                raise AssertionError(f"holder exited early {holder.returncode}")
            time.sleep(0.05)
        waiter = subprocess.Popen(
            [sys.executable, "-c", WAIT, str(REPO), str(path), str(got)],
        )
        time.sleep(0.4)
        assert not got.exists()
        release.write_text("go", encoding="utf-8")
        assert waiter.wait(timeout=15) == 0
        assert got.is_file()
    finally:
        release.write_text("go", encoding="utf-8")
        holder.wait(timeout=15)


_FCNTL = """
import os, sys, types
if "fcntl" not in sys.modules:
    _f = types.ModuleType("fcntl")
    _f.LOCK_SH, _f.LOCK_EX, _f.LOCK_NB, _f.LOCK_UN = 1, 2, 4, 8
    def _flock(fd, op):
        return None
    _f.flock = _f.lockf = _flock
    sys.modules["fcntl"] = _f
"""

HOLD = """
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
""" + _FCNTL + """
from host.platform.windows import WindowsPlatform
path, held, release = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
with WindowsPlatform().file_lock(path):
    held.write_text('1', encoding='utf-8')
    while not release.exists():
        time.sleep(0.05)
"""

WAIT = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
""" + _FCNTL + """
from host.platform.windows import WindowsPlatform
path, got = Path(sys.argv[2]), Path(sys.argv[3])
with WindowsPlatform().file_lock(path):
    got.write_text('1', encoding='utf-8')
"""


@pytest.mark.skipif(sys.platform != "win32", reason="needs a real Windows network stack")
def test_live_windows_queries_are_well_formed():
    platform = WindowsPlatform()
    for row in platform.lan_addresses():
        assert is_rfc1918(row.ip) is row.is_private
        assert row.ip.count(".") == 3
    gateway = platform.default_gateway()
    if gateway is not None:
        assert gateway.count(".") == 3
    ssid = platform.wifi_ssid()
    assert ssid is None or isinstance(ssid, str)
