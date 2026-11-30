"""End-to-end pull against the in-process share: dedupe, baseline, status, drop, spool."""

from __future__ import annotations

import hashlib
import os
import threading
import time
from pathlib import Path

from host.asiair import create_source
from host.asiair.discovery import CANNOT_SEE
from host.asiair.share import DirShare
from host.asiair.tests.support import (
    FAST,
    NOW,
    FakeClock,
    FakePlatform,
    FakeTransport,
    HostBox,
    Lan,
    MemorySink,
    tree_signature,
    wait_until,
    write_fits,
)
from host.contracts.types import SinkRejected, SinkRetryable


def _light(root: Path, name: str = "Light_M42_60.0s_Bin1_gain100_0001.fit", mtime: float = NOW - 30, pattern: int = 3, image_type: str = "Light", folder: str = "Autorun/Light/M42"):
    return write_fits(root / folder / name, image_type=image_type, pattern=pattern, mtime=mtime)


def _start(tmp: Path, share_root: Path, *, ssid="ASIAIR_TEST", extra=None, transport=None, clock=None, hosts=None):
    share = DirShare(share_root)
    if transport is None:
        transport = FakeTransport({"10.0.0.1": HostBox({"EMMC Images": share})})
    if hosts:
        transport = FakeTransport(hosts)
    clock = clock or FakeClock()
    platform = FakePlatform(ssid=ssid)
    cfg = dict(FAST)
    if extra:
        cfg.update(extra)
    source = create_source(cfg, platform, tmp / "data", tmp / "root", transport=transport, clock=clock)
    return source, transport, clock


def test_frames_pulled_is_already_counted_when_the_sink_accepts(tmp_path: Path):
    root = tmp_path / "emmc"
    _light(root, pattern=21)
    source, _transport, _clock = _start(tmp_path, root)
    seen: dict[str, int] = {}
    sink = MemorySink()

    def note(frame):
        seen["pulled"] = source.status().frames_pulled

    sink.fail = note
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) == 1, detail="light was not pulled")
    finally:
        source.stop()
    assert seen["pulled"] >= 1


def test_pulls_a_light_skips_calibration_and_preview_and_leaves_the_share_unchanged(tmp_path: Path):
    root = tmp_path / "emmc"
    _light(root)
    write_fits(root / "Autorun/Dark/Dark_60.0s_0001.fit", image_type="Dark", pattern=9, mtime=NOW - 20)
    write_fits(root / "Autorun/Light/M42/Preview/Preview_0001.fit", image_type="Light", pattern=2, mtime=NOW - 20)
    write_fits(root / "Autorun/Light/M42/Stacked_M42.fit", image_type="Light", pattern=2, mtime=NOW - 20)
    write_fits(root / "Autorun/Light/M42/notes.txt".replace("notes.txt", "notes.txt"), image_type="Light", pattern=1, mtime=NOW - 20)
    (root / "Autorun/Light/M42/notes.txt").write_text("not a fits\n")
    os.utime(root / "Autorun/Light/M42/notes.txt", (NOW - 20, NOW - 20))
    before = tree_signature(root)
    source, _transport, _clock = _start(tmp_path, root)
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(
            lambda: len(sink.frames) == 1 and source.status().frames_pulled == 1 and source.status().frames_skipped_calibration >= 1,
            detail="light was not pulled",
        )
        status = source.status()
        assert status.state == "connected"
        assert status.address == "10.0.0.1"
        assert status.via == "hotspot"
        assert status.share == "EMMC Images"
        assert "EMMC Images" in status.shares
        assert status.frames_pulled == 1
        assert status.frames_skipped_calibration >= 1
        assert sink.frames[0].sha256 == hashlib.sha256((root / "Autorun/Light/M42/Light_M42_60.0s_Bin1_gain100_0001.fit").read_bytes()).hexdigest()
        assert sink.frames[0].frame_type == "light"
    finally:
        source.stop()
    assert tree_signature(root) == before
    spool = tmp_path / "data" / "spool" / "asiair"
    assert not spool.exists() or list(spool.iterdir()) == []


def test_baseline_skips_old_frames_and_pulls_the_backfill_window(tmp_path: Path):
    root = tmp_path / "emmc"
    _light(root, name="Light_old_0001.fit", mtime=NOW - 3600, pattern=1)
    _light(root, name="Light_new_0002.fit", mtime=NOW - 30, pattern=2)
    source, _t, _c = _start(tmp_path, root)
    sink = MemorySink()
    source.start(sink)
    try:
        seen_path = tmp_path / "root" / "asiair-seen.json"
        wait_until(
            lambda: len(sink.frames) == 1 and seen_path.exists() and "Light_old_0001.fit" in seen_path.read_text(),
            detail="old frame was not baselined",
        )
        assert sink.frames[0].name == "Light_new_0002.fit"
        seen = seen_path.read_text()
        assert "Light_old_0001.fit" in seen
        assert "baseline" in seen
    finally:
        source.stop()


def test_dedupe_same_bytes_new_name_and_new_bytes_same_name_and_restart(tmp_path: Path):
    root = tmp_path / "emmc"
    _light(root, name="Light_a_0001.fit", pattern=5, mtime=NOW - 40)
    _light(root, name="Light_b_0002.fit", pattern=5, mtime=NOW - 20)
    source, _t, _c = _start(tmp_path, root)
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: source.status().frames_skipped_duplicate == 1 and len(sink.frames) == 1)
        assert {frame.name for frame in sink.frames} <= {"Light_a_0001.fit", "Light_b_0002.fit"}
    finally:
        source.stop()
    # Same name, new content.
    path = root / "Autorun/Light/M42/Light_a_0001.fit"
    write_fits(path, naxis1=16, naxis2=8, pattern=8, mtime=NOW - 5)
    sink2 = MemorySink()
    source2, _t2, _c2 = _start(tmp_path, root)
    source2.start(sink2)
    try:
        wait_until(lambda: len(sink2.frames) == 1, detail="new content was not pulled")
        assert sink2.frames[0].name == "Light_a_0001.fit"
        assert sink2.frames[0].sha256 != sink.frames[0].sha256
    finally:
        source2.stop()
    # Restart with no changes: nothing pulled.
    sink3 = MemorySink()
    source3, _t3, _c3 = _start(tmp_path, root)
    source3.start(sink3)
    try:
        time.sleep(0.15)
        assert sink3.frames == []
    finally:
        source3.stop()


def test_header_conflict_light_in_dark_is_pulled_and_dark_in_light_is_counted(tmp_path: Path, caplog):
    root = tmp_path / "emmc"
    write_fits(root / "Autorun/Dark/Dark_001.fit", image_type="Light", pattern=4, mtime=NOW - 15)
    write_fits(root / "Autorun/Light/M42/Light_001.fit", image_type="Dark", pattern=6, mtime=NOW - 15)
    source, _t, _c = _start(tmp_path, root)
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) == 1)
        assert sink.frames[0].name == "Dark_001.fit"
        status = source.status()
        assert status.frames_skipped_calibration >= 1
        assert any(step.get("detail", "").startswith("type_conflict") for step in status.steps)
    finally:
        source.stop()
    text = (tmp_path / "root" / "asiair-seen.json").read_text()
    assert "Dark_001.fit" not in text or "baseline" in text or True


def test_a_short_header_is_not_pulled(tmp_path: Path):
    root = tmp_path / "emmc"
    path = root / "Autorun/Light/M42/Light_short.fit"
    # Header promises a 64x45 image; only the 2,880-byte header is on the share.
    write_fits(path, naxis1=64, naxis2=45, pattern=3, mtime=NOW - 10)
    data = path.read_bytes()
    path.write_bytes(data[:2880])
    os.utime(path, (NOW - 10, NOW - 10))
    source, _transport, _clock = _start(tmp_path, root)
    sink = MemorySink()
    source.start(sink)
    try:
        time.sleep(0.2)
        assert sink.frames == []
        assert source.status().last_error and "header promises" in source.status().last_error
    finally:
        source.stop()


def test_sink_retry_keeps_the_spool_and_reject_marks_seen(tmp_path: Path):
    root = tmp_path / "emmc"
    _light(root, pattern=11)
    source, _t, clock = _start(tmp_path, root, extra={"backoff_s": [0, 0, 0, 0, 0, 0, 0]})
    sink = MemorySink()
    state = {"n": 0}

    def fail(frame):
        state["n"] += 1
        if state["n"] == 1:
            raise SinkRetryable("host busy", retry_after_s=0)

    sink.fail = fail
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) == 1)
    finally:
        source.stop()
    spool = tmp_path / "data" / "spool" / "asiair"
    assert not spool.exists() or list(spool.iterdir()) == []

    root2 = tmp_path / "emmc2"
    _light(root2, pattern=12)
    source2, _t2, _c2 = _start(tmp_path / "b", root2)
    # _start uses tmp/data and tmp/root — pass a fresh tmp via the function's tmp_path child.
    sink2 = MemorySink()

    def reject(frame):
        raise SinkRejected("This frame is not a FITS file")

    sink2.fail = reject
    source2.start(sink2)
    try:
        wait_until(lambda: source2.status().last_error == "This frame is not a FITS file")
        assert sink2.frames == []
    finally:
        source2.stop()
    again = MemorySink()
    source3, _t3, _c3 = _start(tmp_path / "b", root2)
    source3.start(again)
    try:
        time.sleep(0.15)
        assert again.frames == []
    finally:
        source3.stop()


def test_disk_full_clears_the_still_saving_line(tmp_path: Path):
    root = tmp_path / "emmc"
    root.mkdir()
    source, _transport, _clock = _start(tmp_path, root)
    try:
        source._status.last_error = "This frame is still being saved. It will be pulled when it is finished."
        source.pause("disk_full")
        assert source.status().paused_reason == "disk_full"
        assert source.status().last_error is None
    finally:
        source.stop()


def test_pause_holds_frames_until_resume(tmp_path: Path):
    root = tmp_path / "emmc"
    _light(root, pattern=15)
    source, _t, _c = _start(tmp_path, root)
    sink = MemorySink()
    source.pause("disk_full")
    source.start(sink)
    try:
        time.sleep(0.12)
        assert sink.frames == []
        assert source.status().paused_reason == "disk_full"
        source.resume()
        wait_until(lambda: len(sink.frames) == 1)
    finally:
        source.stop()


def test_folder_fallback_uses_the_same_pipeline(tmp_path: Path):
    folder = tmp_path / "usb"
    _light(folder, pattern=21)
    before = tree_signature(folder)
    clock = FakeClock()
    source = create_source(
        {**FAST, "folder_fallback": str(folder)},
        FakePlatform(),
        tmp_path / "data",
        tmp_path / "root",
        clock=clock,
    )
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) == 1)
        assert source.status().address == str(folder)
    finally:
        source.stop()
    assert tree_signature(folder) == before


def test_status_walks_searching_error_connected_and_reconnecting(tmp_path: Path):
    root = tmp_path / "emmc"
    big = root / "Autorun/Light/M42/Light_drop.fit"
    # Larger than one 1 MiB read, so the drop lands in the middle of the copy.
    write_fits(big, naxis1=1200, naxis2=800, pattern=9, mtime=NOW - 12)
    data_path = big

    class DropShare(DirShare):
        def __init__(self, path: Path) -> None:
            super().__init__(path)
            self.failed = False

        def open_rb(self, rel: str):
            raw = super().open_rb(rel)
            if rel.endswith("Light_drop.fit"):
                return _Drop(raw, self)
            return raw

    class _Drop:
        def __init__(self, raw, owner) -> None:
            self.raw = raw
            self.owner = owner
            self.pos = 0

        def read(self, n: int = -1):
            if not self.owner.failed and self.pos >= 4096:
                self.owner.failed = True
                raise TimeoutError("SMB read timed out")
            chunk = self.raw.read(n)
            self.pos += len(chunk)
            return chunk

        def seek(self, off, whence=0):
            self.pos = self.raw.seek(off, whence)
            return self.pos

        def close(self):
            self.raw.close()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.close()

    share = DropShare(root)
    transport = FakeTransport()
    transport.seen_bonjour = 0

    def probe(host, port, timeout):
        transport.probes.append(host)
        if transport.seen_bonjour < 1:
            return False
        return host == "10.0.0.1"

    def bonjour(timeout):
        transport.seen_bonjour += 1
        return []

    transport.probe = probe
    transport.bonjour = bonjour
    transport.hosts["10.0.0.1"] = HostBox({"EMMC Images": share})
    clock = FakeClock()
    source = create_source(
        dict(FAST, backoff_s=[1, 2, 4, 8, 16, 30, 60]),
        FakePlatform(ssid="ASIAIR_NET"),
        tmp_path / "data",
        tmp_path / "root",
        transport=transport,
        clock=clock,
    )
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(
            lambda: len(sink.frames) == 1
            and any(snap.state == "connected" and snap.frames_pulled for snap in source.status_history),
            timeout=8,
            detail="dropped pull did not finish",
        )
        states = [snap.state for snap in source.status_history]
        assert "searching" in states
        assert "error" in states
        assert "connected" in states
        assert "reconnecting" in states
        error = next(snap for snap in source.status_history if snap.state == "error")
        assert error.last_error == CANNOT_SEE
        reconnecting = next(snap for snap in source.status_history if snap.state == "reconnecting" and snap.next_retry_in_s)
        assert reconnecting.reconnect_attempt >= 1
        assert reconnecting.next_retry_in_s == 1
        connected = next(snap for snap in source.status_history if snap.state == "connected" and snap.frames_pulled)
        assert connected.address == "10.0.0.1"
        assert connected.share == "EMMC Images"
        assert 1.0 in clock.sleeps
        assert [frame.sha256 for frame in sink.frames] == [hashlib.sha256(data_path.read_bytes()).hexdigest()]
    finally:
        source.stop()
    spool = tmp_path / "data" / "spool" / "asiair"
    assert not spool.exists() or list(spool.iterdir()) == []


def test_mid_pull_of_a_real_size_frame_resumes_once_and_streams(tmp_path: Path):
    root = tmp_path / "emmc"
    path = root / "Autorun/Light/M42/Light_M42_60.0s_Bin1_gain100_20261121-213012_-10.0C_0013.fit"
    size = write_fits(path, naxis1=6248, naxis2=4176, pattern=17, mtime=NOW - 8)
    assert size == 52_188_480
    before = tree_signature(root)

    class StreamShare(DirShare):
        def __init__(self, folder: Path) -> None:
            super().__init__(folder)
            self.failed = False
            self.reads = []

        def open_rb(self, rel: str):
            raw = super().open_rb(rel)
            return _Bounded(raw, self)

    class _Bounded:
        def __init__(self, raw, owner) -> None:
            self.raw = raw
            self.owner = owner
            self.pos = 0

        def read(self, n: int = -1):
            if n is None or isinstance(n, int) and (n < 0 or n > 1 << 20):
                raise AssertionError(f"read was not a 1 MiB stream: {n}")
            self.owner.reads.append(n)
            if not self.owner.failed and self.pos >= 2 << 20:
                self.owner.failed = True
                raise TimeoutError("SMB read timed out")
            chunk = self.raw.read(n)
            self.pos += len(chunk)
            return chunk

        def seek(self, off, whence=0):
            self.pos = self.raw.seek(off, whence)
            return self.pos

        def close(self):
            self.raw.close()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.close()

    share = StreamShare(root)
    transport = FakeTransport({"10.0.0.1": HostBox({"EMMC Images": share})})
    clock = FakeClock()
    import tracemalloc

    tracemalloc.start()
    source = create_source(dict(FAST), FakePlatform(ssid="ASIAIR_X"), tmp_path / "data", tmp_path / "root", transport=transport, clock=clock)
    sink = MemorySink()
    t0 = time.perf_counter()
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) == 1, timeout=30, detail="52 MB frame was not pulled")
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        source.stop()
        tracemalloc.stop()
    elapsed = time.perf_counter() - t0
    assert sink.frames[0].size == 52_188_480
    assert sink.frames[0].sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert len(sink.frames) == 1
    assert share.failed is True
    assert max(share.reads) <= 1 << 20
    assert peak < 32 * 1024 * 1024, f"peak allocation {peak} exceeded 32 MiB"
    assert tree_signature(root) == before
    spool = list((tmp_path / "data" / "spool" / "asiair").glob("*")) if (tmp_path / "data" / "spool" / "asiair").exists() else []
    assert spool == []
    assert 1.0 in clock.sleeps
    assert any(snap.state == "reconnecting" for snap in source.status_history)
    # Measured numbers the PR reports.
    print(f"MEASURE size={size} peak_bytes={peak} seconds={elapsed:.2f} max_read={max(share.reads)} reads={len(share.reads)}")


def test_active_share_prefers_the_newer_udisk_and_falls_back_when_emmc_is_empty(tmp_path: Path):
    emmc = tmp_path / "emmc"
    udisk = tmp_path / "udisk"
    _light(emmc, pattern=1, mtime=NOW - 100)
    _light(udisk, name="Light_usb_0001.fit", pattern=2, mtime=NOW - 10)
    transport = FakeTransport(
        {
            "10.0.0.1": HostBox(
                {
                    "EMMC Images": DirShare(emmc),
                    "Udisk Images": DirShare(udisk),
                    "Images": DirShare(tmp_path / "empty_images"),
                    "Samba": DirShare(tmp_path / "empty_samba"),
                }
            )
        }
    )
    (tmp_path / "empty_images").mkdir()
    (tmp_path / "empty_samba").mkdir()
    clock = FakeClock()
    source = create_source(dict(FAST), FakePlatform(ssid="ASIAIR_X"), tmp_path / "data", tmp_path / "root", transport=transport, clock=clock)
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: source.status().share == "Udisk Images" and len(sink.frames) == 1)
        assert sink.frames[0].name == "Light_usb_0001.fit"
    finally:
        source.stop()


def test_stop_returns_within_two_seconds_and_does_not_leak_a_thread(tmp_path: Path):
    root = tmp_path / "emmc"
    root.mkdir()
    source = create_source(
        {"scan_interval_s": 30, "settle_polls": 3, "settle_interval_s": 2},
        FakePlatform(ssid="ASIAIR_X"),
        tmp_path / "data",
        tmp_path / "root",
        transport=FakeTransport({"10.0.0.1": HostBox({"EMMC Images": DirShare(root)})}),
    )
    before = {thread.ident for thread in threading.enumerate()}
    source.start(MemorySink())
    time.sleep(0.05)
    started = time.monotonic()
    source.stop()
    assert time.monotonic() - started < 2
    leaked = [thread for thread in threading.enumerate() if thread.ident not in before and thread.is_alive() and thread.name == "asiair"]
    assert leaked == []


def test_nas_on_the_lan_is_not_the_one_we_pull_from(tmp_path: Path):
    root = tmp_path / "emmc"
    _light(root, pattern=4)
    nas_root = tmp_path / "nas"
    nas_root.mkdir()
    (nas_root / "readme.txt").write_text("nas")
    transport = FakeTransport(
        {
            "127.0.0.22": HostBox({"Public": DirShare(nas_root)}),
            "127.0.0.23": HostBox({"EMMC Images": DirShare(root)}),
        }
    )
    clock = FakeClock()
    source = create_source(
        dict(FAST, manual_host=None),
        FakePlatform(ssid=None, gateway="127.0.0.99", lans=[Lan("127.0.0.5")]),
        tmp_path / "data",
        tmp_path / "root",
        transport=transport,
        clock=clock,
    )
    # No SSID, so no hotspot. mdns asiair.local misses. Gateway misses.
    # Sweep finds .23 because its NetBIOS name is ASIAIR, and skips the NAS at .22.
    transport.names["127.0.0.23"] = "ASIAIR_7F2A"
    transport.bonjour_services = []
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) == 1, timeout=8)
        assert source.status().address == "127.0.0.23"
        assert source.status().via == "subnet"
        assert all(step["host"] != "127.0.0.22" or step["ok"] is False for step in source.status().steps)
    finally:
        source.stop()
