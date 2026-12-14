"""A local TCP relay dies in the middle of a file and comes back. One whole frame, no duplicate."""

from __future__ import annotations

import hashlib
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from host.asiair import create_source
from host.asiair.tests.support import FAST, FakePlatform, MemorySink, tree_signature, wait_until, write_fits

REPO = Path(__file__).resolve().parents[3]


def _two_ports() -> tuple[int, int]:
    first = socket.socket()
    second = socket.socket()
    first.bind(("127.0.0.1", 0))
    second.bind(("127.0.0.1", 0))
    ports = (first.getsockname()[1], second.getsockname()[1])
    first.close()
    second.close()
    return ports


def _wait_port(port: int) -> None:
    deadline = time.time() + 8
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    raise AssertionError(f"nothing accepted on {port}")


class Relay:
    """Forward 127.0.0.1:listen to 127.0.0.1:target. The first connection closes after drop_after bytes."""

    def __init__(self, listen: int, target: int, drop_after: int | None):
        self.listen = listen
        self.target = target
        self.drop_after = drop_after
        self.dropped = threading.Event()
        self._stop = threading.Event()
        self._socks: list[socket.socket] = []
        self._threads: list[threading.Thread] = []
        self._server = socket.socket()
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Rebinding the same port right after a kill can race with TIME_WAIT.
        for _ in range(50):
            try:
                self._server.bind(("127.0.0.1", listen))
                break
            except OSError:
                time.sleep(0.05)
        else:
            self._server.bind(("127.0.0.1", listen))
        self._server.listen(8)
        self._server.settimeout(0.2)
        self._thread = threading.Thread(target=self._serve, name=f"relay-{listen}", daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                client, _addr = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                upstream = socket.create_connection(("127.0.0.1", self.target), timeout=5)
            except OSError:
                client.close()
                continue
            self._socks.extend((client, upstream))
            self._threads.append(threading.Thread(target=self._pipe, args=(client, upstream, False), daemon=True))
            self._threads.append(threading.Thread(target=self._pipe, args=(upstream, client, True), daemon=True))
            self._threads[-2].start()
            self._threads[-1].start()

    def _pipe(self, src: socket.socket, dst: socket.socket, count: bool) -> None:
        sent = 0
        try:
            while not self._stop.is_set():
                data = src.recv(16384)
                if not data:
                    break
                if count and self.drop_after is not None:
                    sent += len(data)
                    if sent >= self.drop_after:
                        self.dropped.set()
                        break
                dst.sendall(data)
        except OSError:
            pass
        finally:
            for sock in (src, dst):
                try:
                    sock.close()
                except OSError:
                    pass

    def close(self) -> None:
        self._stop.set()
        for sock in self._socks:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        try:
            self._server.close()
        except OSError:
            pass


def test_relay_killed_mid_file_restores_without_a_duplicate_or_a_partial(tmp_path: Path):
    pytest.importorskip("impacket")
    share = tmp_path / "share"
    path = share / "Autorun/Light/M42/Light_M42_60.0s_Bin1_gain100_0007.fit"
    size = write_fits(path, naxis1=900, naxis2=700, pattern=5, mtime=time.time() - 30)
    assert size > 200_000
    before = tree_signature(share)
    target, listen = _two_ports()
    sim = subprocess.Popen(
        [sys.executable, str(REPO / "scripts" / "smb_write_sim.py"), str(target), str(share)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    source = None
    first = second = None
    try:
        _wait_port(target)
        first = Relay(listen, target, drop_after=64 * 1024)
        _wait_port(listen)
        source = create_source(
            dict(FAST, manual_host=f"127.0.0.1:{listen}", manual_only=True,
                 backoff_s=[0.2, 0.4, 0.8, 1], settle_interval_s=0, scan_interval_s=0.05),
            FakePlatform(),
            tmp_path / "data",
            tmp_path / "root",
        )
        sink = MemorySink()
        source.start(sink)
        assert first.dropped.wait(timeout=20), "the relay was not cut during the transfer"
        first.close()
        # The path is gone. Bring it back on the same port before the puller retries.
        time.sleep(0.05)
        second = Relay(listen, target, drop_after=None)
        _wait_port(listen)
        wait_until(lambda: len(sink.frames) == 1, timeout=30, detail="the restored relay did not deliver the frame")
        assert source.status().frames_skipped_duplicate == 0
        assert len(sink.frames) == 1
        assert sink.frames[0].size == size
        assert sink.frames[0].sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
        # A partial copy is not a frame. The sink only received the finished file.
        assert all(frame.size == size for frame in sink.frames)
    finally:
        if source is not None:
            source.stop()
        for relay in (first, second):
            if relay is not None:
                relay.close()
        sim.terminate()
        try:
            sim.wait(timeout=5)
        except subprocess.TimeoutExpired:
            sim.kill()
        try:
            import smbclient

            smbclient.reset_connection_cache(fail_on_error=False)
        except Exception:
            pass
    assert tree_signature(share) == before
