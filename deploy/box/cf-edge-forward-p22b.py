#!/usr/bin/env python3
"""P2-2b edge forwarder for the NAMED tunnel only (installed as /usr/local/bin/cf-edge-forward-p22b.py).

The old forwarder (cf-edge-forward.py, ports 7844-7847) stays unchanged for the quick tunnel and the OTA tunnel.
This one listens on NAMED_CF_EDGE_PORTS (default 7854-7857) and does HTTP CONNECT through the one box egress
proxy (127.0.0.1:8791) to region1/region2.v2.argotunnel.com:7844.

Why (QA review_p22b_a610de3.md): the usual live failure is the proxy answering "200" to CONNECT and then closing
the stream before any byte comes back. A forwarder that treats the 200 as success hands that EOF straight to
cloudflared ("TLS handshake with edge error: EOF"). So this forwarder:

  1. reads the client's first bytes (the TLS ClientHello) into a buffer before opening the upstream;
  2. CONNECTs, sends the buffered bytes, and waits for the FIRST UPSTREAM BYTE. Only then does it start piping.
     EOF or a timeout before the first byte ("200-then-EOF" / "no first byte") counts as a failed attempt, and it
     retries with a fresh CONNECT and replays the buffer;
  3. holds one client at most CF_FWD_HOLD seconds (default 12) because cloudflared abandons a dial at 15 s
     (supervisor/tunnel.go dialTimeout); holding longer is pointless and was the a610de3 design error;
  4. stops retrying as soon as the client has gone (FIN seen with recv()==b'' on the already-drained socket);
  5. uses ONE monotonic deadline per CONNECT exchange (CF_FWD_CONNECT_TIMEOUT, default 4 s), not a per-recv timeout;
  6. caps concurrent HELD dials (CF_FWD_MAX_CLIENTS, default 32; extras are closed at once). A stream gives its slot
     back as soon as it is piping, so healthy streams never count (QA 497f230 N5);
  6a. replays only a TLS handshake (first byte 0x16). Anything else is sent once and piped at once, never replayed
     (QA N4). Client bytes that arrive during the first-byte wait are forwarded AND kept for the replay; more than
     256 KB before the first upstream byte aborts the stream (upstream sees a partial prefix then EOF, never a
     silently shortened stream that looks complete) with a log line (QA N3, wording QA NEW-7);
  6b. range-checks every CF_FWD_* tunable and falls back to the default with a "config:" log line (QA N6);
  6c. SIGTERM/SIGINT only set a flag; listeners are shut down (which wakes accept()) and "shut down" is logged
     after that, best effort, so a blocked stdout can't keep the process alive (QA N2);
  7. logs one line per stream close (bytes each way, duration, who closed, attempts) and at most one failure summary
     per port per CF_FWD_LOG_SUMMARY_SEC (10 s), naming 200-then-EOF explicitly;
  8. writes its own size-rotated log when CF_FWD_LOG_FILE is set (CF_FWD_LOG_MAX_BYTES 5 MB, CF_FWD_LOG_KEEP 3).

Recovery after a long egress hole is NOT this file's job (a held dial cannot outlast cloudflared's 15 s deadline).
That is handled by cloudflared --retries 2 and the path-aware tunnel-ready-watch.sh, which uses `probe` below.

Usage:
  cf-edge-forward-p22b.py            run the forwarder (env CF_FWD_PORTS, SAND_EGRESS_TUNNEL_PROXY_ADDR, ...)
  cf-edge-forward-p22b.py probe      one end-to-end path check through the egress proxy: CONNECT, send a TLS
                                     ClientHello (SNI probe.cftunnel.com, like cloudflared's own prechecks) and wait
                                     for the first byte. Exit 0 = path up, 1 = down. Total budget CF_PROBE_TIMEOUT (8 s).
Never prints secrets (it never sees any).
"""
import collections
import os
import select
import signal
import socket
import ssl
import sys
import threading
import time

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORTS = "7854,7855,7856,7857"
DEFAULT_PROXY = "127.0.0.1:8791"
DEFAULT_TARGETS = "region1.v2.argotunnel.com:7844,region2.v2.argotunnel.com:7844"
DEFAULT_CONNECT_TIMEOUT = 4.0
DEFAULT_FIRST_BYTE_TIMEOUT = 5.0
DEFAULT_HOLD = 12.0
DEFAULT_PREFETCH = 5.0
DEFAULT_MAX_CLIENTS = 32
DEFAULT_SUMMARY_SEC = 10.0
DEFAULT_LOG_MAX = 5 * 1024 * 1024
DEFAULT_LOG_KEEP = 3
MAX_BUFFER = 256 * 1024
PROBE_SNI = "probe.cftunnel.com"


def env_float(env, key, default):
    raw = env.get(key)
    if raw is None or raw == "":
        return float(default)
    return float(raw)


def env_int(env, key, default):
    raw = env.get(key)
    if raw is None or raw == "":
        return int(default)
    return int(raw)


def parse_ports(env=None):
    env = os.environ if env is None else env
    raw = env.get("CF_FWD_PORTS") or DEFAULT_PORTS
    ports, seen = [], set()
    for part in raw.replace(" ", ",").split(","):
        part = part.strip()
        if not part:
            continue
        p = int(part)
        if not 1 <= p <= 65535:
            raise ValueError(f"invalid port: {p}")
        if p not in seen:
            seen.add(p)
            ports.append(p)
    if not ports:
        raise ValueError("no listen ports configured")
    return ports


def parse_targets(env=None):
    env = os.environ if env is None else env
    targets = [t.strip() for t in env.get("CF_FWD_TARGETS", DEFAULT_TARGETS).split(",") if t.strip()]
    if not targets:
        raise ValueError("no upstream targets configured")
    return targets


def targets_for_index(targets, idx):
    shift = idx % len(targets)
    return list(targets[shift:]) + list(targets[:shift])


def configure_socket(sock):
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for opt, val in (("TCP_KEEPIDLE", 30), ("TCP_KEEPINTVL", 10), ("TCP_KEEPCNT", 3)):
            if hasattr(socket, opt):
                sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, opt), val)
    except OSError:
        pass


def close_quietly(*socks):
    for s in socks:
        if s is None:
            continue
        try:
            s.close()
        except OSError:
            pass


class Logger:
    """Thread-safe line logger. File mode rotates by size (name, name.1 .. name.<keep>)."""

    def __init__(self, path=None, max_bytes=DEFAULT_LOG_MAX, keep=DEFAULT_LOG_KEEP):
        self.path = path
        self.max_bytes = max_bytes
        self.keep = keep
        self._lock = threading.Lock()

    def _rotate(self):
        for i in range(self.keep - 1, 0, -1):
            src = f"{self.path}.{i}"
            if os.path.exists(src):
                os.replace(src, f"{self.path}.{i + 1}")
        if os.path.exists(self.path):
            os.replace(self.path, f"{self.path}.1")

    def __call__(self, msg):
        line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + msg + "\n"
        with self._lock:
            if not self.path:
                sys.stdout.write(line)
                sys.stdout.flush()
                return
            try:
                if os.path.exists(self.path) and os.path.getsize(self.path) + len(line) > self.max_bytes:
                    self._rotate()
                with open(self.path, "a") as fh:
                    fh.write(line)
            except OSError:
                sys.stdout.write(line)
                sys.stdout.flush()


class AttemptError(Exception):
    """kind: connect_refused | connect_eof | connect_status | connect_timeout | early_eof | first_byte_timeout"""

    def __init__(self, kind, detail=""):
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind


KIND_LABEL = {
    "early_eof": "200-then-EOF (upstream closed before the first byte)",
    "first_byte_timeout": "200 but no first byte",
    "connect_eof": "proxy closed the CONNECT",
    "connect_status": "proxy refused the CONNECT",
    "connect_timeout": "CONNECT timed out",
    "connect_refused": "proxy unreachable",
}


def connect_via_proxy(proxy_addr, target, deadline):
    """One CONNECT exchange under ONE absolute monotonic deadline. Returns (sock, leftover_bytes)."""
    ph, pp = proxy_addr.rsplit(":", 1)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise AttemptError("connect_timeout", "no time left")
    try:
        s = socket.create_connection((ph, int(pp)), timeout=remaining)
    except socket.timeout:
        raise AttemptError("connect_timeout", f"dial {proxy_addr}")
    except OSError as e:
        raise AttemptError("connect_refused", f"dial {proxy_addr}: {e}")
    try:
        configure_socket(s)
        s.settimeout(max(0.01, deadline - time.monotonic()))
        s.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AttemptError("connect_timeout", f"{target} after {len(buf)} header bytes")
            s.settimeout(remaining)
            chunk = s.recv(4096)
            if not chunk:
                raise AttemptError("connect_eof", f"{target} after {len(buf)} header bytes")
            buf += chunk
            if len(buf) > 16384:
                raise AttemptError("connect_status", f"{target} header too long")
        head, _, rest = buf.partition(b"\r\n\r\n")
        first = head.split(b"\r\n", 1)[0]
        parts = first.split()
        if len(parts) < 2 or parts[1] != b"200":
            raise AttemptError("connect_status", f"{target} {first[:80]!r}")
        return s, rest
    except socket.timeout:
        close_quietly(s)
        raise AttemptError("connect_timeout", target)
    except AttemptError:
        close_quietly(s)
        raise
    except OSError as e:
        close_quietly(s)
        raise AttemptError("connect_eof", f"{target}: {e}")


class BufferOverflow(Exception):
    """The client sent more than MAX_BUFFER before the first upstream byte: never truncate, abort the hold visibly."""


def wait_first_byte(up, rest, deadline, client=None, buf=None):
    """After sending the replay buffer: return the first upstream bytes, or raise.
    Client bytes that arrive meanwhile are forwarded to `up` AND appended to `buf` (so a retry replays them too).
    Returns None if the client went away while we waited. Raises BufferOverflow past MAX_BUFFER."""
    if rest:
        return rest
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AttemptError("first_byte_timeout")
        watch = [up] + ([client] if client is not None else [])
        r, _, _ = select.select(watch, [], [], min(remaining, 1.0))
        if client is not None and client in r:
            before = len(buf) if buf is not None else 0
            if client_gone(client, buf):
                return None
            if buf is not None and len(buf) > before:
                try:
                    up.sendall(bytes(buf[before:]))
                except OSError as e:
                    raise AttemptError("early_eof", str(e))
        if up in r:
            try:
                data = up.recv(65536)
            except OSError as e:
                raise AttemptError("early_eof", str(e))
            if not data:
                raise AttemptError("early_eof")
            return data


def client_gone(client, extra=None):
    """Non-blocking check on a client whose first bytes are already consumed: recv()==b'' means FIN.
    Any further bytes are appended to `extra` (a bytearray) so they are replayed too; more than MAX_BUFFER raises
    BufferOverflow (never silently dropped)."""
    try:
        r, _, _ = select.select([client], [], [], 0)
        if not r:
            return False
        data = client.recv(65536, socket.MSG_DONTWAIT)
    except BlockingIOError:
        return False
    except OSError:
        return True
    if not data:
        return True
    if extra is not None:
        if len(extra) + len(data) > MAX_BUFFER:
            raise BufferOverflow(f"{len(extra) + len(data)} bytes before the first upstream byte")
        extra.extend(data)
    return False


class FailureSummary:
    """At most one failure line per port per `every` seconds."""

    def __init__(self, logger, every):
        self.logger = logger
        self.every = every
        self.lock = threading.Lock()
        self.counts = collections.defaultdict(collections.Counter)
        self.last_emit = {}

    def add(self, port, kind):
        with self.lock:
            self.counts[port][kind] += 1
        self.maybe_emit(port)

    def maybe_emit(self, port, force=False):
        with self.lock:
            now = time.monotonic()
            c = self.counts.get(port)
            if not c:
                return
            if not force and now - self.last_emit.get(port, 0) < self.every:
                return
            self.last_emit[port] = now
            parts = ", ".join(f"{n} {KIND_LABEL.get(k, k)}" for k, n in sorted(c.items()))
            self.counts[port] = collections.Counter()
        self.logger(f"port {port} upstream failures: {parts}")


class EdgeForwarder:
    def __init__(self, host, ports, proxy_addr, targets, logger=None, connect_timeout=DEFAULT_CONNECT_TIMEOUT,
                 first_byte_timeout=DEFAULT_FIRST_BYTE_TIMEOUT, hold=DEFAULT_HOLD, prefetch=DEFAULT_PREFETCH,
                 max_clients=DEFAULT_MAX_CLIENTS, summary_every=DEFAULT_SUMMARY_SEC):
        self.host = host
        self.ports = list(ports)
        self.proxy_addr = proxy_addr
        self.targets = list(targets)
        self.logger = logger or Logger()
        self.connect_timeout = connect_timeout
        self.first_byte_timeout = first_byte_timeout
        self.hold = hold
        self.prefetch = prefetch
        self.max_clients = max_clients
        self._slots = threading.BoundedSemaphore(max_clients)
        self._rejected = collections.Counter()
        self.summary = FailureSummary(self.logger, summary_every)
        self._stop = threading.Event()
        self._servers = []

    # ---- one client
    def _handle(self, client, port, ordered):
        released = [False]

        def release_slot():  # N5: the cap is for HELD dials; a stream gives its slot back once it is piping
            if not released[0]:
                released[0] = True
                self._slots.release()
        try:
            self._serve(client, port, ordered, release_slot)
        except Exception as e:  # never let a thread die silently
            self.logger(f"port {port} internal error: {type(e).__name__}: {e}")
            close_quietly(client)
        finally:
            release_slot()

    def _serve(self, client, port, ordered, release_slot=lambda: None):
        t0 = time.monotonic()
        hold_deadline = t0 + self.hold
        configure_socket(client)
        # 1. prefetch the client's first bytes (TLS ClientHello) so they can be replayed
        buf = bytearray()
        client.settimeout(max(0.01, min(self.prefetch, self.hold)))
        try:
            data = client.recv(65536)
        except socket.timeout:
            data = None  # server-speaks-first protocol: no gating possible, pipe as soon as CONNECT is up
        except OSError:
            data = b""
        if data == b"":
            close_quietly(client)
            return
        if data:
            buf.extend(data)
        client.settimeout(None)
        # N4: replay is only safe for a TLS handshake (record type 0x16): a ClientHello can be resent to a fresh
        # upstream, application bytes cannot. Anything else gets ONE delivery: CONNECT retries happen only before
        # a single byte is sent, and the stream is piped as soon as CONNECT is up (no first-byte gating).
        replay = bool(buf) and buf[0] == 0x16
        # 2. attempts until the first upstream byte, within the hold cap
        attempts, kinds, n = 0, collections.Counter(), 0
        sleep_s = 0.5   # 0.5, 1, 2, 2 ... s between attempts: at most ~6 CONNECTs per held dial (don't hammer 8791)
        while True:
            if attempts and self._gone(client, buf, port, attempts, kinds, t0):
                return
            now = time.monotonic()
            if hold_deadline - now < 0.2:
                self._log_giveup(port, attempts, kinds, t0, f"hold cap {self.hold:g}s reached")
                close_quietly(client)
                return
            target = ordered[n % len(ordered)]
            n += 1
            attempts += 1
            up = None
            try:
                up, rest = connect_via_proxy(self.proxy_addr, target, min(now + self.connect_timeout, hold_deadline))
                if buf and not replay:
                    try:
                        up.sendall(bytes(buf))
                    except OSError as e:  # bytes may be partly delivered: never resend non-TLS data
                        close_quietly(up)
                        kinds["early_eof"] += 1
                        self._log_giveup(port, attempts, kinds, t0, f"upstream closed while sending non-TLS bytes "
                                         f"({e}); not replayed")
                        close_quietly(client)
                        return
                    first = rest
                elif buf:
                    up.settimeout(max(0.01, hold_deadline - time.monotonic()))
                    up.sendall(bytes(buf))
                    up.settimeout(None)
                    first = wait_first_byte(up, rest, min(time.monotonic() + self.first_byte_timeout, hold_deadline),
                                            client, buf)
                    if first is None:
                        close_quietly(up)
                        self._log_giveup(port, attempts, kinds, t0, "client closed")
                        close_quietly(client)
                        return
                else:
                    first = rest
                break
            except BufferOverflow as e:  # N3: never truncate; abort the stream and say so
                close_quietly(up)
                self._log_giveup(port, attempts, kinds, t0, f"client sent more than {MAX_BUFFER // 1024} KB before "
                                 f"the first upstream byte ({e}); stream aborted (upstream got a partial prefix, then EOF; "
                                 f"client closed)")
                close_quietly(client)
                return
            except AttemptError as e:
                close_quietly(up)
                kinds[e.kind] += 1
                self.summary.add(port, e.kind)
            except OSError as e:
                close_quietly(up)
                kinds["early_eof"] += 1
                self.summary.add(port, "early_eof")
            # short, client-aware pause before the next attempt
            pause = min(sleep_s, max(0.0, hold_deadline - time.monotonic() - 0.2))
            sleep_s = min(sleep_s * 2, 2.0)
            if pause > 0:
                r, _, _ = select.select([client], [], [], pause)
                if r and self._gone(client, buf, port, attempts, kinds, t0):
                    return
        # 3. connected: deliver the first bytes and pipe
        wait_s = time.monotonic() - t0
        if attempts > 1:
            self.summary.maybe_emit(port, force=True)
            self.logger(f"port {port} recovered via {target} after {attempts} attempts in {wait_s:.1f}s "
                        f"({self._kinds(kinds)})")
        try:
            if first:
                client.sendall(first)
        except OSError:
            close_quietly(up, client)
            self.logger(f"port {port} stream {target} closed_by=client before first byte delivered")
            return
        release_slot()
        sent_up, sent_down, closed_by = len(buf), len(first or b""), self._pipe(client, up)
        self.logger(f"port {port} stream {target} closed_by={closed_by[0]} up={sent_up + closed_by[1]}B "
                    f"down={sent_down + closed_by[2]}B dur={time.monotonic() - t0:.1f}s attempts={attempts}")

    def _gone(self, client, buf, port, attempts, kinds, t0):
        """True (and the client is closed + logged) if the client left or overflowed the replay buffer."""
        try:
            if not client_gone(client, buf):
                return False
            why = "client closed"
        except BufferOverflow as e:
            why = (f"client sent more than {MAX_BUFFER // 1024} KB before the first upstream byte ({e}); "
                   f"stream aborted (no upstream open; an earlier failed attempt may have got a partial prefix "
                   f"before its EOF; client closed)")
        self._log_giveup(port, attempts, kinds, t0, why)
        close_quietly(client)
        return True

    @staticmethod
    def _kinds(kinds):
        return ", ".join(f"{n} {KIND_LABEL.get(k, k)}" for k, n in sorted(kinds.items())) or "none"

    def _log_giveup(self, port, attempts, kinds, t0, why):
        self.summary.maybe_emit(port, force=True)
        self.logger(f"port {port} gave up after {attempts} attempts in {time.monotonic() - t0:.1f}s: {why} "
                    f"({self._kinds(kinds)})")

    def _pipe(self, client, up):
        """select() loop both ways. Returns (closed_by, bytes_up, bytes_down)."""
        b_up = b_down = 0
        closed_by = "stop"
        socks = [client, up]
        try:
            while not self._stop.is_set():
                r, _, _ = select.select(socks, [], [], 1.0)
                for s in r:
                    try:
                        data = s.recv(65536)
                    except OSError:
                        data = b""
                        closed_by = "error_" + ("client" if s is client else "upstream")
                    if not data:
                        if not closed_by.startswith("error"):
                            closed_by = "client" if s is client else "upstream"
                        return closed_by, b_up, b_down
                    dst = up if s is client else client
                    try:
                        dst.sendall(data)
                    except OSError:
                        return ("error_upstream" if dst is up else "error_client"), b_up, b_down
                    if s is client:
                        b_up += len(data)
                    else:
                        b_down += len(data)
            return closed_by, b_up, b_down
        finally:
            close_quietly(client, up)

    # ---- listeners
    def _accept_loop(self, srv, port, ordered):
        while not self._stop.is_set():
            try:
                c, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    break
                time.sleep(0.05)
                continue
            if not self._slots.acquire(blocking=False):
                close_quietly(c)
                self._rejected[port] += 1
                self.summary.add(port, "over_max_clients")
                continue
            threading.Thread(target=self._handle, args=(c, port, ordered), daemon=True).start()

    def start(self):
        bound = []
        try:
            for idx, port in enumerate(self.ports):
                srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind((self.host, port))
                srv.listen(64)
                bound.append((srv, port, targets_for_index(self.targets, idx)))
        except Exception:
            close_quietly(*[b[0] for b in bound])
            raise
        for srv, port, ordered in bound:
            self._servers.append(srv)
            self.logger(f"listening on {self.host}:{port} -> CONNECT {ordered[0]} (then {','.join(ordered[1:]) or 'none'})"
                        f" via {self.proxy_addr} connect_timeout={self.connect_timeout:g}s first_byte="
                        f"{self.first_byte_timeout:g}s hold={self.hold:g}s max_clients={self.max_clients}")
            srv.settimeout(1.0)
            threading.Thread(target=self._accept_loop, args=(srv, port, ordered), daemon=True).start()

    def stop(self):
        """Stop accepting. shutdown() wakes any thread blocked in accept(); the 1 s accept timeout is the backstop.
        Takes no logger lock (safe to call from anywhere, though the signal handler only sets a flag)."""
        self._stop.set()
        for srv in list(self._servers):
            try:
                srv.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        close_quietly(*self._servers)
        self._servers.clear()

    def wait(self, stop_requested=None):
        """Block until stop() or until stop_requested() is true. Polls; never blocks in a lock."""
        while not self._stop.is_set():
            if stop_requested is not None and stop_requested():
                return
            time.sleep(0.2)


# ---- probe
def client_hello(sni=PROBE_SNI):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.set_alpn_protocols(["h2"])
    inc, out = ssl.MemoryBIO(), ssl.MemoryBIO()
    obj = ctx.wrap_bio(inc, out, server_hostname=sni)
    try:
        obj.do_handshake()
    except ssl.SSLWantReadError:
        pass
    return out.read()


def probe(env=None):
    """One path check: at most ONE CONNECT per target (region1, then region2), stop at the first success.
    Exit 0 = up, 1 = down, 2 = probe error (callers treat 2 as 'unknown', never as 'down')."""
    env = os.environ if env is None else env
    try:
        proxy_addr = env.get("SAND_EGRESS_TUNNEL_PROXY_ADDR", DEFAULT_PROXY)
        targets = parse_targets(env)
        total = env_float(env, "CF_PROBE_TIMEOUT", 8.0)
        per = env_float(env, "CF_PROBE_ATTEMPT_TIMEOUT", 4.0)
        payload = env.get("CF_PROBE_PAYLOAD")
        hello = payload.encode().decode("unicode_escape").encode("latin-1") if payload else client_hello()
    except Exception as e:
        print(f"error {type(e).__name__}: {e}")
        return 2
    t0 = time.monotonic()
    deadline = t0 + total
    fails = []
    for target in targets:
        if time.monotonic() >= deadline - 0.1:
            break
        up = None
        try:
            att_deadline = min(time.monotonic() + per, deadline)
            up, rest = connect_via_proxy(proxy_addr, target, att_deadline)
            up.settimeout(max(0.01, att_deadline - time.monotonic()))
            up.sendall(hello)
            first = wait_first_byte(up, rest, att_deadline)
            close_quietly(up)
            print(f"up {target} {time.monotonic() - t0:.2f}s first_byte=0x{first[0]:02x}")
            return 0
        except AttemptError as e:
            fails.append(f"{target}:{e.kind}")
        except OSError:
            fails.append(f"{target}:early_eof")
        close_quietly(up)
    print(f"down {time.monotonic() - t0:.2f}s {' '.join(fails) or 'no attempt'}")
    return 1


# N6: every tunable is range-checked; a bad value falls back to the safe default with a log line (a forwarder
# that listens but forwards nothing, e.g. CF_FWD_HOLD=0, would black-hole the tunnel with no fallback).
RANGES = {
    # key: (default, lo, hi, kind)   lo <= value <= hi (hold is < 15: cloudflared abandons a dial at 15 s)
    "CF_FWD_CONNECT_TIMEOUT": (DEFAULT_CONNECT_TIMEOUT, 0.5, 14.0, float),
    "CF_FWD_FIRST_BYTE_TIMEOUT": (DEFAULT_FIRST_BYTE_TIMEOUT, 0.5, 14.0, float),
    "CF_FWD_HOLD": (DEFAULT_HOLD, 1.0, 14.5, float),
    "CF_FWD_PREFETCH": (DEFAULT_PREFETCH, 0.1, 14.0, float),
    "CF_FWD_MAX_CLIENTS": (DEFAULT_MAX_CLIENTS, 4, 1024, int),
    "CF_FWD_LOG_SUMMARY_SEC": (DEFAULT_SUMMARY_SEC, 1.0, 3600.0, float),
    "CF_FWD_LOG_MAX_BYTES": (DEFAULT_LOG_MAX, 256, 1024 * 1024 * 1024, int),
    "CF_FWD_LOG_KEEP": (DEFAULT_LOG_KEEP, 1, 20, int),
}


def checked_env(env, key, notes):
    default, lo, hi, kind = RANGES[key]
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return kind(default)
    try:
        val = kind(float(raw)) if kind is int and float(raw).is_integer() else kind(raw)
    except (TypeError, ValueError):
        notes.append(f"{key}={raw!r} is not a number; using default {default:g}")
        return kind(default)
    if not (lo <= val <= hi) or val != val:
        notes.append(f"{key}={raw!r} is outside {lo:g}..{hi:g}; using default {default:g}")
        return kind(default)
    return val


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "probe":
        return probe()
    env = os.environ
    notes = []
    vals = {k: checked_env(env, k, notes) for k in RANGES}
    logger = Logger(env.get("CF_FWD_LOG_FILE") or None, vals["CF_FWD_LOG_MAX_BYTES"], vals["CF_FWD_LOG_KEEP"])
    for n in notes:
        logger(f"config: {n}")
    fwd = EdgeForwarder(
        env.get("CF_FWD_LISTEN_HOST", DEFAULT_HOST), parse_ports(env),
        env.get("SAND_EGRESS_TUNNEL_PROXY_ADDR", DEFAULT_PROXY), parse_targets(env), logger=logger,
        connect_timeout=vals["CF_FWD_CONNECT_TIMEOUT"], first_byte_timeout=vals["CF_FWD_FIRST_BYTE_TIMEOUT"],
        hold=vals["CF_FWD_HOLD"], prefetch=vals["CF_FWD_PREFETCH"], max_clients=vals["CF_FWD_MAX_CLIENTS"],
        summary_every=vals["CF_FWD_LOG_SUMMARY_SEC"],
    )

    # N2: the handler does NO I/O and takes NO lock (the old one logged, i.e. took Logger._lock; a second SIGTERM
    # arriving while the first was inside that lock deadlocked the process with its ports still listening).
    got = []

    def _on_sig(signum, _frame):
        got.append(signum)

    signal.signal(signal.SIGTERM, _on_sig)
    signal.signal(signal.SIGINT, _on_sig)
    fwd.start()
    fwd.wait(lambda: bool(got))
    fwd.stop()
    # log after the listeners are closed, best effort: a blocked stdout must not keep the process alive
    t = threading.Thread(target=logger, args=(f"received signal {got[0] if got else '?'}; shut down",), daemon=True)
    t.start()
    t.join(2.0)
    return 0


if __name__ == "__main__":
    _rc = main()
    if len(sys.argv) > 1 and sys.argv[1] == "probe":
        sys.exit(_rc)
    os._exit(_rc)  # do not wait on daemon threads (or a stdout nobody drains) at interpreter shutdown
