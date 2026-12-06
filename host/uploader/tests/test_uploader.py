"""Acceptance tests for the guest uploader (brief 03)."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import socket
import subprocess
import sys
import threading
import time
from dataclasses import fields
from pathlib import Path

import pytest

from host.contracts.asiair import AsiairStatus
from host.contracts.types import PulledFrame, SinkRejected, SinkStatus
from host.contracts.uploader import UploadTarget
from host.uploader.http_uploader import UPLOADER_PORT, UploaderCrash, create_uploader
from host.uploader.retry import (
    MSG_ACCESS_ENDED,
    MSG_BUSY,
    MSG_DISK_FULL,
    MSG_INVITE_DEAD,
    MSG_NOT_FITS,
    MSG_OFFLINE,
    MSG_TOO_BIG,
    MSG_UNKNOWN_INVITE,
    MSG_UNREACHABLE,
    backoff_seconds,
    parse_retry_after,
)
from host.uploader.run import main
from host.uploader.sent_store import SentStore
from host.uploader.stream import CHUNK_BYTES
from host.uploader.tests.cut_proxy import CutProxy
from host.uploader.tests.fake_host import DEVICE_TOKEN, PARTY_ID, PARTY_NAME, STACK_ID, FakeHost
from host.uploader.tests.fake_platform import FakePlatform
from host.uploader.tests.fitsutil import REAL_ASIAIR_LIGHT_BYTES, sha256_file, write_fits

ROOT = Path(__file__).resolve().parents[3]
SMALL = 23040 + 2880


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0
        self.slept: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.t += seconds


def invite(n: int = 1) -> str:
    return "spi_" + f"{n:032d}"


def frame_for(path: Path, *, name: str | None = None, frame_type: str = "light", remote: str | None = None) -> PulledFrame:
    digest = sha256_file(path)
    return PulledFrame(
        local_path=path,
        name=name or path.name,
        size=path.stat().st_size,
        sha256=digest,
        frame_type=frame_type,  # type: ignore[arg-type]
        remote_key=remote or f"EMMC Images/{path.name}",
        mtime=path.stat().st_mtime,
    )


def http_request(port: int, method: str, path: str, *, token: str | None = None, host: str | None = None,
                 body: dict | None = None, cookie: str | None = None, timeout: float = 5):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    headers = {"Host": host or f"127.0.0.1:{port}"}
    if token:
        headers["X-Uploader-Token"] = token
    if cookie:
        headers["Cookie"] = cookie
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    status = resp.status
    set_cookie = resp.getheader("Set-Cookie")
    conn.close()
    return status, raw, set_cookie


def wait_uploaded(uploader, count: int, timeout: float) -> None:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = uploader.status()
        if last.uploaded >= count and last.queued == 0 and last.uploading == 0:
            return
        time.sleep(0.02)
    raise AssertionError(f"uploaded={None if last is None else last.uploaded} queued={None if last is None else last.queued} error={None if last is None else last.last_error}")


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setenv("STARPARTY_HOME", str(tmp_path))
    host = FakeHost(tmp_path / "host-data")
    platform = FakePlatform(tmp_path)
    root = tmp_path / "uploader"
    uploader = create_uploader(root, platform, {"schema_version": 1, "uploader": {"source": "asiair", "folder": None}, "asiair": {}})
    yield {"up": uploader, "host": host, "platform": platform, "root": root, "home": tmp_path}
    uploader.stop()
    host.close()


def test_parse_retry_after_and_jitter():
    assert parse_retry_after(None) is None
    assert parse_retry_after("0") == 0
    assert parse_retry_after("5") == 5
    assert parse_retry_after("1000") == 600
    assert parse_retry_after("not-a-date") is None
    low = backoff_seconds(1, lambda: 0.0)
    high = backoff_seconds(1, lambda: 1.0)
    assert low == pytest.approx(1.5)
    assert high == pytest.approx(2.5)
    assert backoff_seconds(2, lambda: 0.5) == pytest.approx(4.0)
    assert backoff_seconds(20, lambda: 0.5) == pytest.approx(30.0)


def test_sent_store_fsyncs_and_loads_once(tmp_path, monkeypatch):
    calls = []
    real = os.fsync

    def wrapped(fd):
        calls.append(fd)
        return real(fd)

    monkeypatch.setattr(os, "fsync", wrapped)
    path = tmp_path / "sent-sha256.txt"
    store = SentStore(path)
    digest = "ab" * 32
    store.add("http://127.0.0.1:9", 1, digest)
    store.add("http://127.0.0.1:9", 1, digest)
    assert calls, "sent-store must fsync after the line"
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines == [f"http://127.0.0.1:9\t1\t{digest}"]
    again = SentStore(path)
    assert again.contains("http://127.0.0.1:9", 1, digest)
    assert not again.contains("http://127.0.0.1:9", 2, digest)
    assert len(again) == 1


def test_redeem_and_messages(rig):
    up, host, root = rig["up"], rig["host"], rig["root"]
    good = invite(1)
    host.allow(good, "ok")
    host.allow(invite(2), "revoked")
    up.configure(UploadTarget(host.base_url, good))
    assert up.public_status()["message"] == f"Connected to 127.0.0.1:{host.port}, party {PARTY_NAME}"
    secret = json.loads((root / "secrets.json").read_text(encoding="utf-8"))
    assert secret["device_token"] == DEVICE_TOKEN
    assert secret["party_id"] == 1
    assert secret["stack_id"] == STACK_ID
    assert secret["expires_at"]
    assert (root / "secrets.json").stat().st_mode & 0o777 == 0o600
    public = (root / "config.json").read_text(encoding="utf-8")
    assert good not in public
    assert DEVICE_TOKEN not in public
    page = up.open_page(0)
    status_code, raw, _ = http_request(up.port, "GET", "/", token=None)
    assert status_code == 200
    assert good.encode() not in raw
    assert DEVICE_TOKEN.encode() not in raw
    _, status_raw, _ = http_request(up.port, "GET", "/uploader/status", token=up.run_token)
    assert good.encode() not in status_raw
    assert DEVICE_TOKEN.encode() not in status_raw
    assert page.startswith("http://127.0.0.1:")

    with pytest.raises(SinkRejected, match="Unknown invite"):
        up.configure(UploadTarget(host.base_url, invite(9)))
    assert up.public_status()["message"] == MSG_UNKNOWN_INVITE

    with pytest.raises(SinkRejected, match="no longer valid"):
        up.configure(UploadTarget(host.base_url, invite(2)))
    assert up.public_status()["message"] == MSG_INVITE_DEAD


def test_upl2_startup_sweeps_only_partial_spool_files(tmp_path):
    """UPL-2: a restart deletes leftover .partial files and leaves queued frames."""
    root = tmp_path / "uploader"
    spool = root / "spool"
    spool.mkdir(parents=True)
    digest = "ab" * 32
    frame = spool / digest
    frame.write_bytes(b"fits-bytes")
    partial = spool / f".{digest}.partial"
    partial.write_bytes(b"half")
    other = spool / "notes.txt"
    other.write_bytes(b"keep")
    queue = {
        "items": [{
            "sha256": digest,
            "local_path": str(frame),
            "name": "Light.fit",
            "size": frame.stat().st_size,
            "frame_type": "light",
            "rig": "default",
            "remote_key": "EMMC Images/Light.fit",
            "state": "queued",
        }]
    }
    (root / "queue.json").write_text(json.dumps(queue), encoding="utf-8")
    create_uploader(root, FakePlatform(tmp_path), {"schema_version": 1})
    assert frame.is_file()
    assert other.is_file()
    assert not partial.exists()


def test_upl1_copy_lands_before_the_frame_is_queued(rig, monkeypatch):
    """UPL-1: a delay between the spool copy and enqueue must not mark the frame missing."""
    up, host = rig["up"], rig["host"]
    token = invite(31)
    host.allow(token)
    up.configure(UploadTarget(host.base_url, token))
    path = rig["home"] / "gap.fit"
    write_fits(path, SMALL, "gap")
    item = frame_for(path)
    replaced: list[Path] = []
    real_replace = os.replace

    def record_replace(src, dst):
        replaced.append(Path(dst))
        return real_replace(src, dst)

    monkeypatch.setattr(os, "link", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("cross-device")))
    monkeypatch.setattr(os, "replace", record_replace)
    original = up._retain
    copied = threading.Event()
    release = threading.Event()

    def retain_then_wait(frame):
        stored = original(frame)
        copied.set()
        assert release.wait(5), "accept did not stay paused between copy and enqueue"
        return stored

    up._retain = retain_then_wait
    worker = threading.Thread(target=up.accept, args=(item,), daemon=True)
    worker.start()
    assert copied.wait(5), "the spool copy did not finish"
    time.sleep(0.6)
    up._iteration()
    release.set()
    worker.join(5)
    assert not worker.is_alive()
    assert up._last_error != "The frame file is missing. It was not sent."
    assert [row for row in up._items if row.state == "failed"] == []
    spool_dir = rig["root"] / "spool"
    spool_replaces = [path for path in replaced if path.parent == spool_dir]
    assert spool_replaces, "the spool copy must os.replace a temp file in the spool"
    spool = rig["root"] / "spool" / item.sha256
    assert spool.is_file()
    assert spool.stat().st_size == item.size
    up.start()
    wait_uploaded(up, 1, timeout=20)


def test_six_real_size_frames_arrive_once(rig):
    up, host = rig["up"], rig["host"]
    token = invite(3)
    host.allow(token)
    up.configure(UploadTarget(host.base_url, token))
    frames = []
    folder = rig["home"] / "frames"
    started = time.perf_counter()
    for index in range(6):
        path = folder / f"Light_{index}.fit"
        write_fits(path, REAL_ASIAIR_LIGHT_BYTES, f"starparty-{index}")
        assert path.stat().st_size == REAL_ASIAIR_LIGHT_BYTES
        frames.append(frame_for(path))
    up.start()
    for item in frames:
        up.accept(item)
        up.accept(item)
    wait_uploaded(up, 6, timeout=180)
    elapsed = time.perf_counter() - started
    assert host.sub_count == 6
    assert len(host.completes) == 6
    for item in frames:
        stored = host.subs[item.sha256]
        assert stored["sha256"] == item.sha256
        assert stored["completes"] == 1
    sent = (rig["root"] / "sent-sha256.txt").read_text(encoding="utf-8").splitlines()
    expected = [f"{host.base_url}\t{PARTY_ID}\t{item.sha256}" for item in frames]
    assert sorted(sent) == sorted(expected)
    metrics = {
        "frames": 6,
        "bytes_each": REAL_ASIAIR_LIGHT_BYTES,
        "elapsed_s": round(elapsed, 3),
        "subs": host.sub_count,
    }
    Path("/tmp/uploader-metrics.json").write_text(json.dumps(metrics), encoding="utf-8")
    assert up.status().uploaded == 6


def test_restart_false_unless_size_disagrees(rig):
    up, host = rig["up"], rig["host"]
    token = invite(4)
    host.allow(token)
    up.configure(UploadTarget(host.base_url, token))
    path = rig["home"] / "one.fit"
    write_fits(path, SMALL, "disagree")
    item = frame_for(path)
    host.prime(item.sha256, size=10, data=b"x" * 10)
    up.start()
    up.accept(item)
    wait_uploaded(up, 1, timeout=20)
    flags = [row["restart"] for row in host.stream_starts]
    assert flags[0] is False
    assert True in flags
    assert flags == [False, True]
    assert host.subs[item.sha256]["sha256"] == item.sha256


def test_windows_lock_covers_byte_zero(tmp_path, monkeypatch):
    """UPL-3w: msvcrt locks the first byte, and unlocks that same byte."""
    import types

    calls: list[tuple[int, int, int]] = []
    fake = types.ModuleType("msvcrt")
    fake.LK_NBLCK = 1
    fake.LK_UNLCK = 0

    def locking(fd, mode, nbytes):
        calls.append((mode, nbytes, os.lseek(fd, 0, os.SEEK_CUR)))

    fake.locking = locking
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "msvcrt", fake)
    root = tmp_path / "uploader"
    root.mkdir()
    from host.uploader.http_uploader import HttpUploader, _acquire_instance_lock

    handle = _acquire_instance_lock(root)
    owner = HttpUploader.__new__(HttpUploader)
    owner._instance_lock = handle
    HttpUploader._release_instance_lock(owner)
    assert calls == [(fake.LK_NBLCK, 1, 0), (fake.LK_UNLCK, 1, 0)]


def test_second_launch_leaves_the_live_partial_alone(tmp_path):
    """UPL-3: the instance lock is taken before the spool sweep."""
    root = tmp_path / "uploader"
    first = create_uploader(root, FakePlatform(tmp_path), {"schema_version": 1})
    partial = root / "spool" / "live.partial"
    partial.parent.mkdir(parents=True, exist_ok=True)
    partial.write_bytes(b"keep-me")
    with pytest.raises(SystemExit, match="already running"):
        create_uploader(root, FakePlatform(tmp_path), {"schema_version": 1})
    assert partial.read_bytes() == b"keep-me"
    first.stop()
    second = create_uploader(root, FakePlatform(tmp_path), {"schema_version": 1})
    second.stop()


def test_the_status_port_is_bound_before_the_worker_starts(tmp_path, monkeypatch):
    started: list[str] = []

    def _start(self) -> None:
        started.append("start")

    def _busy(self, port=None) -> str:
        raise SystemExit("port busy")

    monkeypatch.setattr("host.uploader.http_uploader.HttpUploader.start", _start)
    monkeypatch.setattr("host.uploader.http_uploader.HttpUploader.open_page", _busy)
    with pytest.raises(SystemExit, match="port busy"):
        main(["--root", str(tmp_path), "--no-browser"], serve=False)
    assert started == []


def test_no_duplicates_across_restart_and_rename(rig):
    up, host, root = rig["up"], rig["host"], rig["root"]
    token = invite(5)
    host.allow(token)
    up.configure(UploadTarget(host.base_url, token))
    path = rig["home"] / "same.fit"
    write_fits(path, SMALL, "dedupe")
    item = frame_for(path, name="Light_a.fit")
    other = frame_for(path, name="Light_b.fit", remote="EMMC Images/Light_b.fit")

    def boom(sha: str) -> None:
        raise UploaderCrash(sha)

    up.before_sent_flush = boom
    up.start()
    up.accept(item)
    assert up._thread is not None
    up._thread.join(timeout=15)
    assert not up._thread.is_alive()
    sent_path = root / "sent-sha256.txt"
    assert not sent_path.exists() or item.sha256 not in sent_path.read_text(encoding="utf-8")
    assert host.completes == [item.sha256]

    up.stop()
    restarted = create_uploader(root, rig["platform"], rig["up"].config)
    try:
        restarted.start()
        wait_uploaded(restarted, 1, timeout=20)
        assert host.completes == [item.sha256, item.sha256]
        assert host.sub_count == 1
        assert host.subs[item.sha256]["completes"] == 2
        lines = sent_path.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1 and lines[0].endswith(item.sha256)
        assert host.redeems == 1
    finally:
        restarted.stop()

    # Kill after the flush: the digest is already durable, so nothing is sent again.
    fresh_host_starts = len(host.stream_starts)
    again = create_uploader(root, rig["platform"], rig["up"].config)

    def boom_after(sha: str) -> None:
        raise UploaderCrash(sha)

    # The frame is already in the sent-store, so a new copy under another name is not sent.
    again.start()
    again.accept(other)
    time.sleep(0.4)
    assert len(host.stream_starts) == fresh_host_starts
    again.stop()

    # And a crash after a successful flush of a second frame does not resend it.
    path2 = rig["home"] / "second.fit"
    write_fits(path2, SMALL, "after-flush")
    second = frame_for(path2)
    third = create_uploader(root, rig["platform"], rig["up"].config)
    third.after_sent_flush = boom_after
    third.start()
    third.accept(second)
    assert third._thread is not None
    third._thread.join(timeout=15)
    assert second.sha256 in (root / "sent-sha256.txt").read_text(encoding="utf-8")
    starts_after = len(host.stream_starts)
    third.stop()
    fourth = create_uploader(root, rig["platform"], rig["up"].config)
    fourth.start()
    time.sleep(0.4)
    assert len(host.stream_starts) == starts_after
    fourth.stop()


def test_legacy_sent_store_migrates_onto_the_saved_party(tmp_path):
    digest = "cd" * 32
    path = tmp_path / "sent-sha256.txt"
    path.write_text(digest + "\n", encoding="utf-8")
    store = SentStore(path)
    store.migrate_legacy("http://192.168.1.20:8741", 3)
    assert store.contains("http://192.168.1.20:8741", 3, digest)
    assert not store.contains("http://192.168.1.20:8741", 9, digest)
    reloaded = SentStore(path)
    assert reloaded.contains("http://192.168.1.20:8741", "3", digest)
    assert not reloaded.contains("http://192.168.1.20:8741", "9", digest)
    assert "\t" in path.read_text(encoding="utf-8")


def test_uploader_imports_the_asiair_source():
    """Share access, settle polls, and reconnect live in host.asiair. Do not copy them here."""
    text = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "host" / "uploader").glob("*.py"))
    assert "from host.asiair import create_source" in text
    for banned in ("share_access", "smbclient", "smbprotocol"):
        assert banned not in text


def test_same_frame_is_sent_to_a_second_party(rig):
    """QA F-06: a sha256 already sent to party 1 must still upload to party 2."""
    up, host = rig["up"], rig["host"]
    token = invite(14)
    host.allow(token)
    up.configure(UploadTarget(host.base_url, token))
    path = rig["home"] / "second-party.fit"
    write_fits(path, SMALL, "second-party")
    item = frame_for(path)
    up.start()
    up.accept(item)
    wait_uploaded(up, 1, timeout=20)
    assert len(host.stream_starts) == 1
    up._session.party_id = 2
    up._session.stack_id = "bb22cd34ef567890"
    up.accept(item)
    deadline = time.time() + 10
    while time.time() < deadline and len(host.stream_starts) < 2:
        time.sleep(0.02)
    assert len(host.stream_starts) == 2


def test_preseeded_sent_store_skips_network(rig):
    up, host, root = rig["up"], rig["host"], rig["root"]
    token = invite(6)
    host.allow(token)
    up.configure(UploadTarget(host.base_url, token))
    up.stop()
    path = rig["home"] / "known.fit"
    write_fits(path, SMALL, "known")
    item = frame_for(path)
    (root / "sent-sha256.txt").write_text(item.sha256 + "\n", encoding="utf-8")
    reloaded = create_uploader(root, rig["platform"], up.config)
    try:
        reloaded.start()
        reloaded.accept(item)
        time.sleep(0.3)
        assert host.stream_starts == []
    finally:
        reloaded.stop()


def test_error_classes(rig):
    up, host = rig["up"], rig["host"]
    token = invite(7)
    host.allow(token)
    clock = Clock()
    up.set_clock(clock.now, clock.sleep, lambda: 0.5)
    up.configure(UploadTarget(host.base_url, token))
    path = rig["home"] / "err.fit"
    write_fits(path, SMALL, "errors")
    item = frame_for(path)

    host.sticky = 413
    up.start()
    up.accept(item)
    deadline = time.time() + 5
    while time.time() < deadline and up.status().failed != 1:
        time.sleep(0.02)
    assert up.status().failed == 1
    assert up.status().last_error == MSG_TOO_BIG
    assert clock.slept == []
    assert len(host.stream_starts) == 1

    host.sticky = 415
    path415 = rig["home"] / "bad.fit"
    write_fits(path415, SMALL, "not-fits-flag")
    up.accept(frame_for(path415))
    deadline = time.time() + 5
    while time.time() < deadline and up.status().failed != 2:
        time.sleep(0.02)
    assert up.status().last_error == MSG_NOT_FITS
    assert len(host.stream_starts) == 2
    assert clock.slept == []
    up.stop()

    # 429 and 503 honour Retry-After, then a probe, then the file goes.
    for code, message, marker in ((429, MSG_BUSY, "busy"), (503, MSG_UNREACHABLE, "down")):
        clock.slept.clear()
        host.sticky = None
        host.retry_after = "7"
        host.oneshot = [code]
        seen: list[str | None] = []

        def sleep(seconds: float, seen=seen, clock=clock) -> None:
            seen.append(up.status().last_error)
            clock.sleep(seconds)

        up.set_clock(clock.now, sleep, lambda: 0.5)
        frame_path = rig["home"] / f"{marker}.fit"
        write_fits(frame_path, SMALL, marker)
        current = frame_for(frame_path)
        before = up.status().uploaded
        up.start()
        up.accept(current)
        wait_uploaded(up, before + 1, timeout=15)
        assert message in seen
        assert clock.slept[0] >= 7
        up.stop()

    # 507 pauses for 60s, then resumes once the host has room.
    clock.slept.clear()
    host.disk_full = True
    host.oneshot = []
    seen_disk: list[str | None] = []

    def sleep_disk(seconds: float) -> None:
        seen_disk.append(up.status().last_error)
        clock.sleep(seconds)
        host.disk_full = False

    up.set_clock(clock.now, sleep_disk, lambda: 0.5)
    disk_path = rig["home"] / "disk.fit"
    write_fits(disk_path, SMALL, "disk")
    before = len(host.subs)
    up.start()
    up.accept(frame_for(disk_path))
    deadline = time.time() + 15
    while time.time() < deadline and len(host.subs) == before:
        time.sleep(0.02)
    assert any(abs(item - 60.0) < 0.01 for item in clock.slept)
    assert "disk_full" in up.pause_log
    assert MSG_DISK_FULL in seen_disk
    up.stop()

    # 401 stops the session.
    host.revoked = True
    host.disk_full = False
    up.set_clock(time.time, None, lambda: 0.5)
    up._sleeper = None
    up._halted = False
    if up._session:
        up._session.revoked = False
    auth_path = rig["home"] / "auth.fit"
    write_fits(auth_path, SMALL, "auth")
    starts = len(host.stream_starts)
    up.start()
    up.accept(frame_for(auth_path))
    deadline = time.time() + 5
    while time.time() < deadline and up.public_status()["message"] != MSG_ACCESS_ENDED:
        time.sleep(0.02)
    assert up.public_status()["message"] == MSG_ACCESS_ENDED
    time.sleep(0.3)
    assert host.denied == 1
    assert len(host.stream_starts) == starts

    # Host unreachable: backoff, plain words, no tight loop once told to stop.
    host.close()
    clock.slept.clear()
    offline = create_uploader(rig["root"], rig["platform"], up.config)
    captured: list[str | None] = []

    def sleep_once(seconds: float) -> None:
        captured.append(offline.status().last_error)
        clock.sleep(seconds)
        offline._stop.set()

    offline.set_clock(clock.now, sleep_once, lambda: 0.5)
    offline._halted = False
    if offline._session:
        offline._session.revoked = False
    off_path = rig["home"] / "offline.fit"
    write_fits(off_path, SMALL, "offline")
    offline.start()
    offline.accept(frame_for(off_path))
    assert offline._thread is not None
    offline._thread.join(timeout=10)
    assert captured
    assert captured[0] == MSG_OFFLINE
    assert clock.slept[0] == pytest.approx(2.0)
    offline.stop()


def test_lights_go_before_calibration(rig):
    up, host = rig["up"], rig["host"]
    token = invite(8)
    host.allow(token)
    up.configure(UploadTarget(host.base_url, token))
    light_path = rig["home"] / "L.fit"
    flat_path = rig["home"] / "F.fit"
    write_fits(light_path, SMALL, "light")
    write_fits(flat_path, SMALL, "flat")
    up.accept(frame_for(flat_path, frame_type="flat"))
    up.accept(frame_for(light_path, frame_type="light"))
    up.start()
    wait_uploaded(up, 2, timeout=20)
    assert [row["filename"] for row in host.stream_starts] == ["L.fit", "F.fit"]


def test_throttled_drop_resumes(rig):
    up, host = rig["up"], rig["host"]
    token = invite(11)
    host.allow(token)
    results = []
    for mbps in (2, 5):
        path = rig["home"] / f"throttle-{mbps}.fit"
        write_fits(path, 9_000_000, f"throttle-{mbps}")
        item = frame_for(path)
        cut = CutProxy(host.port, limit=6_500_000)
        listen = _free_port()
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "qa" / "throttle_proxy.py"), str(listen), str(cut.start()), str(mbps)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            line = proc.stdout.readline() if proc.stdout else ""
            assert "throttle" in line, line
            started = time.perf_counter()
            target = UploadTarget(f"http://127.0.0.1:{listen}", token)
            up.configure(target)
            up.io_timeout = 60
            up.stats["failed_body_bytes"] = 0
            up.stats["resume_offsets"] = []
            up.stats["restart_flags"] = []
            before_subs = host.sub_count
            up.start()
            up.accept(item)
            wait_uploaded(up, before_subs + 1, timeout=90)
            elapsed = time.perf_counter() - started
            assert cut.cut, "the link was never dropped"
            assert host.subs[item.sha256]["sha256"] == item.sha256
            assert host.subs[item.sha256]["completes"] == 1
            zero_puts = [off for off, _n in host.puts if off == 0]
            # Each throttled file is its own upload_id, so a fresh offset 0 is expected once.
            assert any(off > 0 for off in up.stats["resume_offsets"])
            assert up.stats["failed_body_bytes"] > 0
            assert up.stats["failed_body_bytes"] < CHUNK_BYTES
            assert True not in up.stats["restart_flags"]
            results.append({
                "mbps": mbps,
                "bytes": 9_000_000,
                "elapsed_s": round(elapsed, 3),
                "failed_body_bytes": up.stats["failed_body_bytes"],
                "resume_offsets": list(up.stats["resume_offsets"]),
                "cut_forwarded": cut.forwarded,
                "zero_offset_puts": len(zero_puts),
            })
        finally:
            up.stop()
            cut.stop()
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        up = create_uploader(rig["root"], rig["platform"], rig["up"].config)
    Path("/tmp/uploader-throttle.json").write_text(json.dumps(results), encoding="utf-8")
    rig["up"] = up


def test_status_fields_on_page_and_json(rig):
    up, host = rig["up"], rig["host"]
    air = AsiairStatus(
        state="connected",
        address="10.0.0.1",
        via="hotspot",
        share="EMMC Images",
        shares=["EMMC Images", "Udisk Images"],
        frames_seen_new=4,
        frames_pulled=3,
        frames_skipped_calibration=2,
        frames_skipped_duplicate=1,
        last_frame_at=1_796_350_000.0,
        current_file="Light_1.fit",
        current_bytes=100,
        current_total=200,
        reconnect_attempt=2,
        next_retry_in_s=4.0,
        paused_reason="user",
        last_error="Cannot see an ASIAIR on this network. Join its Wi-Fi (ASIAIR_...) or check the address.",
        steps=[{"method": "manual", "host": "10.0.0.1", "ok": True, "detail": "share"}],
    )

    class Source:
        def start(self, sink, manual_host=None):
            self.manual = manual_host
            self.started = True

        def stop(self):
            self.started = False

        def status(self):
            return air

        def pause(self, reason="user"):
            air.paused_reason = reason

        def resume(self):
            air.paused_reason = None

    source = Source()
    up.source_factory = lambda cfg, platform, data_dir, home: source
    up.open_page(0)
    status, raw, cookie = http_request(up.port, "GET", "/")
    assert status == 200
    html = raw.decode("utf-8")
    assert "Host address or invite link" in html
    assert "Connect to ASIAIR" in html
    token = up.run_token
    assert token in html
    for field in fields(SinkStatus):
        assert f'data-field="sink-{field.name}"' in html
        assert field.name in up.public_status()["sink"]
    for field in fields(AsiairStatus):
        assert f'data-field="asiair-{field.name}"' in html
    blocked, _, _ = http_request(up.port, "POST", "/uploader/connect-asiair", body={}, cookie=cookie)
    assert blocked == 403
    ok, body, _ = http_request(up.port, "POST", "/uploader/connect-asiair", token=token, body={})
    assert ok == 200
    assert source.started
    payload = json.loads(http_request(up.port, "GET", "/uploader/status", token=token)[1])
    for field in fields(AsiairStatus):
        assert payload["asiair"][field.name] == getattr(air, field.name)
    assert "10.0.0.1" in http_request(up.port, "GET", "/", token=None)[1].decode("utf-8")
    assert "EMMC Images" in http_request(up.port, "GET", "/", token=None)[1].decode("utf-8")
    folder = rig["home"] / "usb"
    folder.mkdir()
    seen = {}

    def factory(cfg, platform, data_dir, home):
        seen["cfg"] = cfg
        return source

    up.config.setdefault("uploader", {})["source"] = "folder"
    up.config["uploader"]["folder"] = str(folder)
    up.source_factory = factory
    http_request(up.port, "POST", "/uploader/connect-asiair", token=token, body={})
    assert seen["cfg"]["folder_fallback"] == str(folder)


def test_page_binds_loopback_and_requires_token(tmp_path, monkeypatch):
    port = _free_port()
    assert port not in (8741, 8742)
    monkeypatch.setenv("STARPARTY_HOME", str(tmp_path))
    monkeypatch.setenv("STARPARTY_UPLOADER_PORT", str(port))
    uploader = main(["--root", str(tmp_path), "--no-browser"], serve=False)
    try:
        assert uploader.port == port
        assert uploader.port != UPLOADER_PORT
        assert uploader._httpd is not None
        assert uploader._httpd.server_address[0] == "127.0.0.1"
        listeners = _listen_addrs(port)
        assert listeners == ["127.0.0.1"]
        status, raw, cookie = http_request(port, "GET", "/")
        assert status == 200
        assert b"Star Party uploader" in raw
        foreign, _, _ = http_request(port, "GET", "/uploader/status", host="evil.example", token=uploader.run_token)
        assert foreign == 403
        missing, _, _ = http_request(port, "GET", "/uploader/status")
        assert missing == 403
        posted, _, _ = http_request(port, "POST", "/uploader/retry", cookie=cookie, body={})
        assert posted == 403
        allowed, _, _ = http_request(port, "GET", "/uploader/status", token=uploader.run_token)
        assert allowed == 200
        other = _non_loopback()
        if other:
            probe = socket.socket()
            probe.settimeout(0.3)
            try:
                probe.connect((other, port))
                opened = True
            except OSError:
                opened = False
            finally:
                probe.close()
            assert opened is False
    finally:
        uploader.stop()


def test_read_only_share(rig):
    up, host = rig["up"], rig["host"]
    token = invite(12)
    host.allow(token)
    up.configure(UploadTarget(host.base_url, token))
    share = rig["home"] / "share"
    share.mkdir()
    path = share / "Light_ro.fit"
    write_fits(path, SMALL, "readonly")
    before = _tree(share)
    mtime = path.stat().st_mtime_ns
    item = frame_for(path)
    writes: list[tuple] = []
    real_open = open
    real_os_open = os.open
    real_link = os.link

    def watched_open(file, mode="r", *args, **kwargs):
        _note_write(writes, share, file, str(mode))
        return real_open(file, mode, *args, **kwargs)

    def watched_os_open(file, flags, *args, **kwargs):
        if _under(share, file) and flags & (os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT):
            writes.append(("os.open", os.fspath(file), flags))
        return real_os_open(file, flags, *args, **kwargs)

    def watched_link(src, dst):
        if _under(share, dst):
            writes.append(("link", os.fspath(dst)))
        return real_link(src, dst)

    def refuse(name, original):
        def _inner(*args, **kwargs):
            target = args[0] if args else kwargs.get("path")
            if _under(share, target):
                writes.append((name, os.fspath(target)))
            return original(*args, **kwargs)
        return _inner

    import builtins
    builtins.open = watched_open
    os.open = watched_os_open
    os.link = watched_link
    patched = {}
    for name in ("remove", "unlink", "rename", "replace", "mkdir", "makedirs", "rmdir", "truncate"):
        patched[name] = getattr(os, name)
        setattr(os, name, refuse(name, patched[name]))
    try:
        class Source:
            def start(self, sink, manual_host=None):
                sink.accept(item)

            def stop(self):
                return None

            def status(self):
                return AsiairStatus(state="connected", address="10.0.0.1", share="EMMC Images", frames_pulled=1)

            def pause(self, reason="user"):
                return None

            def resume(self):
                return None

        up.source_factory = lambda cfg, platform, data_dir, home: Source()
        up.start()
        up.connect_asiair()
        wait_uploaded(up, 1, timeout=20)
    finally:
        builtins.open = real_open
        os.open = real_os_open
        os.link = real_link
        for name, original in patched.items():
            setattr(os, name, original)
    assert writes == []
    assert _tree(share) == before
    assert path.stat().st_mtime_ns == mtime
    assert host.subs[item.sha256]["sha256"] == item.sha256
    text = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "host" / "uploader").glob("*.py"))
    for banned in ("smbclient", "smbprotocol", "impacket"):
        assert banned not in text
    for path in (ROOT / "host" / "uploader").glob("*.py"):
        assert ".read()" not in path.read_text(encoding="utf-8")


def test_queue_survives_restart(rig):
    up, host, root = rig["up"], rig["host"], rig["root"]
    token = invite(13)
    host.allow(token)
    up.configure(UploadTarget(host.base_url, token))
    path = rig["home"] / "queued.fit"
    write_fits(path, SMALL, "queued")
    up.accept(frame_for(path))
    assert (root / "queue.json").exists()
    assert not list(root.glob("*.tmp"))
    up.stop()
    host.stream_starts.clear()
    resumed = create_uploader(root, rig["platform"], up.config)
    try:
        resumed.start()
        wait_uploaded(resumed, 1, timeout=20)
        assert len(host.stream_starts) == 1
    finally:
        resumed.stop()


def _tree(root: Path) -> list[tuple[str, int, int, str]]:
    rows = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        rows.append((str(path.relative_to(root)), path.stat().st_size, path.stat().st_mtime_ns, digest))
    return rows


def _under(root: Path, file) -> bool:
    try:
        path = Path(file).resolve()
    except (OSError, TypeError, ValueError):
        return False
    root = root.resolve()
    return path == root or root in path.parents


def _note_write(writes: list, share: Path, file, mode: str) -> None:
    if not _under(share, file):
        return
    if any(flag in mode for flag in ("w", "a", "x", "+")):
        writes.append(("open", os.fspath(file), mode))


def _free_port() -> int:
    for _ in range(30):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
        sock.close()
        if port not in (8741, 8742):
            return port
    raise RuntimeError("could not find a free test port")


def _listen_addrs(port: int) -> list[str]:
    found = []
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        text = Path(name).read_text(encoding="utf-8")
        for line in text.splitlines()[1:]:
            parts = line.split()
            local, state = parts[1], parts[3]
            if state != "0A":
                continue
            ip_hex, port_hex = local.split(":")
            if int(port_hex, 16) != port:
                continue
            if name.endswith("6"):
                found.append("ipv6")
                continue
            raw = bytes.fromhex(ip_hex)
            found.append(socket.inet_ntoa(raw[::-1]))
    return found


def _non_loopback() -> str | None:
    try:
        out = subprocess.check_output(["ip", "-4", "-o", "addr", "show"], text=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    for line in out.splitlines():
        parts = line.split()
        if "inet" not in parts:
            continue
        ip = parts[parts.index("inet") + 1].split("/")[0]
        if not ip.startswith("127."):
            return ip
    return None
