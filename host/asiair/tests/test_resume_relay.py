"""Exercise the real spool, reconnect and sink boundary through loopback TCP."""

import hashlib
import random
import socket
import socketserver
import threading
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from host.asiair import create_source
from host.asiair.settle import StableFile
from host.asiair.share import DirShare
from host.asiair.smb_io import DeadlineReader
from host.asiair.tests.support import FAST, FakeClock, FakePlatform, FakeTransport, HostBox, write_fits


@contextmanager
def serve(handler):
    with socketserver.TCPServer(("localhost", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield server.server_address
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("stall", [False, True], ids=["disconnect", "silent-stall"])
def test_relay_drops_at_six_mib_and_resumes_once(tmp_path, stall):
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
    transport = FakeTransport({host: HostBox({"EMMC Images": share})})
    source = create_source(dict(FAST, backoff_s=[0]), FakePlatform(), tmp_path / "data",
                           tmp_path / "root", transport=transport, clock=FakeClock())
    source._share = share
    source._share_name = "EMMC Images"
    source._sink = SimpleNamespace(accept=accept)

    source._address = host
    reopen = source._reopen

    def reconnect():
        assert not deliveries
        assert source._spool_paths("frame")[0].stat().st_size == cut
        restored.set()
        reopen()

    source._reopen = reconnect
    item = SimpleNamespace(name=path.name, path=path.name)
    stable = StableFile(size, path.stat().st_mtime_ns)
    with serve(Origin) as origin, serve(Relay) as relay:
        source._pull(item, stable, "frame")
        assert offsets == [0, cut]
        source._pull(item, stable, "frame")
    assert deliveries == [(size, expected, expected)]
    assert source.status().frames_skipped_duplicate == 1
