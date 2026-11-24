"""Unit tests for multi-port cf-edge-forward.py and recover-stale-tunnel.sh edge-flags."""
import importlib.util
import os
import socket
import subprocess
import threading
import time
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
            # Race may try both regions; region1 is rejected, so the winner is region2.
            self.assertIn("region1.v2.argotunnel.com:7844", proxy.seen)
            self.assertIn("region2.v2.argotunnel.com:7844", proxy.seen)

            # Port 1 prefers region2. With race=True it may also probe region1, which is rejected.
            before = len(proxy.seen)
            with socket.create_connection(("127.0.0.1", ports[1]), timeout=5) as c:
                c.sendall(b"ping1")
                c.shutdown(socket.SHUT_WR)
                resp = c.recv(4096)
            self.assertEqual(resp, b"TARGET=region2.v2.argotunnel.com:7844;ECHO=ping1")
            seen = proxy.seen[before:]
            self.assertIn("region2.v2.argotunnel.com:7844", seen)
            self.assertLessEqual(len(seen), 2)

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


class BlackholeThenLiveProxy:
    """HTTP CONNECT proxy that blackholes (EOF or hang) until `open_at` monotonic time.

    Reproduces the P2-2b failure: the box egress proxy accepts the TCP connection to
    127.0.0.1:8791, then either EOFs the CONNECT (as at 20:47:35Z) or never replies,
    for about 100 s, after which CONNECT 200 starts working again.
    """

    def __init__(self, blackhole_s, mode="eof", targets_ok=None):
        self.blackhole_s = blackhole_s
        self.mode = mode
        self.targets_ok = targets_ok
        self.opened_at = None
        self.attempts = []
        self._stop = threading.Event()
        self._start = time.monotonic()
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(32)
        self.port = self.srv.getsockname()[1]
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _live(self):
        return (time.monotonic() - self._start) >= self.blackhole_s

    def _handle(self, c):
        try:
            c.settimeout(5)
            buf = b""
            try:
                while b"\r\n\r\n" not in buf:
                    chunk = c.recv(4096)
                    if not chunk:
                        return
                    buf += chunk
            except OSError:
                return
            head, _, rest = buf.partition(b"\r\n\r\n")
            first = head.split(b"\r\n", 1)[0].decode(errors="replace")
            parts = first.split()
            target = parts[1] if len(parts) > 1 else "?"
            live = self._live()
            self.attempts.append((time.monotonic() - self._start, target, live, self.mode if not live else "live"))
            if not live:
                if self.mode == "eof":
                    # Match the live 20:47:35Z log: empty response, connection closed.
                    c.close()
                    return
                if self.mode == "hang":
                    # Hold the socket until the caller times out, then close.
                    time.sleep(5)
                    try:
                        c.close()
                    except OSError:
                        pass
                    return
            if self.targets_ok is not None and target not in self.targets_ok:
                c.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
                return
            c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            if self.opened_at is None:
                self.opened_at = time.monotonic()
            payload = rest or b""
            if not payload:
                try:
                    c.settimeout(2)
                    payload = c.recv(4096)
                except OSError:
                    payload = b""
            try:
                c.sendall(f"TARGET={target};ECHO=".encode() + payload)
            except OSError:
                pass
        finally:
            try:
                c.close()
            except OSError:
                pass

    def _run(self):
        while not self._stop.is_set():
            try:
                self.srv.settimeout(0.2)
                c, _ = self.srv.accept()
            except OSError:
                continue
            threading.Thread(target=self._handle, args=(c,), daemon=True).start()

    def close(self):
        self._stop.set()
        try:
            self.srv.close()
        except OSError:
            pass


def _one_shot_client(port, payload=b"ping", timeout=5):
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as c:
        c.settimeout(timeout)
        c.sendall(payload)
        c.shutdown(socket.SHUT_WR)
        chunks = []
        while True:
            try:
                b = c.recv(4096)
            except OSError:
                break
            if not b:
                break
            chunks.append(b)
        return b"".join(chunks)


def _cloudflared_like_reconnect(port, payload=b"ping", budget=180, backoffs=(2, 4, 8, 16, 32, 32, 32)):
    """Simulate cloudflared: on EOF, close and wait 'up to N s' before the next dial.

    Returns (elapsed_s, response_or_None). Starts counting at the first dial.
    """
    t0 = time.monotonic()
    delays = (0,) + tuple(backoffs)
    for delay in delays:
        if delay:
            if time.monotonic() - t0 + delay > budget:
                break
            time.sleep(delay)
        try:
            resp = _one_shot_client(port, payload, timeout=5)
            if resp:
                return time.monotonic() - t0, resp
        except OSError:
            pass
        if time.monotonic() - t0 >= budget:
            break
    return time.monotonic() - t0, None


class TestRetryAndBlackhole(unittest.TestCase):
    def _fwd(self, proxy, retry_budget, timeout=1.0, race=True, nports=1):
        ports = free_ports(nports)
        targets = ["region1.v2.argotunnel.com:7844", "region2.v2.argotunnel.com:7844"]
        logs = []
        fwd = MOD.EdgeForwarder(
            "127.0.0.1",
            ports,
            f"127.0.0.1:{proxy.port}",
            targets,
            logger=logs.append,
            connect_timeout=timeout,
            retry_budget=retry_budget,
            race=race,
        )
        fwd.start()
        return fwd, ports, logs

    def test_retry_recovers_same_client_after_eof_blackhole(self):
        """Held client + CONNECT retry: when the path returns, the same socket succeeds."""
        proxy = BlackholeThenLiveProxy(blackhole_s=2.0, mode="eof")
        fwd, ports, logs = self._fwd(proxy, retry_budget=10, timeout=0.5)
        try:
            t0 = time.monotonic()
            resp = _one_shot_client(ports[0], b"held", timeout=12)
            elapsed = time.monotonic() - t0
            self.assertTrue(resp.startswith(b"TARGET="), resp)
            self.assertIn(b"ECHO=held", resp)
            # Path was down 2 s; recovery should be a couple of timeouts, not a new backoff cycle.
            self.assertGreaterEqual(elapsed, 1.5)
            self.assertLess(elapsed, 6.0)
        finally:
            fwd.stop()
            proxy.close()

    def test_legacy_oneshot_drops_client_during_blackhole(self):
        """Pre-fix behaviour (retry_budget=0): first CONNECT EOF closes the client immediately."""
        proxy = BlackholeThenLiveProxy(blackhole_s=3.0, mode="eof")
        fwd, ports, _logs = self._fwd(proxy, retry_budget=0, timeout=0.5)
        try:
            t0 = time.monotonic()
            resp = _one_shot_client(ports[0], b"nope", timeout=3)
            elapsed = time.monotonic() - t0
            self.assertEqual(resp, b"")
            self.assertLess(elapsed, 2.0)
        finally:
            fwd.stop()
            proxy.close()

    def test_race_uses_first_live_region(self):
        proxy = MockConnectProxy(reject_targets={"region1.v2.argotunnel.com:7844"})
        ports = free_ports(1)
        targets = ["region1.v2.argotunnel.com:7844", "region2.v2.argotunnel.com:7844"]
        fwd = MOD.EdgeForwarder(
            "127.0.0.1", ports, f"127.0.0.1:{proxy.port}", targets,
            logger=lambda _m: None, connect_timeout=2, retry_budget=0, race=True,
        )
        fwd.start()
        try:
            resp = _one_shot_client(ports[0], b"race")
            self.assertEqual(resp, b"TARGET=region2.v2.argotunnel.com:7844;ECHO=race")
        finally:
            fwd.stop()
            proxy.close()

    def test_client_gone_stops_retry(self):
        errors = []

        class _Gone:
            def fileno(self):
                raise OSError("gone")

        with self.assertRaises(OSError) as ctx:
            MOD.open_upstream(
                "127.0.0.1:1",
                ["region1.v2.argotunnel.com:7844"],
                timeout=0.1,
                retry_budget=5,
                client=_Gone(),
                logger=errors.append,
                sleeper=lambda _s: None,
            )
        self.assertIn("client closed", str(ctx.exception))

    def test_backoff_sequence_caps(self):
        steps = list(MOD.backoff_sequence(10, start=0.2, cap=3.0))
        self.assertAlmostEqual(sum(steps), 10, places=3)
        self.assertLessEqual(max(steps), 3.0)
        self.assertGreaterEqual(steps[0], 0.2)


class TestBlackholeRecoveryBeforeAfter(unittest.TestCase):
    """Reproducing check for the ~100 s egress black hole (P2-2b).

    A 100-second upstream EOF black hole is the same failure the live forwarder
    logged at 20:47:35Z and that left TLS handshakes failing through 21:53:54Z.

    BEFORE: retry_budget=0 (today's live forwarder). The client is closed on the
    first EOF, then a cloudflared-like 2/4/8/16/32 s reconnect loop dials again.
    Recovery cannot beat the leftover backoff after the path returns.

    AFTER: retry_budget covers the hole, CONNECT timeout is short, regions are
    raced. The original client socket is held and succeeds shortly after the
    path returns.
    """

    BLACKHOLE_S = 100.0

    def _run(self, retry_budget, use_cloudflared_loop, timeout=3.0):
        proxy = BlackholeThenLiveProxy(blackhole_s=self.BLACKHOLE_S, mode="eof")
        ports = free_ports(1)
        targets = ["region1.v2.argotunnel.com:7844", "region2.v2.argotunnel.com:7844"]
        logs = []
        fwd = MOD.EdgeForwarder(
            "127.0.0.1",
            ports,
            f"127.0.0.1:{proxy.port}",
            targets,
            logger=logs.append,
            connect_timeout=timeout,
            retry_budget=retry_budget,
            race=True,
        )
        fwd.start()
        t0 = time.monotonic()
        try:
            if use_cloudflared_loop:
                elapsed, resp = _cloudflared_like_reconnect(
                    ports[0], b"afterhole", budget=self.BLACKHOLE_S + 80
                )
            else:
                # Single held connection (the after-fix cloudflared does this: the
                # local TCP stays up while we retry CONNECT).
                resp = _one_shot_client(ports[0], b"afterhole", timeout=self.BLACKHOLE_S + 30)
                elapsed = time.monotonic() - t0
            return {
                "elapsed": elapsed,
                "ok": bool(resp) and b"ECHO=afterhole" in resp,
                "resp": resp,
                "after_path_up": elapsed - self.BLACKHOLE_S,
                "attempts": list(proxy.attempts),
                "logs": logs,
            }
        finally:
            fwd.stop()
            proxy.close()

    def test_100s_blackhole_recovery_before_vs_after(self):
        # After-fix first so a failure is cheaper to debug; both must run.
        after = self._run(retry_budget=120, use_cloudflared_loop=False, timeout=2.0)
        before = self._run(retry_budget=0, use_cloudflared_loop=True, timeout=2.0)
        print(
            "P2-2b 100s blackhole: "
            f"BEFORE elapsed={before['elapsed']:.1f}s ok={before['ok']} "
            f"after_path_up={before['after_path_up']:.1f}s; "
            f"AFTER elapsed={after['elapsed']:.1f}s ok={after['ok']} "
            f"after_path_up={after['after_path_up']:.1f}s",
            flush=True,
        )
        self.assertTrue(after["ok"], f"after-fix failed: {after}")
        self.assertTrue(before["ok"], f"legacy reconnect loop failed: {before}")
        # After: recover within ~one retry cycle of the path returning (< 8 s).
        self.assertLess(after["after_path_up"], 8.0)
        self.assertGreaterEqual(after["elapsed"], self.BLACKHOLE_S - 1)
        # Before: leftover 16/32 s cloudflared backoff after the path is back.
        self.assertGreater(before["after_path_up"], after["after_path_up"])
        # Persist numbers for the plan doc.
        out = Path("/tmp/p22b_blackhole_results.json")
        out.write_text(
            __import__("json").dumps(
                {
                    "blackhole_s": self.BLACKHOLE_S,
                    "before": {k: v for k, v in before.items() if k not in ("logs", "resp", "attempts")},
                    "after": {k: v for k, v in after.items() if k not in ("logs", "resp", "attempts")},
                    "before_after_path_up_s": before["after_path_up"],
                    "after_after_path_up_s": after["after_path_up"],
                    "before_elapsed_s": before["elapsed"],
                    "after_elapsed_s": after["elapsed"],
                },
                indent=2,
            )
            + "\n"
        )
        self.assertTrue(out.is_file())
