"""Exercise the real spool, reconnect and sink boundary through loopback TCP."""

import hashlib
import random
import socket
import socketserver
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from host.asiair import create_source, smb_io
from host.asiair.settle import StableFile
from host.asiair.share import DirShare
from host.asiair.smb_io import DeadlineReader
from host.asiair.tests.support import FAST, FakeClock, FakePlatform, FakeTransport, HostBox, write_fits


@contextmanager
def serve(handler):
    with socketserver.ThreadingTCPServer(("localhost", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield server.server_address
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("stall", [False, True], ids=["disconnect", "silent-stall"])
@pytest.mark.parametrize("outage", [None, "blackhole", "hard-down", "manual-only", "manual-host"])
def test_relay_drops_at_six_mib_and_resumes_once(tmp_path, stall, outage, monkeypatch, caplog):
    path = tmp_path / "Light_test.fit"
    size = write_fits(path, naxis1=6248, naxis2=4176)
    # Vary the payload so a shifted or repeated chunk changes the digest.
    rng = random.Random(9)
    with path.open("r+b") as stream:
        stream.seek(2880)
        while stream.tell() < size:
            stream.write(rng.randbytes(min(1 << 20, size - stream.tell())))
    with path.open("rb") as stream:
        expected = hashlib.file_digest(stream, "sha256").hexdigest()

    cut = (6 << 20) + 317  # stop inside a chunk
    offsets = []
    deliveries = []

    class Origin(socketserver.StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(5)
            offset = int(self.rfile.readline())
            offsets.append(offset)
            with path.open("rb") as data:
                try:
                    self.connection.sendfile(data, offset)
                except ConnectionError:
                    pass  # relay was killed

    class Relay(socketserver.StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(5)
            with socket.create_connection(origin, timeout=5) as upstream:
                upstream.sendall(self.rfile.readline())
                remaining = cut if not restored.is_set() else size
                while remaining:
                    chunk = upstream.recv(min(65536, remaining))
                    if not chunk:
                        return
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
                # Either close both legs or hold them silent until the
                # deadline reader shuts down its socket.
                if stall and not restored.is_set():
                    self.connection.recv(1)

    class Remote:
        offset = 0
        sock = None

        def seek(self, offset, whence=0):
            self.offset = offset
            return offset

        def tell(self):
            return self.offset

        def read(self, n):
            if self.sock is None:
                self.sock = socket.create_connection(relay, timeout=5)
                transport = SimpleNamespace(_sock=self.sock)
                self.fd = SimpleNamespace(connection=SimpleNamespace(transport=transport))
                self.sock.sendall(f"{self.offset}\n".encode())
            return self.sock.recv(n)

        def close(self):
            if self.sock:
                self.sock.close()

    class Share(DirShare):
        def open_rb(self, name):
            return DeadlineReader(Remote(), timeout_s=1)

    def accept(frame):
        with frame.local_path.open("rb") as stream:
            deliveries.append((frame.size, frame.sha256, hashlib.file_digest(stream, "sha256").hexdigest()))

    restored = threading.Event()
    share = Share(tmp_path)
    host = "192.0.2.11"
    moved = "198.51.100.24"
    attempts = []
    accepted = []
    release = threading.Event()

    class Blackhole(socketserver.BaseRequestHandler):
        def handle(self):
            accepted.append(True)
            release.wait(5)

    connect = socket.create_connection

    def route_smb(address, *args, **kwargs):
        # Exercise real SMB negotiation without sending packets off this machine.
        if address == (host, 445):
            return connect(dead, *args, **kwargs)
        return connect(address, *args, **kwargs)

    class Transport(FakeTransport):
        def connect(self, target, port):
            attempts.append(target)
            if outage and len(attempts) <= 2:
                if outage == "blackhole":
                    return smb_io.SmbSession(target)
                raise OSError("host unreachable")
            restored.set()
            return super().connect(target, port)

    transport = Transport({host: HostBox({"EMMC Images": share}), moved: HostBox({"EMMC Images": share})})
    source = create_source(dict(FAST, backoff_s=[0]), FakePlatform(), tmp_path / "data",
                           tmp_path / "root", transport=transport, clock=FakeClock())
    source._share = share
    source._share_name = "EMMC Images"
    source._sink = SimpleNamespace(accept=accept)

    pinned = outage in ("manual-only", "manual-host")
    if pinned:
        source._manual_host = host
        source._cfg["manual_only"] = outage == "manual-only"
        source._address_plan = iter([moved])
    source._address = host
    if outage:
        caplog.set_level("INFO", logger="host.asiair")
        monkeypatch.setattr(smb_io, "SESSION_S", 0.25)
        monkeypatch.setattr(smb_io, "CLOSE_S", 0.1)
        monkeypatch.setattr(socket, "create_connection", route_smb)
        source._cfg["backoff_s"] = [1, 2, 4]
        source._conn = SimpleNamespace(close=lambda: release.wait(5))
        source._locate = lambda: iter([host, moved] if attempts else [host])

    reopen = source._reopen

    def reconnect():
        assert not deliveries
        assert source._spool_paths("frame")[0].stat().st_size == cut
        reopen()

    source._reopen = reconnect
    item = SimpleNamespace(name=path.name, path=path.name)
    stable = StableFile(size, path.stat().st_mtime_ns)
    with serve(Origin) as origin, serve(Relay) as relay, serve(Blackhole) as dead:
        started = time.monotonic()
        try:
            source._pull(item, stable, "frame")
        finally:
            release.set()
        if outage:
            assert time.monotonic() - started < 5
            expected_host = host if pinned else moved
            assert attempts == [host, host, expected_host]
            assert len(accepted) == (2 if outage == "blackhole" else 0)
            history = [s for s in source.status_history if s.state == "reconnecting"]
            assert [s.next_retry_in_s for s in history if s.next_retry_in_s] == [1, 2, 1, 4, 3, 2, 1]
            for n in (1, 2, 3):
                assert f"ASIAIR reconnect attempt {n}" in caplog.messages
            assert source.status().address == expected_host
            assert source.status().next_retry_in_s is None
        assert offsets == [0, cut]
        source._pull(item, stable, "frame")
    assert deliveries == [(size, expected, expected)]
    assert source.status().frames_skipped_duplicate == 1
