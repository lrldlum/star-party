"""Read-only tripwire.

A synthetic bad file must be flagged, the real package must be clean, a monkeypatched
smbclient must raise on any call other than stat/scandir/open_file(mode="rb"), and a
run against scripts/smb_write_sim.py must not send a mutating SMB2 command.
"""

from __future__ import annotations

import ast
import hashlib
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from host.asiair import create_source
from host.asiair.tests.support import FAST, FakePlatform, MemorySink, tree_signature, wait_until, write_fits

ROOT = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[3]
FORBIDDEN_WORDS = ("remove", "unlink", "rename", "mkdir", "rmdir", "utime", "chmod", "write")
ALLOWED_SMB = {"stat", "scandir", "open_file", "register_session", "delete_session", "reset_connection_cache"}
WRITE_BITS = 0x2 | 0x4 | 0x10 | 0x40 | 0x100 | 0x10000 | 0x40000 | 0x80000 | 0x40000000 | 0x10000000
DELETE_ON_CLOSE = 0x1000
FILE_OPEN = 1
ALLOWED_IOCTL = {
    0x00140204,  # FSCTL_VALIDATE_NEGOTIATE_INFO
    0x001401FC,  # FSCTL_QUERY_NETWORK_INTERFACE_INFO
    0x00060194,  # FSCTL_DFS_GET_REFERRALS
    0x000601B0,  # FSCTL_DFS_GET_REFERRALS_EX
    0x000900A8,  # FSCTL_GET_REPARSE_POINT
    0x001401D4,  # FSCTL_LMR_REQUEST_RESILIENCY
}


def _mode_of(node: ast.Call) -> str | None:
    for kw in node.keywords:
        if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
            return str(kw.value.value)
    if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
        return str(node.args[1].value)
    return None


def scan_source(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(path))
    problems = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        owner = node.func.value
        if isinstance(owner, ast.Name) and owner.id == "smbclient":
            if node.func.attr not in ALLOWED_SMB:
                problems.append(f"{path.name}:{node.lineno} smbclient.{node.func.attr}")
            if node.func.attr == "open_file" and _mode_of(node) != "rb":
                problems.append(f"{path.name}:{node.lineno} open_file mode {_mode_of(node)!r}")
    if path.name == "smb_io.py":
        for word in FORBIDDEN_WORDS:
            if any(token == word for token in _tokens(text)):
                problems.append(f"smb_io.py contains {word}")
        if 'mode="rb"' not in text:
            problems.append("smb_io.py does not open mode rb")
    return problems


def _tokens(text: str) -> list[str]:
    out = []
    word = []
    for ch in text:
        if ch.isalnum() or ch == "_":
            word.append(ch)
        elif word:
            out.append("".join(word))
            word = []
    if word:
        out.append("".join(word))
    return out


def test_scanner_flags_a_write(tmp_path: Path):
    bad = tmp_path / "smb_io.py"
    bad.write_text('import smbclient\nsmbclient.remove(r"\\\\host\\share\\file")\n')
    found = scan_source(bad)
    assert any("remove" in item for item in found)
    opened = tmp_path / "open.py"
    opened.write_text('import smbclient\nsmbclient.open_file(r"\\\\h\\s\\f", mode="wb")\n')
    assert any("mode" in item for item in scan_source(opened))


def test_package_has_no_forbidden_smb_calls():
    problems = []
    for path in sorted(ROOT.rglob("*.py")):
        if "tests" in path.parts:
            continue
        problems.extend(scan_source(path))
    assert problems == []
    blob = "\n".join(path.read_text(encoding="utf-8") for path in ROOT.rglob("*.py") if "tests" not in path.parts)
    assert "net use" not in blob.lower()
    assert "mount_smbfs" not in blob


class _Guard:
    """Stand-in for smbclient. Any call other than stat, scandir, or open_file(rb) fails the test."""

    def __init__(self, shares: dict[str, Path]) -> None:
        self.shares = shares
        self.calls: list[tuple] = []

    def _local(self, unc: str) -> Path:
        body = unc[2:] if unc.startswith("\\\\") else unc
        host, _, rest = body.partition("\\")
        share, _, rel = rest.partition("\\")
        root = self.shares.get(share)
        if root is None:
            raise FileNotFoundError(unc)
        path = root if not rel else root.joinpath(*rel.replace("\\", "/").split("/"))
        return path

    def stat(self, path, **kwargs):
        self.calls.append(("stat", path))
        local = self._local(path)
        if not local.exists():
            raise FileNotFoundError(path)
        return local.stat()

    def scandir(self, path, **kwargs):
        self.calls.append(("scandir", path))
        local = self._local(path)
        if not local.is_dir():
            raise FileNotFoundError(path)
        entries = [_Entry(child) for child in local.iterdir()]
        return _Scan(entries)

    def open_file(self, path, mode="r", **kwargs):
        self.calls.append(("open_file", mode, kwargs.get("share_access"), path))
        if mode != "rb":
            raise AssertionError(f"open_file mode {mode}")
        if kwargs.get("share_access") != "rwd":
            raise AssertionError(f"open_file share_access {kwargs.get('share_access')!r} is exclusive")
        local = self._local(path)
        return local.open("rb")

    def register_session(self, *args, **kwargs):
        self.calls.append(("register_session",))
        return None

    def delete_session(self, *args, **kwargs):
        self.calls.append(("delete_session",))
        return None

    def reset_connection_cache(self, *args, **kwargs):
        self.calls.append(("reset_connection_cache",))
        return None

    def __getattr__(self, name):
        def forbidden(*_args, **_kwargs):
            raise AssertionError(f"forbidden smbclient.{name}")

        return forbidden


class _Entry:
    def __init__(self, path: Path) -> None:
        self.name = path.name
        self._path = path

    def is_dir(self) -> bool:
        return self._path.is_dir()

    def stat(self):
        return self._path.stat()


class _Scan:
    def __init__(self, entries) -> None:
        self._entries = entries

    def __iter__(self):
        return iter(self._entries)

    def close(self) -> None:
        return None


def test_monkeypatched_smbclient_cannot_be_called_except_to_read(tmp_path: Path, monkeypatch):
    from host.asiair import smb_io

    share = tmp_path / "emmc"
    write_fits(share / "Autorun/Light/M42/Light_guard_0001.fit", pattern=4, mtime=time.time() - 30)
    write_fits(share / "Autorun/Dark/Dark_0001.fit", image_type="Dark", pattern=8, mtime=time.time() - 30)
    before = tree_signature(share)
    guard = _Guard({"EMMC Images": share})
    monkeypatch.setattr(smb_io, "smbclient", guard)

    class Transport:
        def probe(self, host, port, timeout):
            return host == "10.0.0.1"

        def connect(self, host, port):
            return smb_io.SmbSession(host, port)

        def bonjour(self, timeout):
            return []

    source = create_source(
        dict(FAST, settle_interval_s=0, scan_interval_s=0),
        FakePlatform(ssid="ASIAIR_GUARD"),
        tmp_path / "data",
        tmp_path / "root",
        transport=Transport(),
    )
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) == 1, detail="guarded read did not pull the light")
    finally:
        source.stop()
    assert tree_signature(share) == before
    assert guard.calls
    assert {name for name, *_rest in guard.calls} <= ALLOWED_SMB
    assert all(call[1] == "rb" and call[2] == "rwd" for call in guard.calls if call[0] == "open_file")
    assert sink.frames[0].sha256 == hashlib.sha256((share / "Autorun/Light/M42/Light_guard_0001.fit").read_bytes()).hexdigest()


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _wait_port(port: int, timeout: float = 8) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    raise AssertionError(f"sim did not listen on {port}")


@pytest.mark.sim
def test_smb_write_sim_receives_no_mutating_command(tmp_path: Path, monkeypatch):
    if os.environ.get("CI", "").lower() == "true":
        import impacket  # noqa: F401
        import smbprotocol
    else:
        pytest.importorskip("impacket")
        smbprotocol = pytest.importorskip("smbprotocol")
    from smbprotocol.connection import Connection
    from smbprotocol.header import Commands

    share = tmp_path / "share"
    write_fits(share / "Autorun/Light/M42/Light_sim_0001.fit", pattern=6, mtime=time.time() - 20)
    before = tree_signature(share)
    port = _free_port()
    script = REPO / "scripts" / "smb_write_sim.py"
    proc = subprocess.Popen(
        [sys.executable, str(script), str(port), str(share)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    seen: list[str] = []
    original = Connection._send

    def _value(message, key):
        field = message[key]
        return int(field.get_value() if hasattr(field, "get_value") else field)

    def recording(self, messages, *args, **kwargs):
        for message in messages:
            command = int(message.COMMAND)
            name = _command_name(command)
            seen.append(name)
            if command == Commands.SMB2_CREATE:
                access = _value(message, "desired_access")
                options = _value(message, "create_options")
                disposition = _value(message, "create_disposition")
                if access & WRITE_BITS:
                    raise AssertionError(f"CREATE requested write access {access:#x}")
                if options & DELETE_ON_CLOSE:
                    raise AssertionError("CREATE delete-on-close")
                if disposition != FILE_OPEN:
                    raise AssertionError(f"CREATE disposition {disposition}")
            elif command in (Commands.SMB2_WRITE, Commands.SMB2_SET_INFO, Commands.SMB2_LOCK, Commands.SMB2_FLUSH):
                raise AssertionError(f"mutating SMB2 command {name}")
            elif command == Commands.SMB2_IOCTL:
                code = _value(message, "ctl_code")
                if code not in ALLOWED_IOCTL:
                    raise AssertionError(f"IOCTL {code:#x} is not a read-only query")
        return original(self, messages, *args, **kwargs)

    monkeypatch.setattr(Connection, "_send", recording)
    source = None
    try:
        _wait_port(port)
        source = create_source(
            dict(FAST, manual_host=f"127.0.0.1:{port}", manual_only=True, settle_interval_s=0, scan_interval_s=0.05),
            FakePlatform(),
            tmp_path / "data",
            tmp_path / "root",
        )
        sink = MemorySink()
        source.start(sink)
        wait_until(lambda: len(sink.frames) == 1, timeout=20, detail="sim pull failed")
        assert sink.frames[0].size > 0
    finally:
        if source is not None:
            source.stop()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        try:
            import smbclient

            smbclient.reset_connection_cache(fail_on_error=False)
        except Exception:
            pass
    assert seen, "the hook logged no SMB2 commands"
    assert "SMB2_WRITE" not in seen
    assert "SMB2_SET_INFO" not in seen
    assert tree_signature(share) == before
    # The log is the proof the writable server was only asked to read.
    assert "SMB2_READ" in seen or "SMB2_CREATE" in seen


@pytest.mark.sim
def test_real_size_frame_over_a_throttled_link(tmp_path: Path):
    """52,188,480-byte light through qa/throttle_proxy.py in front of the writable sim."""
    if os.environ.get("CI", "").lower() == "true":
        import impacket  # noqa: F401
    else:
        pytest.importorskip("impacket")
    share = tmp_path / "share"
    path = share / "Autorun/Light/M42/Light_M42_60.0s_Bin1_gain100_20261121-213012_-10.0C_0013.fit"
    size = write_fits(path, naxis1=6248, naxis2=4176, pattern=3, mtime=time.time() - 30)
    assert size == 52_188_480
    before = tree_signature(share)
    target = _free_port()
    listen = _free_port()
    sim = subprocess.Popen(
        [sys.executable, str(REPO / "scripts" / "smb_write_sim.py"), str(target), str(share)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    proxy = subprocess.Popen(
        [sys.executable, str(REPO / "qa" / "throttle_proxy.py"), str(listen), str(target), "40"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    import tracemalloc

    source = None
    tracemalloc.start()
    try:
        _wait_port(target)
        _wait_port(listen)
        source = create_source(
            dict(FAST, manual_host=f"127.0.0.1:{listen}", manual_only=True, settle_interval_s=0, scan_interval_s=0.05),
            FakePlatform(),
            tmp_path / "data",
            tmp_path / "root",
        )
        sink = MemorySink()
        t0 = time.perf_counter()
        source.start(sink)
        wait_until(lambda: len(sink.frames) == 1, timeout=60, detail="throttled pull did not finish")
        _current, peak = tracemalloc.get_traced_memory()
        elapsed = time.perf_counter() - t0
    finally:
        tracemalloc.stop()
        if source is not None:
            source.stop()
        for proc in (proxy, sim):
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        try:
            import smbclient

            smbclient.reset_connection_cache(fail_on_error=False)
        except Exception:
            pass
    assert sink.frames[0].size == size
    assert sink.frames[0].sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert peak < 32 * 1024 * 1024
    assert tree_signature(share) == before
    print(f"MEASURE throttled size={size} peak_bytes={peak} seconds={elapsed:.2f}")


def _command_name(command: int) -> str:
    from smbprotocol.header import Commands

    for name, value in vars(Commands).items():
        if value == command and name.startswith("SMB2_"):
            return name
    return f"SMB2_{command:#x}"
