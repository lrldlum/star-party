"""QA findings against the old bridge SMB client. Each one is a failing test if the port regresses."""

from __future__ import annotations

import os
from pathlib import Path

from host.asiair import create_source
from host.asiair.config import resolve_smb_port
from host.asiair.copying import pull_resumable
from host.asiair.discovery import BonjourHit, DiscoveryEnv, discover
from host.asiair.share import DirEnt
from host.asiair.identify import identify
from host.asiair.names import ASIAIR_SHARES
from host.asiair.settle import Deferred, StableFile, wait_until_stable
from host.asiair.share import DirShare
from host.asiair.tests.support import (
    FAST,
    NOW,
    FakeClock,
    FakePlatform,
    FakeTransport,
    HostBox,
    MemorySink,
    SettleClock,
    wait_until,
    write_fits,
)
from host.asiair.tests.support import fits_header as support_header

PARTIAL_20_9 = 20_908_800  # 2880 * 7260, about 20.9 MB
PARTIAL_39_2 = 39_202_560  # 2880 * 13612, about 39.2 MB
FULL_52 = 52_188_480


def test_br2_open_is_shared_read_only():
    from host.asiair import smb_io

    opened: dict = {}

    class Client:
        ClientConfig = None

        def register_session(self, *args, **kwargs):
            return None

        def open_file(self, path, mode="r", **kwargs):
            opened["mode"] = mode
            opened["share_access"] = kwargs.get("share_access")

            class Handle:
                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return None

            return Handle()

    session = smb_io.SmbSession("10.0.0.1", 445)
    session._ready = True
    share = smb_io.SmbShare(session, "EMMC Images")
    real = smb_io.smbclient
    smb_io.smbclient = Client()
    try:
        share.open_rb("Autorun/Light/x.fit")
    finally:
        smb_io.smbclient = real
    assert opened["mode"] == "rb"
    assert opened["share_access"] == "rwd"


def test_br6_partial_52mb_frames_are_not_stable_and_a_changing_file_never_returns():
    header = support_header("Light", 6248, 4176)

    def stable_partial(size: int):
        def stat():
            return type("S", (), {"size": size, "mtime_ns": 1})()

        return wait_until_stable(
            stat, lambda: header, polls=3, interval_s=2.0, max_wait_s=120, clock=SettleClock(), stop=lambda: False
        )

    for size in (PARTIAL_20_9, PARTIAL_39_2):
        outcome = stable_partial(size)
        assert isinstance(outcome, Deferred), size
        assert "header promises" in outcome.reason
        assert size % 2880 == 0
        assert size < FULL_52

    done = stable_partial(FULL_52)
    assert isinstance(done, StableFile)
    assert done.size == FULL_52

    n = {"i": 0}

    def growing():
        n["i"] += 1
        return type("S", (), {"size": 2880 * n["i"], "mtime_ns": n["i"]})()

    unstable = wait_until_stable(
        growing, lambda: header, polls=3, interval_s=2.0, max_wait_s=8, clock=SettleClock(), stop=lambda: False
    )
    assert isinstance(unstable, Deferred)
    assert not isinstance(unstable, StableFile)


def test_br6_pipeline_does_not_pull_a_short_frame(tmp_path: Path):
    root = tmp_path / "emmc"
    path = root / "Autorun/Light/M42/Light_partial.fit"
    path.parent.mkdir(parents=True)
    path.write_bytes(support_header("Light", 6248, 4176))
    os.truncate(path, PARTIAL_20_9)
    os.utime(path, (NOW - 20, NOW - 20))
    write_fits(root / "Autorun/Light/M42/Light_done.fit", pattern=4, mtime=NOW - 15)
    transport = FakeTransport({"10.0.0.1": HostBox({"EMMC Images": DirShare(root)})})
    source = create_source(
        dict(FAST), FakePlatform(ssid="ASIAIR_X"), tmp_path / "data", tmp_path / "root", transport=transport, clock=FakeClock()
    )
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: any(frame.name == "Light_done.fit" for frame in sink.frames))
        assert all(frame.name != "Light_partial.fit" for frame in sink.frames)
    finally:
        source.stop()


def test_br5_dead_session_is_reset_and_the_error_is_shown(tmp_path: Path, monkeypatch):
    root = tmp_path / "emmc"
    write_fits(root / "Autorun/Light/M42/Light_after.fit", pattern=6, mtime=NOW - 12)
    resets: list[str] = []

    def reset(fail_on_error=True):
        resets.append("reset")

    def delete(host, port=445, connection_cache=None, timeout=60):
        resets.append(f"delete:{host}:{port}")

    monkeypatch.setattr("host.asiair.smb_io.smbclient.reset_connection_cache", reset)
    monkeypatch.setattr("host.asiair.smb_io.smbclient.delete_session", delete)

    class DeadThenLive(DirShare):
        def __init__(self, folder: Path) -> None:
            super().__init__(folder)
            self.hits = 0

        def scandir(self, path: str):
            self.hits += 1
            if self.hits == 1:
                raise RuntimeError("SMB socket was closed")
            return super().scandir(path)

    share = DeadThenLive(root)
    transport = FakeTransport({"10.0.0.1": HostBox({"EMMC Images": share})})
    source = create_source(
        dict(FAST, backoff_s=[0, 0, 0, 0, 0, 0, 0]),
        FakePlatform(ssid="ASIAIR_X"),
        tmp_path / "data",
        tmp_path / "root",
        transport=transport,
        clock=FakeClock(),
    )
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) == 1, timeout=5, detail="pull did not resume after the dead session")
        assert any("SMB socket was closed" in (snap.last_error or "") for snap in source.status_history)
        assert "reset" in resets
    finally:
        source.stop()


def test_br3_bare_share_name_is_not_an_asiair_but_an_asiair_mdns_name_is():
    nas = HostBox({"Images": object(), "Samba": object()}, layout=False)
    transport = FakeTransport({"192.168.1.40": nas})
    missed = discover(
        DiscoveryEnv(transport=transport, gateway="192.168.1.40", mdns_names=[], bonjour_timeout_s=0, local_ips=[])
    )
    assert missed.found is None
    assert any("not an ASIAIR" in step["detail"] for step in missed.steps)

    named = FakeTransport({"asiair.local": HostBox({"Images": object()}, layout=False)})
    found = discover(
        DiscoveryEnv(transport=named, mdns_names=["asiair.local"], gateway=None, bonjour_timeout_s=0, local_ips=[])
    )
    assert found.found is not None
    assert found.found.host == "asiair.local"
    assert found.found.via == "mdns"

    bonjour = FakeTransport({"10.1.1.9": HostBox({"Samba": object()}, layout=False)})
    bonjour.bonjour_services = [BonjourHit("10.1.1.9", name="ASIAIR_7F2A")]
    via_name = discover(DiscoveryEnv(transport=bonjour, mdns_names=[], gateway=None, bonjour_timeout_s=0, local_ips=[]))
    assert via_name.found is not None
    assert via_name.found.via == "bonjour"


class _CopiedAsiairShare:
    """Autorun/ and Plan/ at the share root, the way a NAS looks after a folder copy."""

    def scandir(self, path: str):
        if path.strip("/") == "":
            return [
                DirEnt(name="Autorun", is_dir=True, size=0, mtime_ns=0),
                DirEnt(name="Plan", is_dir=True, size=0, mtime_ns=0),
            ]
        return []

    def stat(self, path: str):
        from host.asiair.share import ShareStat

        return ShareStat(size=0, mtime_ns=0, is_dir=True)

    def open_rb(self, path: str):
        raise FileNotFoundError(path)


def _nas_with_copied_tree() -> HostBox:
    return HostBox({"Images": _CopiedAsiairShare(), "Samba": _CopiedAsiairShare()})


def test_q03_a_nas_with_a_copied_tree_is_not_auto_picked():
    """Layout is not enough. An ASIAIR name or the hotspot ranks first; a NAS is only a maybe."""
    nas = _nas_with_copied_tree()
    asiair = HostBox({"EMMC Images": object()})
    both = FakeTransport({"nas.local": nas, "asiair.local": asiair})
    both.names["nas.local"] = "NAS"
    both.bonjour_services = [BonjourHit("nas.local", name="NAS")]
    picked = discover(
        DiscoveryEnv(transport=both, mdns_names=["asiair.local"], gateway=None, bonjour_timeout_s=0, local_ips=[])
    )
    assert picked.found is not None
    assert picked.found.host == "asiair.local"
    assert picked.found.via == "mdns"
    assert any(step["host"] == "nas.local" and step["detail"] == "possible ASIAIR, confirm" for step in picked.steps)

    alone = FakeTransport({"nas.local": nas})
    alone.names["nas.local"] = "NAS"
    alone.bonjour_services = [BonjourHit("nas.local", name="NAS")]
    missed = discover(
        DiscoveryEnv(transport=alone, mdns_names=["asiair.local"], gateway=None, bonjour_timeout_s=0, local_ips=[])
    )
    assert missed.found is None
    assert any(step["detail"] == "possible ASIAIR, confirm" for step in missed.steps)

    chosen = FakeTransport({"nas.local": nas})
    chosen.names["nas.local"] = "NAS"
    manual = discover(
        DiscoveryEnv(
            transport=chosen,
            manual_host="nas.local",
            manual_only=True,
            mdns_names=[],
            gateway=None,
            bonjour_timeout_s=0,
            local_ips=[],
        )
    )
    assert manual.found is not None
    assert manual.found.host == "nas.local"
    assert manual.found.via == "manual"


def test_br4_udisk_is_a_share_and_reconnect_relists(tmp_path: Path):
    assert ASIAIR_SHARES == ["EMMC Images", "Udisk Images", "Images", "Samba"]
    emmc = tmp_path / "emmc"
    udisk = tmp_path / "udisk"
    write_fits(emmc / "Autorun/Light/M42/Light_emmc.fit", pattern=1, mtime=NOW - 50)
    (udisk / "Autorun/Light/M42").mkdir(parents=True)
    state = {"armed": False}

    class Emmc(DirShare):
        def scandir(self, path: str):
            if state["armed"]:
                state["armed"] = False
                raise ConnectionResetError("Connection reset by peer")
            return super().scandir(path)

    box = HostBox({"EMMC Images": Emmc(emmc), "Udisk Images": DirShare(udisk)})
    transport = FakeTransport({"10.0.0.1": box})
    source = create_source(
        dict(FAST, backoff_s=[0, 0, 0, 0, 0, 0, 0]),
        FakePlatform(ssid="ASIAIR_X"),
        tmp_path / "data",
        tmp_path / "root",
        transport=transport,
        clock=FakeClock(),
    )
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: any(frame.name == "Light_emmc.fit" for frame in sink.frames))
        write_fits(udisk / "Autorun/Light/M42/Light_usb.fit", naxis1=8, naxis2=8, pattern=2, mtime=NOW - 5)
        for child in (emmc / "Autorun/Light/M42").glob("*.fit"):
            child.unlink()
        state["armed"] = True
        wait_until(lambda: any(frame.name == "Light_usb.fit" for frame in sink.frames), timeout=5)
        assert source.status().share == "Udisk Images"
    finally:
        source.stop()


def test_br7_header_first_skips_appledouble_dark_in_light_and_dark_flat():
    apple = identify("Autorun/Light/M42/._Light_0001.fit", support_header("Light", 0, 0))
    assert apple.frame_type is None
    dark_in_light = identify("Autorun/Light/M42/Light_0001.fit", support_header("Dark", 0, 0))
    assert dark_in_light.frame_type == "dark"
    assert dark_in_light.conflict is True
    dark_flat = identify("Autorun/Light/M42/Light_0002.fit", support_header("Dark Flat", 0, 0))
    assert dark_flat.frame_type == "darkflat"


def test_br7_pipeline_does_not_pull_those_frames(tmp_path: Path):
    root = tmp_path / "emmc"
    folder = root / "Autorun/Light/M42"
    write_fits(folder / "Light_real.fit", image_type="Light", pattern=3, mtime=NOW - 10)
    write_fits(folder / "._Light_real.fit", image_type="Light", pattern=4, mtime=NOW - 10)
    write_fits(folder / "Light_dark.fit", image_type="Dark", pattern=5, mtime=NOW - 10)
    write_fits(folder / "Light_darkflat.fit", image_type="Dark Flat", pattern=6, mtime=NOW - 10)
    transport = FakeTransport({"10.0.0.1": HostBox({"EMMC Images": DirShare(root)})})
    source = create_source(
        dict(FAST), FakePlatform(ssid="ASIAIR_X"), tmp_path / "data", tmp_path / "root", transport=transport, clock=FakeClock()
    )
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: [frame.name for frame in sink.frames] == ["Light_real.fit"])
    finally:
        source.stop()


def test_br1_guest_login_disables_secure_negotiate(monkeypatch):
    from host.asiair import smb_io

    seen: dict = {}

    class ClientConfig:
        require_secure_negotiate = True

        def __new__(cls):
            return cls

    class Client:
        def register_session(self, *args, **kwargs):
            seen["negotiate"] = ClientConfig.require_secure_negotiate
            seen["signing"] = kwargs.get("require_signing")
            seen["password"] = kwargs.get("password")
            return None

    client = Client()
    client.ClientConfig = ClientConfig
    monkeypatch.setattr(smb_io, "smbclient", client)
    session = smb_io.SmbSession("10.0.0.1", 445)
    session._login()
    assert seen["negotiate"] is False
    assert seen["signing"] is False
    assert seen["password"] == ""


def test_f01_smb_port_precedence(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("STARPARTY_ASIAIR_SMB_PORT", raising=False)
    assert resolve_smb_port({}) == 445
    assert resolve_smb_port({"smb_port": 1446}) == 1446
    monkeypatch.setenv("STARPARTY_ASIAIR_SMB_PORT", "1445")
    assert resolve_smb_port({"smb_port": 1446}) == 1445
    monkeypatch.setenv("STARPARTY_ASIAIR_SMB_PORT", "nope")
    assert resolve_smb_port({"smb_port": 1446}) == 1446

    monkeypatch.setenv("STARPARTY_ASIAIR_SMB_PORT", "1445")
    ports: list[int] = []
    root = tmp_path / "emmc"
    (root / "Autorun").mkdir(parents=True)
    transport = FakeTransport({"10.0.0.1": HostBox({"EMMC Images": DirShare(root)})})
    real = transport.probe

    def probe(host, port, timeout):
        ports.append(port)
        return real(host, port, timeout)

    transport.probe = probe
    source = create_source(
        dict(FAST, smb_port=1999),
        FakePlatform(ssid="ASIAIR_X"),
        tmp_path / "data",
        tmp_path / "root",
        transport=transport,
        clock=FakeClock(),
    )
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: bool(ports) and source.status().state in {"connected", "error"})
    finally:
        source.stop()
    assert 1445 in ports
    assert 1999 not in ports


def test_br8_resumes_from_the_spool_offset(tmp_path: Path):
    path = tmp_path / "Light.fit"
    size = write_fits(path, naxis1=32, naxis2=20, pattern=9)
    data = path.read_bytes()
    spool = tmp_path / "spool.part"
    held = 4096
    spool.write_bytes(data[:held])
    reads: list[int] = []

    class Cursor:
        def __init__(self) -> None:
            self.pos = 0

        def seek(self, off, _whence=0):
            self.pos = off
            return off

        def read(self, n: int) -> bytes:
            reads.append(self.pos)
            chunk = data[self.pos : self.pos + n]
            self.pos += len(chunk)
            return chunk

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    result = pull_resumable(lambda: Cursor(), spool, size=size, backoff_s=[0], sleep=lambda _s: False)
    assert result.sha256 == __import__("hashlib").sha256(data).hexdigest()
    assert reads[0] == held
    assert spool.read_bytes() == data
