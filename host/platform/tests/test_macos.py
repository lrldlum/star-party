"""Pure-logic tests for the macOS Platform. Subprocess is mocked; nothing is written outside tmp_path."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from host.platform.macos import (
    CLOUDFLARED_SHA256,
    CLOUDFLARED_URL,
    FIREWALL_HINT,
    LOCAL_NETWORK_HINT,
    MacOSPlatform,
    classify_networksetup,
    parse_available_memory,
    parse_default_gateway,
    parse_ifconfig,
    parse_system_profiler_ssid,
)

ROOT = Path(__file__).resolve().parents[3]
VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               1000.
Pages inactive:                           500.
"""
IFCONFIG = """
lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
	inet 127.0.0.1 netmask 0xff000000
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
	inet 192.168.1.50 netmask 0xffffff00 broadcast 192.168.1.255
	inet 10.1.2.3 netmask 0xffff0000 broadcast 10.1.255.255
en1: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
	inet 169.254.1.2 netmask 0xffff0000 broadcast 169.254.255.255
	inet 172.16.0.4 netmask 0xfff00000 broadcast 172.31.255.255
	inet 172.32.0.4 netmask 0xffff0000 broadcast 172.32.255.255
"""


class _Completed:
    def __init__(self, stdout: str, returncode: int = 0) -> None:
        self.stdout = stdout
        self.stderr = ""
        self.returncode = returncode


class _Proc:
    def __init__(self) -> None:
        self.returncode: int | None = None
        self.killed = False
        self.args: list[str] = []

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.returncode = 0

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9


def test_root_honours_starparty_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("STARPARTY_HOME", str(tmp_path / "home"))
    platform = MacOSPlatform()
    assert platform.root_dir() == tmp_path / "home"
    assert platform.logs_dir() == tmp_path / "home" / "logs"
    assert not (tmp_path / "home").exists()


def test_root_default_is_application_support(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STARPARTY_HOME", raising=False)
    root = MacOSPlatform().root_dir()
    assert root == Path.home() / "Library" / "Application Support" / "StarPartyHost"


def test_blank_starparty_home_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STARPARTY_HOME", "   ")
    root = MacOSPlatform().root_dir()
    assert root.name == "StarPartyHost"


def test_parse_ifconfig_private_and_loopback() -> None:
    found = parse_ifconfig(IFCONFIG)
    by_ip = {item.ip: item for item in found}
    assert "127.0.0.1" not in by_ip
    assert by_ip["192.168.1.50"].is_private is True
    assert by_ip["192.168.1.50"].iface == "en0"
    assert by_ip["192.168.1.50"].netmask == "255.255.255.0"
    assert by_ip["10.1.2.3"].is_private is True
    assert by_ip["10.1.2.3"].netmask == "255.255.0.0"
    assert by_ip["169.254.1.2"].is_private is False
    assert by_ip["172.16.0.4"].is_private is True
    assert by_ip["172.32.0.4"].is_private is False


def test_lan_addresses_uses_ifconfig_text() -> None:
    def run(args: list[str], **_kwargs: object) -> _Completed:
        assert args == ["ifconfig"]
        return _Completed(IFCONFIG)

    found = MacOSPlatform(run=run).lan_addresses()
    assert any(item.ip == "192.168.1.50" for item in found)


def test_default_gateway() -> None:
    text = "   route to: default\n    gateway: 192.168.1.1\n  interface: en0\n"
    assert parse_default_gateway(text) == "192.168.1.1"
    assert parse_default_gateway("interface: en0\n") is None

    def run(args: list[str], **_kwargs: object) -> _Completed:
        assert args == ["route", "-n", "get", "default"]
        return _Completed(text)

    assert MacOSPlatform(run=run).default_gateway() == "192.168.1.1"


def test_wifi_ssid_and_hidden() -> None:
    status, ssid = classify_networksetup("Current Wi-Fi Network: Venue\n")
    assert status == "ssid" and ssid == "Venue"
    assert classify_networksetup("You are not associated with an AirPort network.\n")[0] == "none"
    assert classify_networksetup("en0 is not a Wi-Fi interface.\n")[0] == "none"
    assert classify_networksetup("Current Wi-Fi Network: <redacted>\n")[0] == "hidden"
    profiler = """
              Current Network Information:
                  Roof:
                      PHY Mode: 802.11ax
    """
    assert parse_system_profiler_ssid(profiler) == "Roof"
    hidden = """
              Current Network Information:
                  <redacted>:
                      PHY Mode: 802.11ax
    """
    assert parse_system_profiler_ssid(hidden) is None


def test_wifi_not_associated_does_not_call_profiler() -> None:
    calls: list[list[str]] = []

    def run(args: list[str], **_kwargs: object) -> _Completed:
        calls.append(list(args))
        return _Completed("You are not associated with an AirPort network.\n")

    assert MacOSPlatform(run=run).wifi_ssid() is None
    assert calls == [["networksetup", "-getairportnetwork", "en0"]]


def test_wifi_redacted_falls_back_to_profiler() -> None:
    calls: list[list[str]] = []

    def run(args: list[str], **_kwargs: object) -> _Completed:
        calls.append(list(args))
        if args[0] == "networksetup":
            return _Completed("Current Wi-Fi Network: <redacted>\n")
        return _Completed("Current Network Information:\n    Barn:\n      PHY Mode: 802.11ax\n")

    assert MacOSPlatform(run=run).wifi_ssid() == "Barn"
    assert calls[0][0] == "networksetup"
    assert calls[1][:2] == ["system_profiler", "SPAirPortDataType"]


def test_hints_and_limits() -> None:
    platform = MacOSPlatform()
    assert platform.firewall_hint(8741) == FIREWALL_HINT
    assert platform.firewall_hint(0) is None
    assert platform.local_network_hint() == LOCAL_NETWORK_HINT
    assert platform.default_max_concurrent_stacks() == 1
    assert platform.gpu_backends() == ["metal", "mps", "cpu"]
    assert platform.name == "macos"


def test_memory_parser() -> None:
    assert parse_available_memory(VM_STAT, "hw.memsize: 17179869184") == 1500 * 16384
    assert parse_available_memory(VM_STAT, "hw.memsize: 1000") == 1000
    assert parse_available_memory("no pages here") is None


def test_prevent_sleep_command_and_release() -> None:
    proc = _Proc()

    def popen(args: list[str], **_kwargs: object) -> _Proc:
        proc.args = list(args)
        return proc

    guard = MacOSPlatform(popen=popen).prevent_sleep("party open — secret-reason")
    assert proc.args == ["caffeinate", "-i", "-w", str(os.getpid())]
    assert "secret-reason" not in " ".join(proc.args)
    guard.release()
    assert proc.returncode == 0
    guard.release()


def test_open_browser_rejects_non_http() -> None:
    calls: list[list[str]] = []

    def popen(args: list[str], **_kwargs: object) -> _Proc:
        calls.append(list(args))
        return _Proc()

    platform = MacOSPlatform(popen=popen)
    platform.open_browser("http://127.0.0.1:8741/host/#key=abc")
    assert calls == [["open", "http://127.0.0.1:8741/host/#key=abc"]]
    with pytest.raises(ValueError):
        platform.open_browser("file:///etc/passwd")
    with pytest.raises(ValueError):
        platform.open_browser("http://example.com/; rm -rf")


@pytest.mark.skipif(sys.platform == "win32", reason="fcntl.flock is the macOS lock; Windows has its own")
def test_file_lock_is_exclusive(tmp_path: Path) -> None:
    lock = tmp_path / "locks" / "host.lock"
    code = (
        "import fcntl, sys\n"
        "fh = open(sys.argv[1], 'a+')\n"
        "try:\n"
        "    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "except BlockingIOError:\n"
        "    sys.exit(0)\n"
        "sys.exit(2)\n"
    )
    platform = MacOSPlatform()
    with platform.file_lock(lock):
        blocked = subprocess.run([sys.executable, "-c", code, str(lock)], check=False)
    assert blocked.returncode == 0
    free = subprocess.run([sys.executable, "-c", code, str(lock)], check=False)
    assert free.returncode == 2


def test_atomic_replace_and_free_disk(tmp_path: Path) -> None:
    platform = MacOSPlatform()
    src = tmp_path / "new.txt"
    dst = tmp_path / "old.txt"
    src.write_text("next", encoding="utf-8")
    dst.write_text("old", encoding="utf-8")
    platform.atomic_replace(src, dst)
    assert dst.read_text(encoding="utf-8") == "next"
    assert not src.exists()
    assert platform.free_disk_bytes(tmp_path / "missing" / "child") > 0


def test_cloudflared_pin_and_missing_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STARPARTY_CLOUDFLARED", raising=False)
    spec = MacOSPlatform().cloudflared_download()
    assert spec.sha256 == CLOUDFLARED_SHA256
    assert len(spec.sha256) == 64
    assert spec.archive == "tgz"
    assert spec.member == "cloudflared"
    assert spec.filename == "cloudflared-darwin-arm64.tgz"
    assert spec.url == CLOUDFLARED_URL
    assert "2026.11.2" in spec.url
    assert MacOSPlatform().cloudflared_path() is None


def test_source_does_not_touch_the_system() -> None:
    text = (ROOT / "host" / "platform" / "macos.py").read_text(encoding="utf-8")
    for needle in (
        "Apple80211",
        "socketfilterfw",
        "pfctl",
        "launchctl",
        "defaults write",
        "spctl",
        "sudo",
    ):
        assert needle not in text


@pytest.mark.skipif(sys.platform != "darwin", reason="caffeinate is a macOS tool")
def test_caffeinate_starts_and_stops() -> None:
    guard = MacOSPlatform().prevent_sleep("party")
    assert guard._process.poll() is None
    guard.release()
    assert guard._process.poll() is not None
