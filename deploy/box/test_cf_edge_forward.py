"""Unit tests for multi-port cf-edge-forward.py and recover-stale-tunnel.sh edge-flags."""
import importlib.util
import os
import socket
import subprocess
import threading
import unittest
from pathlib import Path

BOX_DIR = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("cf_edge_forward", BOX_DIR / "cf-edge-forward.py")
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def free_ports(n):
    socks = []
    ports = []
    for _ in range(n):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        ports.append(s.getsockname()[1])
        socks.append(s)
    for s in socks:
        s.close()
    return ports


class MockConnectProxy:
    """Minimal HTTP CONNECT proxy that echoes which target was requested and optionally rejects one target."""

    def __init__(self, reject_targets=()):
        self.reject_targets = set(reject_targets)
        self.seen = []
        self._stop = threading.Event()
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(32)
        self.port = self.srv.getsockname()[1]
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _handle(self, c):
        try:
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = c.recv(4096)
                if not chunk:
                    return
                buf += chunk
            head, _, rest = buf.partition(b"\r\n\r\n")
            first = head.split(b"\r\n", 1)[0].decode()
            target = first.split()[1]
            self.seen.append(target)
            if target in self.reject_targets:
                c.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
                return
            c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            payload = rest or c.recv(4096)
            c.sendall(f"TARGET={target};ECHO=".encode() + payload)
        finally:
            try:
                c.close()
            except OSError:
                pass

    def _run(self):
        while not self._stop.is_set():
            try:
                c, _ = self.srv.accept()
            except OSError:
                break
            threading.Thread(target=self._handle, args=(c,), daemon=True).start()

    def close(self):
        self._stop.set()
        try:
            self.srv.close()
        except OSError:
            pass


class TestCfEdgeForward(unittest.TestCase):
    def test_parse_ports_default_and_compat(self):
        self.assertEqual(MOD.parse_ports({}), [7844, 7845, 7846, 7847])
        self.assertEqual(MOD.parse_ports({"CF_FWD_LISTEN_PORT": "9001"}), [9001])
        self.assertEqual(
            MOD.parse_ports({"CF_FWD_PORTS": "7844, 7845, 7844, 7846"}),
            [7844, 7845, 7846],
        )

    def test_targets_alternate_regions(self):
        t = ["region1.v2.argotunnel.com:7844", "region2.v2.argotunnel.com:7844"]
        self.assertEqual(MOD.targets_for_index(t, 0)[0], t[0])
        self.assertEqual(MOD.targets_for_index(t, 1)[0], t[1])
        self.assertEqual(MOD.targets_for_index(t, 2)[0], t[0])
        self.assertEqual(MOD.targets_for_index(t, 3)[0], t[1])

    def test_multi_port_and_fallback(self):
        proxy = MockConnectProxy(reject_targets={"region1.v2.argotunnel.com:7844"})
        ports = free_ports(4)
        targets = ["region1.v2.argotunnel.com:7844", "region2.v2.argotunnel.com:7844"]
        fwd = MOD.EdgeForwarder("127.0.0.1", ports, f"127.0.0.1:{proxy.port}", targets, logger=lambda _m: None)
        fwd.start()
        try:
            # Port 0 tries region1 first (rejected 502) and falls back to region2 automatically.
            with socket.create_connection(("127.0.0.1", ports[0]), timeout=5) as c:
                c.sendall(b"ping0")
                c.shutdown(socket.SHUT_WR)
                resp = c.recv(4096)
            self.assertEqual(resp, b"TARGET=region2.v2.argotunnel.com:7844;ECHO=ping0")
            self.assertEqual(proxy.seen[:2], targets)

            # Port 1 tries region2 directly on the first attempt.
            before = len(proxy.seen)
            with socket.create_connection(("127.0.0.1", ports[1]), timeout=5) as c:
                c.sendall(b"ping1")
                c.shutdown(socket.SHUT_WR)
                resp = c.recv(4096)
            self.assertEqual(resp, b"TARGET=region2.v2.argotunnel.com:7844;ECHO=ping1")
            self.assertEqual(proxy.seen[before:], ["region2.v2.argotunnel.com:7844"])

            # recover-stale-tunnel.sh edge-flags detects all 4 listening ports via /proc/net/tcp.
            env = dict(os.environ, CF_EDGE_PORTS=" ".join(str(p) for p in ports))
            out = subprocess.check_output(
                [str(BOX_DIR / "recover-stale-tunnel.sh"), "edge-flags"],
                env=env,
                text=True,
            ).strip()
            expected = " ".join(f"--edge 127.0.0.1:{p}" for p in ports)
            self.assertEqual(out, expected)
        finally:
            fwd.stop()
            proxy.close()

    def test_edge_flags_fallback_when_not_listening(self):
        ports = free_ports(4)
        env = dict(os.environ, CF_EDGE_PORTS=" ".join(str(p) for p in ports))
        out = subprocess.check_output(
            [str(BOX_DIR / "recover-stale-tunnel.sh"), "edge-flags"],
            env=env,
            text=True,
        ).strip()
        self.assertEqual(out, f"--edge 127.0.0.1:{ports[0]}")


if __name__ == "__main__":
    unittest.main()
