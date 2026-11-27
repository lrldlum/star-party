#!/usr/bin/env python3
"""Black-box tests for cf-edge-forward-p22b.py (QA review_p22b_a610de3.md P1-1, P1-2, P2-1, P3-2, P3-3).

The forwarder under test runs as a subprocess, so the SAME tests run against any forwarder file:
  CF_FWD_UNDER_TEST=<path> python3 -m unittest test_cf_edge_forward_p22b   (default: ./cf-edge-forward-p22b.py)
Fails-before proof: run against the pre-fix live file (git show 0ad4ead:deploy/box/cf-edge-forward.py) and the
a610de3 file; see PROGRESS.md for the matrix. Everything is on 127.0.0.1 with OS-assigned free ports and temp dirs.
Never touches 7844-7857, 8791, or any live state file.
"""
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FWD = os.environ.get("CF_FWD_UNDER_TEST", os.path.join(HERE, "cf-edge-forward-p22b.py"))
IS_P22B = os.path.basename(FWD) == "cf-edge-forward-p22b.py"
# A fake TLS ClientHello: starts with the TLS handshake record type 0x16 (what cloudflared sends first).
# The p22b forwarder only replays TLS handshakes (QA N4), so the fake must look like one.
HELLO = b"\x16HELLO\n"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class FakeProxy:
    """CONNECT proxy + fake edge. `plan(n)` gives the behaviour of the n-th CONNECT (0-based):
    'ok' (200, then answer HELLO\\n with SERVERHELLO\\n and echo), '200eof' (200 then close without reading),
    'eof' (close without a status line), 'trickle' (one header byte per second, forever), 'midstream' (ok, then
    close 0.5 s after SERVERHELLO), 'slow' (ok, but SERVERHELLO only after 2 s, reading the client meanwhile),
    'silent' (200, then read the client forever and never answer). Bytes each upstream got: self.received[n]."""

    def __init__(self, plan):
        self.plan = plan
        self.port = free_port()
        self.lock = threading.Lock()
        self.connects = []
        self.targets = []
        self.trickle_lifetimes = []
        self.received = {}
        self.open_now = 0
        self.open_max = 0
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", self.port))
        self.srv.listen(256)
        self.stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while not self.stop.is_set():
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(c,), daemon=True).start()

    def _handle(self, c):
        with self.lock:
            self.open_now += 1
            self.open_max = max(self.open_max, self.open_now)
        try:
            c.settimeout(20)
            buf = b""
            while b"\r\n\r\n" not in buf:
                ch = c.recv(4096)
                if not ch:
                    return
                buf += ch
            with self.lock:
                n = len(self.connects)
                self.connects.append(time.monotonic())
                self.targets.append(buf.split(b" ", 2)[1].decode(errors="replace"))
            mode = self.plan(n)
            if mode == "eof":
                return
            if mode == "trickle":
                t_start = time.monotonic()
                try:
                    for b in b"HTTP/1.1 200 Connection established\r\n\r\n" * 100:
                        if self.stop.is_set():
                            return
                        c.sendall(bytes([b]))
                        time.sleep(1.0)
                except OSError:
                    with self.lock:
                        self.trickle_lifetimes.append(time.monotonic() - t_start)
                return
            c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            if mode == "200eof":
                time.sleep(0.1)
                return
            rest = buf.partition(b"\r\n\r\n")[2]
            self.received[n] = rest
            if mode == "silent":
                while True:
                    ch = c.recv(65536)
                    if not ch:
                        return
                    self.received[n] += ch
            while b"HELLO\n" not in rest:
                ch = c.recv(4096)
                if not ch:
                    return
                rest += ch
                self.received[n] = rest
            if mode == "slow":
                t_end = time.monotonic() + 2.0
                while time.monotonic() < t_end:
                    c.settimeout(max(0.01, t_end - time.monotonic()))
                    try:
                        ch = c.recv(4096)
                    except socket.timeout:
                        break
                    if not ch:
                        return
                    self.received[n] += ch
                c.settimeout(20)
            c.sendall(b"SERVERHELLO\n")
            if mode == "midstream":
                time.sleep(0.5)
                return
            while True:
                ch = c.recv(4096)
                if not ch:
                    return
                c.sendall(ch)
        except OSError:
            pass
        finally:
            with self.lock:
                self.open_now -= 1
            try:
                c.close()
            except OSError:
                pass

    def close(self):
        self.stop.set()
        self.srv.close()


class FwdProc:
    def __init__(self, proxy, extra_env=None, nports=1):
        self.ports = [free_port() for _ in range(nports)]
        self.tmp = tempfile.mkdtemp(prefix="p22b-fwd-test-")
        self.logpath = os.path.join(self.tmp, "fwd.log")
        env = dict(os.environ, CF_FWD_PORTS=",".join(map(str, self.ports)),
                   SAND_EGRESS_TUNNEL_PROXY_ADDR=f"127.0.0.1:{proxy.port}",
                   CF_FWD_TARGETS="edge-a.test:7844,edge-b.test:7844")
        env.pop("CF_FWD_LOG_FILE", None)
        env.update(extra_env or {})
        self.out = open(os.path.join(self.tmp, "stdout.log"), "w")
        self.p = subprocess.Popen([sys.executable, FWD], env=env, stdout=self.out, stderr=subprocess.STDOUT)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.ports[-1]), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.05)
        time.sleep(0.2)

    def text(self):
        self.out.flush()
        t = ""
        for name in ("stdout.log", "fwd.log"):
            try:
                with open(os.path.join(self.tmp, name)) as fh:
                    t += fh.read()
            except OSError:
                pass
        return t

    def close(self):
        self.p.terminate()
        try:
            self.p.wait(5)
        except subprocess.TimeoutExpired:
            self.p.kill()
        self.out.close()


def hello_roundtrip(port, deadline=15.0):
    """cloudflared-like dial: send HELLO, need SERVERHELLO within `deadline`. Returns (ok, seconds, sock)."""
    t0 = time.monotonic()
    s = socket.create_connection(("127.0.0.1", port), timeout=deadline)
    s.sendall(HELLO)
    buf = b""
    try:
        while b"SERVERHELLO\n" not in buf:
            rem = deadline - (time.monotonic() - t0)
            if rem <= 0:
                return False, time.monotonic() - t0, s
            s.settimeout(rem)
            ch = s.recv(4096)
            if not ch:
                return False, time.monotonic() - t0, s
            buf += ch
    except OSError:
        return False, time.monotonic() - t0, s
    return True, time.monotonic() - t0, s


class P22bForwarderTests(unittest.TestCase):
    def setUp(self):
        self.cleanup = []

    def tearDown(self):
        for c in reversed(self.cleanup):
            c()

    def rig(self, plan, extra_env=None, nports=1):
        px = FakeProxy(plan)
        self.cleanup.append(px.close)
        fw = FwdProc(px, extra_env, nports)
        self.cleanup.append(fw.close)
        self.cleanup.insert(0, lambda: shutil.rmtree(fw.tmp, ignore_errors=True))  # runs last: no /tmp leftovers
        return px, fw

    def test_00_passthrough(self):
        px, fw = self.rig(lambda n: "ok")
        ok, took, s = hello_roundtrip(fw.ports[0], 5)
        self.assertTrue(ok)
        s.sendall(b"ping")
        s.settimeout(3)
        self.assertEqual(s.recv(4), b"ping")
        s.close()

    def test_p1_1_replay_after_200_then_eof(self):
        """P1-1: the proxy answers 200 and closes (twice); the client must still get the edge's reply."""
        px, fw = self.rig(lambda n: "200eof" if n < 2 else "ok")
        ok, took, s = hello_roundtrip(fw.ports[0], 15)
        s.close()
        self.assertTrue(ok, f"client saw EOF/timeout after {took:.1f}s; CONNECTs={len(px.connects)}")
        self.assertGreaterEqual(len(px.connects), 3)

    def test_retries_alternate_regions(self):
        """Retries spread across region1 and region2 (alternate targets on each attempt)."""
        px, fw = self.rig(lambda n: "200eof" if n < 3 else "ok")
        ok, took, s = hello_roundtrip(fw.ports[0], 15)
        s.close()
        self.assertTrue(ok)
        self.assertGreaterEqual(len(set(px.targets[:4])), 2, f"targets {px.targets}")
        self.assertNotEqual(px.targets[0], px.targets[1], f"no alternation: {px.targets}")

    def test_p1_2_hold_capped_under_cloudflared_deadline(self):
        """P1-2: path down (200-then-EOF forever): hold the dial, but close it before cloudflared's 15 s deadline."""
        px, fw = self.rig(lambda n: "200eof", {"CF_FWD_HOLD": "12"})
        t0 = time.monotonic()
        s = socket.create_connection(("127.0.0.1", fw.ports[0]), timeout=5)
        s.sendall(HELLO)
        s.settimeout(30)
        try:
            while s.recv(4096):
                pass
        except OSError:
            pass
        held = time.monotonic() - t0
        s.close()
        self.assertGreaterEqual(held, 9.0, f"closed after {held:.1f}s: no hold/retry")
        self.assertLessEqual(held, 13.5, f"held {held:.1f}s: past cloudflared's 15 s dial deadline budget")

    def test_p2_1_stop_when_client_gone(self):
        """P2-1: once the client closes (its ClientHello already sent), at most one more CONNECT may start."""
        for mode in ("eof", "200eof"):
            with self.subTest(mode=mode):
                px, fw = self.rig(lambda n, m=mode: m, {"CF_FWD_HOLD": "60", "CF_FWD_RETRY_BUDGET": "60"})
                s = socket.create_connection(("127.0.0.1", fw.ports[0]), timeout=5)
                s.sendall(HELLO)
                time.sleep(1.5)
                s.close()
                t_close = time.monotonic()
                time.sleep(5)
                after = [t for t in px.connects if t > t_close + 0.5]
                self.assertLessEqual(len(after), 1, f"{mode}: {len(after)} CONNECTs after the client left")

    def test_p2_1_concurrency_cap(self):
        """P2-1: a flood of held clients must not open more than CF_FWD_MAX_CLIENTS upstreams at once."""
        px, fw = self.rig(lambda n: "200eof", {"CF_FWD_MAX_CLIENTS": "8", "CF_FWD_HOLD": "12",
                                                "CF_FWD_RETRY_BUDGET": "12", "CF_FWD_BUDGET": "12"})
        socks = []
        for _ in range(40):
            try:
                s = socket.create_connection(("127.0.0.1", fw.ports[0]), timeout=2)
                s.sendall(HELLO)
                socks.append(s)
            except OSError:
                pass
        time.sleep(4)
        n_threads = -1
        try:
            n_threads = int([l for l in open(f"/proc/{fw.p.pid}/status") if l.startswith("Threads")][0].split()[1])
        except OSError:
            pass
        for s in socks:
            s.close()
        self.assertLessEqual(px.open_max, 8 + 2, f"proxy saw {px.open_max} concurrent CONNECTs")
        self.assertLessEqual(n_threads, 8 + 10, f"forwarder had {n_threads} threads")

    def test_p3_3_connect_deadline_is_total(self):
        """P3-3: a trickling proxy must not stretch one CONNECT past CF_FWD_CONNECT_TIMEOUT (one total deadline)."""
        px, fw = self.rig(lambda n: "trickle", {"CF_FWD_CONNECT_TIMEOUT": "3", "CF_FWD_HOLD": "12"})
        s = socket.create_connection(("127.0.0.1", fw.ports[0]), timeout=5)
        s.sendall(HELLO)
        time.sleep(9)
        s.close()
        # the forwarder must abandon each trickling CONNECT within ~3 s (the proxy sees its socket close)
        self.assertGreaterEqual(len(px.trickle_lifetimes), 1, "no CONNECT was abandoned in 9 s (per-recv timeout)")
        # (the fake proxy notices the close on its next 1 s write, so allow ~2 s of detection lag)
        self.assertLessEqual(max(px.trickle_lifetimes), 6.0, f"CONNECT lifetimes {px.trickle_lifetimes}")

    def test_p3_2_logs_200_then_eof_and_stream_close(self):
        """P3-2: 200-then-EOF and a mid-stream upstream close are both named in the log."""
        px, fw = self.rig(lambda n: "200eof" if n < 1 else "midstream")
        ok, took, s = hello_roundtrip(fw.ports[0], 15)
        time.sleep(1.5)
        s.close()
        time.sleep(0.5)
        log = fw.text()
        self.assertIn("200-then-EOF", log)
        self.assertIn("closed_by=upstream", log)

    def test_p3_2_failure_lines_rate_limited(self):
        """P3-2: 4 clients x 20 s of failures must not flood the log (one summary per port per 10 s)."""
        px, fw = self.rig(lambda n: "200eof", {"CF_FWD_HOLD": "12"}, nports=4)
        stop = threading.Event()

        def dialer(port):
            while not stop.is_set():
                try:
                    s = socket.create_connection(("127.0.0.1", port), timeout=2)
                    s.sendall(HELLO)
                    s.settimeout(15)
                    while s.recv(4096):
                        pass
                except OSError:
                    pass
                time.sleep(0.2)
        ts = [threading.Thread(target=dialer, args=(p,), daemon=True) for p in fw.ports]
        for t in ts:
            t.start()
        time.sleep(20)
        stop.set()
        lines = [l for l in fw.text().splitlines() if "listening on" not in l]
        self.assertGreater(len(px.connects), 20)
        self.assertLessEqual(len(lines), 40, f"{len(lines)} log lines for {len(px.connects)} failed CONNECTs")

    def test_p3_2_log_rotates(self):
        """P3-2: the forwarder's own log file rotates by size."""
        px, fw = self.rig(lambda n: "ok", {"CF_FWD_LOG_FILE": "", "CF_FWD_LOG_MAX_BYTES": "400", "CF_FWD_LOG_KEEP": "2"})
        fw.close()
        log = os.path.join(fw.tmp, "fwd.log")
        px2, fw2 = self.rig(lambda n: "ok", {"CF_FWD_LOG_FILE": log, "CF_FWD_LOG_MAX_BYTES": "400",
                                             "CF_FWD_LOG_KEEP": "2"})
        for _ in range(12):
            ok, _, s = hello_roundtrip(fw2.ports[0], 5)
            s.close()
            time.sleep(0.1)
        time.sleep(0.5)
        self.assertTrue(os.path.exists(log + ".1"), "no rotated file")
        self.assertFalse(os.path.exists(log + ".3"), "kept more than CF_FWD_LOG_KEEP")
        self.assertLessEqual(os.path.getsize(log), 400 + 300)

    def test_probe_reports_path(self):
        """Path probe (used by tunnel-ready-watch.sh): exit 0 when the edge answers, 1 on 200-then-EOF."""
        for mode, want in (("ok", 0), ("200eof", 1)):
            px = FakeProxy(lambda n, m=mode: m)
            self.cleanup.append(px.close)
            env = dict(os.environ, SAND_EGRESS_TUNNEL_PROXY_ADDR=f"127.0.0.1:{px.port}",
                       CF_FWD_TARGETS="edge-a.test:7844", CF_PROBE_PAYLOAD="HELLO\\n", CF_PROBE_TIMEOUT="3",
                       CF_FWD_PORTS=str(free_port()))  # a non-p22b file would start a forwarder: never on live ports
            try:
                r = subprocess.run([sys.executable, FWD, "probe"], env=env, capture_output=True, text=True, timeout=20)
            except subprocess.TimeoutExpired:
                self.fail(f"{mode}: no probe mode (process did not exit)")
            self.assertEqual(r.returncode, want, f"{mode}: rc={r.returncode} out={r.stdout!r}")

    def test_probe_is_gentle_on_the_proxy(self):
        """Nov 27 ask: probing a dark path must not hammer the egress proxy: at most one CONNECT per region."""
        px = FakeProxy(lambda n: "200eof")
        self.cleanup.append(px.close)
        env = dict(os.environ, SAND_EGRESS_TUNNEL_PROXY_ADDR=f"127.0.0.1:{px.port}",
                   CF_FWD_TARGETS="edge-a.test:7844,edge-b.test:7844", CF_PROBE_PAYLOAD="HELLO\\n",
                   CF_PROBE_TIMEOUT="8", CF_FWD_PORTS=str(free_port()))
        try:
            r = subprocess.run([sys.executable, FWD, "probe"], env=env, capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            self.fail("no probe mode (process did not exit)")
        self.assertEqual(r.returncode, 1)
        self.assertLessEqual(len(px.connects), 2, f"{len(px.connects)} CONNECTs for one probe")

    def test_held_dial_is_gentle_on_the_proxy(self):
        """A dial held through a dark path (200-then-EOF) makes at most ~6 CONNECTs in its 12 s hold."""
        px, fw = self.rig(lambda n: "200eof", {"CF_FWD_HOLD": "12"})
        s = socket.create_connection(("127.0.0.1", fw.ports[0]), timeout=5)
        s.sendall(HELLO)
        s.settimeout(20)
        try:
            while s.recv(4096):
                pass
        except OSError:
            pass
        s.close()
        self.assertGreaterEqual(len(px.connects), 3, "no retry at all")
        self.assertLessEqual(len(px.connects), 8, f"{len(px.connects)} CONNECTs for one held dial")

    def test_n2_double_sigterm_with_blocked_stdout_exits(self):
        """N2 (QA unit/sig_fifo.sh): stdout is a full pipe nobody drains, two SIGTERMs 0.5 s apart, then the pipe is
        drained: the forwarder must exit and free its port (497f230 deadlocked in its own signal handler)."""
        px = FakeProxy(lambda n: "ok")
        self.cleanup.append(px.close)
        port = free_port()
        r_fd, w_fd = os.pipe()
        env = dict(os.environ, CF_FWD_PORTS=str(port), SAND_EGRESS_TUNNEL_PROXY_ADDR=f"127.0.0.1:{px.port}",
                   CF_FWD_TARGETS="edge-a.test:7844")
        env.pop("CF_FWD_LOG_FILE", None)
        p = subprocess.Popen([sys.executable, FWD], env=env, stdout=w_fd, stderr=subprocess.DEVNULL)
        self.cleanup.append(lambda: (p.poll() is None and p.kill(), p.wait()))
        self.cleanup.append(lambda: [os.close(fd) for fd in (r_fd, w_fd) if _fd_open(fd)])
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.05)
        time.sleep(0.3)
        # fill the pipe through a SEPARATE non-blocking open (O_NONBLOCK on w_fd itself would be shared with the
        # child's stdout and turn its blocking write into an error): the child's next log write then blocks
        # inside the logger lock, exactly as in QA's sig_fifo.sh
        fill = os.open(f"/proc/self/fd/{w_fd}", os.O_WRONLY | os.O_NONBLOCK)
        try:
            while True:
                os.write(fill, b"x" * 4096)
        except BlockingIOError:
            pass
        finally:
            os.close(fill)
        p.send_signal(signal.SIGTERM)
        time.sleep(0.5)
        p.send_signal(signal.SIGTERM)
        time.sleep(0.5)
        os.set_blocking(r_fd, False)
        t_end = time.monotonic() + 2.0
        while time.monotonic() < t_end:   # drain for 2 s
            try:
                if not os.read(r_fd, 65536):
                    break
            except BlockingIOError:
                time.sleep(0.05)
        try:
            p.wait(3)
        except subprocess.TimeoutExpired:
            self.fail("forwarder still alive after 2 SIGTERMs + pipe drained (signal-handler deadlock)")
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=0.5).close()

    def test_n3_client_bytes_during_first_byte_wait_reach_upstream(self):
        """N3: bytes the client sends while the forwarder waits for the edge's first byte must reach the edge."""
        px, fw = self.rig(lambda n: "slow")
        s = socket.create_connection(("127.0.0.1", fw.ports[0]), timeout=5)
        s.sendall(HELLO)
        time.sleep(1.0)
        s.sendall(b"PART2\n")
        s.settimeout(8)
        buf = b""
        try:
            while b"SERVERHELLO\n" not in buf:
                ch = s.recv(4096)
                if not ch:
                    break
                buf += ch
        except OSError:
            pass
        s.close()
        self.assertIn(b"SERVERHELLO\n", buf)
        self.assertIn(b"PART2\n", px.received.get(0, b""), f"upstream got {px.received.get(0, b'')!r}")

    def test_n3_oversize_hold_buffer_aborts_visibly(self):
        """N3: more than 256 KB before the first upstream byte: abort the stream and log it, never truncate quietly."""
        px, fw = self.rig(lambda n: "silent", {"CF_FWD_HOLD": "12"})
        s = socket.create_connection(("127.0.0.1", fw.ports[0]), timeout=5)
        s.sendall(HELLO)
        time.sleep(0.3)
        s.settimeout(5)
        try:
            for _ in range(80):              # 320 KB in 4 KB writes
                s.sendall(b"y" * 4096)
        except OSError:
            pass
        closed = False
        s.settimeout(6)
        try:
            closed = s.recv(4096) == b""
        except OSError:
            closed = True
        s.close()
        time.sleep(0.5)
        self.assertTrue(closed, "stream still open after the client overflowed the hold buffer")
        self.assertIn("stream aborted", fw.text(), "overflow not logged")

    def test_n4_non_tls_bytes_are_not_replayed(self):
        """N4: a non-TLS first payload (e.g. a plain POST) is delivered once, never replayed on a fresh CONNECT."""
        px, fw = self.rig(lambda n: "200eof" if n < 3 else "ok")
        s = socket.create_connection(("127.0.0.1", fw.ports[0]), timeout=5)
        s.sendall(b"POST /api/pay HTTP/1.1\r\n\r\nHELLO\n")
        s.settimeout(15)
        try:
            while s.recv(4096):
                pass
        except OSError:
            pass
        s.close()
        self.assertEqual(len(px.connects), 1, f"{len(px.connects)} CONNECTs: non-TLS payload replayed")

    def test_n5_cap_counts_only_held_dials(self):
        """N5: CF_FWD_MAX_CLIENTS caps held dials; healthy piping streams do not use up the cap."""
        px, fw = self.rig(lambda n: "ok", {"CF_FWD_MAX_CLIENTS": "4"})
        socks = []
        try:
            for i in range(8):
                ok, took, s = hello_roundtrip(fw.ports[0], 5)
                socks.append(s)
                self.assertTrue(ok, f"stream {i + 1} of 8 refused with a cap of 4 held dials")
            for s in socks:
                s.sendall(b"ping")
                s.settimeout(3)
                self.assertEqual(s.recv(4), b"ping")
        finally:
            for s in socks:
                s.close()

    def test_n6_bad_env_falls_back_to_defaults(self):
        """N6: values that would make the forwarder listen but forward nothing fall back to defaults, with a log line."""
        for key, val in (("CF_FWD_HOLD", "0"), ("CF_FWD_HOLD", "-1"), ("CF_FWD_CONNECT_TIMEOUT", "0"),
                         ("CF_FWD_MAX_CLIENTS", "0")):
            with self.subTest(key=key, val=val):
                px, fw = self.rig(lambda n: "200eof" if n < 1 else "ok", {key: val})
                ok, took, s = hello_roundtrip(fw.ports[0], 15)
                s.close()
                self.assertTrue(ok, f"{key}={val}: forwarded nothing")
                self.assertIn(key, fw.text(), f"{key}={val}: no config log line")

    def test_probe_tls_clienthello_is_real(self):
        if not IS_P22B:
            self.skipTest("module-level helper; p22b only")
        import importlib.util
        spec = importlib.util.spec_from_file_location("fwd", FWD)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        h = m.client_hello()
        self.assertEqual(h[0], 0x16)  # TLS handshake record
        self.assertIn(b"probe.cftunnel.com", h)


def _fd_open(fd):
    try:
        os.fstat(fd)
        return True
    except OSError:
        return False


if __name__ == "__main__":
    unittest.main(verbosity=2)
