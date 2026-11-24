#!/usr/bin/env python3
"""Multi-port Cloudflare-tunnel edge forwarder for the box.

The box has no direct TCP egress to the argotunnel edge (DNS returns a fake 198.18.x
address), but the egress proxy at 127.0.0.1:8791 accepts HTTP CONNECT.

By default this script listens on four local ports (7844, 7845, 7846, 7847) and
alternates their primary upstream Cloudflare edge region across region1 and region2
(with automatic fallback to the other region if CONNECT fails).

P2-2b: a single CONNECT attempt is not enough. When the box egress client drops,
CONNECT to both regions EOFs or hangs for about 90–100 s (see plans/P22B_EDGE_DROPS.md).
This forwarder therefore:
  - uses a short CONNECT timeout (default 3 s, CF_FWD_CONNECT_TIMEOUT)
  - races or sequences both regions on each attempt
  - retries with backoff for CF_FWD_RETRY_BUDGET seconds (default 90) while
    holding the accepted client socket, so cloudflared does not see an immediate
    EOF and enter a 16–32 s reconnect backoff
  - logs every failed target, not only the last one

cloudflared is started with one --edge 127.0.0.1:<port> per port and --protocol http2:
- On a quick tunnel (trycloudflare.com), cloudflared forces ha-connections=1, but
  having four distinct --edge endpoints prevents exhausting the single-edge pool
  ("there are no free edge addresses left to resolve to") and cuts reconnects from
  1-6 minute backoffs down to ~1-2 s across both regions.
- On a named Cloudflare Tunnel, the same four ports support ha-connections=4 for
  four simultaneous active connections across region1 and region2.

Port 7844 stays first so single-port callers (e.g. deploy/ota/ota-publish.sh) keep
working unchanged. Set CF_FWD_LISTEN_PORT (with CF_FWD_PORTS unset) for single-port mode.
Installed to /usr/local/bin/cf-edge-forward.py by deploy/box/restore.sh / supervisor.sh.
"""
import os
import select
import signal
import socket
import sys
import threading
import time

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORTS = "7844,7845,7846,7847"
DEFAULT_PROXY = "127.0.0.1:8791"
DEFAULT_TARGETS = "region1.v2.argotunnel.com:7844,region2.v2.argotunnel.com:7844"
DEFAULT_CONNECT_TIMEOUT = 3.0
DEFAULT_RETRY_BUDGET = 90.0
DEFAULT_BACKOFF_START = 0.2
DEFAULT_BACKOFF_CAP = 3.0


def parse_ports(env=None):
    env = os.environ if env is None else env
    raw = env.get("CF_FWD_PORTS")
    if raw is None and "CF_FWD_LISTEN_PORT" in env:
        raw = env["CF_FWD_LISTEN_PORT"]
    if not raw:
        raw = DEFAULT_PORTS
    ports = []
    seen = set()
    for part in raw.replace(" ", ",").split(","):
        part = part.strip()
        if not part:
            continue
        p = int(part)
        if not (1 <= p <= 65535):
            raise ValueError(f"invalid port: {p}")
        if p not in seen:
            seen.add(p)
            ports.append(p)
    if not ports:
        raise ValueError("no listen ports configured")
    return ports


def parse_targets(env=None):
    env = os.environ if env is None else env
    raw = env.get("CF_FWD_TARGETS", DEFAULT_TARGETS)
    targets = [t.strip() for t in raw.split(",") if t.strip()]
    if not targets:
        raise ValueError("no upstream targets configured")
    return targets


def parse_float(env, key, default):
    env = os.environ if env is None else env
    raw = env.get(key)
    if raw is None or raw == "":
        return float(default)
    return float(raw)


def parse_bool(env, key, default=True):
    env = os.environ if env is None else env
    raw = env.get(key)
    if raw is None or raw == "":
        return bool(default)
    return raw.strip().lower() in ("1", "true", "yes", "on")


def targets_for_index(targets, idx):
    """Rotate target list so successive ports alternate primary Cloudflare regions."""
    if not targets:
        return []
    shift = idx % len(targets)
    return list(targets[shift:]) + list(targets[:shift])


def configure_socket(sock, keepalive_idle=10):
    """Enable low-latency writes and fast Linux TCP keepalive probes.

    P2-2b: default idle 10 s (was 30) so a silently dead egress path is noticed
    before cloudflared has backed off for tens of seconds. Probe interval 5 s,
    count 3: dead-peer detection in about 25 s.
    """
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if hasattr(socket, "TCP_KEEPIDLE"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, int(keepalive_idle))
        if hasattr(socket, "TCP_KEEPINTVL"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 5)
        if hasattr(socket, "TCP_KEEPCNT"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)
    except OSError:
        pass


def log(msg):
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg, flush=True)


def _connect_one(proxy_addr, target, timeout):
    """One HTTP CONNECT through the egress proxy. Returns (sock, prelude) or raises OSError."""
    ph, pp = proxy_addr.rsplit(":", 1)
    s = socket.create_connection((ph, int(pp)), timeout=timeout)
    try:
        configure_socket(s)
        s.settimeout(timeout)
        s.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
            if len(buf) > 65536:
                break
        head, _, rest = buf.partition(b"\r\n\r\n")
        first_line = head.split(b"\r\n", 1)[0]
        if b" 200" not in first_line:
            raise OSError(f"proxy CONNECT {target} failed: {head[:200]!r}")
        s.settimeout(None)
        return s, rest
    except Exception:
        try:
            s.close()
        except OSError:
            pass
        raise


def open_upstream_once(proxy_addr, targets, timeout=DEFAULT_CONNECT_TIMEOUT, race=True, logger=None):
    """Try every target once. If race is true, fire them in parallel and keep the first 200."""
    targets = list(targets)
    if not targets:
        raise OSError("no upstream targets")
    if not race or len(targets) == 1:
        last = None
        for target in targets:
            try:
                s, rest = _connect_one(proxy_addr, target, timeout)
                return s, rest, target
            except OSError as e:
                last = str(e)
                if logger:
                    logger(f"CONNECT {target} failed: {e}")
        raise OSError(last or "no upstream targets")

    winner = []
    errors = []
    stop = threading.Event()
    lock = threading.Lock()

    def _run(target):
        try:
            s, rest = _connect_one(proxy_addr, target, timeout)
        except OSError as e:
            with lock:
                errors.append(f"{target}: {e}")
            if logger:
                logger(f"CONNECT {target} failed: {e}")
            return
        with lock:
            if stop.is_set() or winner:
                try:
                    s.close()
                except OSError:
                    pass
                return
            winner.append((s, rest, target))
            stop.set()

    threads = [threading.Thread(target=_run, args=(t,), daemon=True) for t in targets]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=timeout + 1)
    if winner:
        return winner[0]
    raise OSError("; ".join(errors) or "no upstream targets")


def client_is_gone(sock):
    """True if the accepted client has hung up while we retry CONNECT."""
    try:
        ready, _, _ = select.select([sock], [], [], 0)
        if not ready:
            return False
        data = sock.recv(1, socket.MSG_PEEK)
        return not data
    except OSError:
        return True


def backoff_sequence(budget, start=DEFAULT_BACKOFF_START, cap=DEFAULT_BACKOFF_CAP):
    """Yield sleep seconds until the retry budget (not including CONNECT time) is used."""
    delay = start
    used = 0.0
    while used < budget:
        step = min(delay, cap, budget - used)
        if step <= 0:
            break
        yield step
        used += step
        delay = min(delay * 2, cap)


def open_upstream(
    proxy_addr,
    targets,
    timeout=DEFAULT_CONNECT_TIMEOUT,
    retry_budget=DEFAULT_RETRY_BUDGET,
    race=True,
    client=None,
    logger=None,
    sleeper=time.sleep,
    clock=time.monotonic,
):
    """CONNECT with short timeout, region failover, and retries for retry_budget seconds.

    retry_budget=0 preserves the original one-shot behaviour (used by tests to
    measure pre-fix recovery). The accepted client, if given, is checked between
    attempts so we stop if cloudflared has gone away.
    """
    started = clock()
    last = None
    attempt = 0
    delays = [0.0]
    if retry_budget and retry_budget > 0:
        delays.extend(backoff_sequence(retry_budget))
    for delay in delays:
        if delay:
            sleeper(delay)
        if client is not None and client_is_gone(client):
            raise OSError("client closed during CONNECT retry")
        attempt += 1
        try:
            s, rest, chosen = open_upstream_once(
                proxy_addr, targets, timeout=timeout, race=race, logger=logger
            )
            elapsed = clock() - started
            if logger and attempt > 1:
                logger(f"upstream ready after {elapsed:.1f}s attempts={attempt} target={chosen}")
            return s, rest, chosen
        except OSError as e:
            last = str(e)
            elapsed = clock() - started
            if logger:
                logger(f"CONNECT attempt {attempt} failed after {elapsed:.1f}s: {e}")
            remaining = (retry_budget or 0) - elapsed
            if remaining <= 0:
                break
    raise OSError(last or "no upstream targets")


def pipe(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass
    except OSError:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class EdgeForwarder:
    def __init__(
        self,
        host,
        ports,
        proxy_addr,
        targets,
        logger=log,
        connect_timeout=DEFAULT_CONNECT_TIMEOUT,
        retry_budget=DEFAULT_RETRY_BUDGET,
        race=True,
    ):
        self.host = host
        self.ports = list(ports)
        self.proxy_addr = proxy_addr
        self.targets = list(targets)
        self.logger = logger
        self.connect_timeout = connect_timeout
        self.retry_budget = retry_budget
        self.race = race
        self._stop = threading.Event()
        self._servers = []
        self._threads = []

    def _handle(self, client, port, ordered_targets):
        configure_socket(client)
        try:
            up, rest, chosen = open_upstream(
                self.proxy_addr,
                ordered_targets,
                timeout=self.connect_timeout,
                retry_budget=self.retry_budget,
                race=self.race,
                client=client,
                logger=lambda m: self.logger(f"port {port} {m}"),
            )
        except OSError as e:
            self.logger(f"port {port} forward error: {e}")
            client.close()
            return
        if rest:
            try:
                client.sendall(rest)
            except OSError:
                client.close()
                up.close()
                return
        t = threading.Thread(target=pipe, args=(client, up), daemon=True)
        t.start()
        pipe(up, client)
        t.join(timeout=5)
        try:
            client.close()
        except OSError:
            pass
        try:
            up.close()
        except OSError:
            pass

    def _accept_loop(self, srv, port, ordered_targets):
        while not self._stop.is_set():
            try:
                c, _ = srv.accept()
            except OSError:
                if self._stop.is_set():
                    break
                continue
            threading.Thread(
                target=self._handle,
                args=(c, port, ordered_targets),
                daemon=True,
            ).start()

    def start(self):
        bound = []
        try:
            for idx, port in enumerate(self.ports):
                srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind((self.host, port))
                srv.listen(64)
                ordered = targets_for_index(self.targets, idx)
                bound.append((srv, port, ordered))
        except Exception:
            for srv, _, _ in bound:
                try:
                    srv.close()
                except OSError:
                    pass
            raise

        for srv, port, ordered in bound:
            self._servers.append(srv)
            self.logger(
                f"listening on {self.host}:{port} -> CONNECT {ordered[0]} (fallback {','.join(ordered[1:]) or 'none'}) via {self.proxy_addr} timeout={self.connect_timeout}s retry_budget={self.retry_budget}s race={self.race}"
            )
            t = threading.Thread(target=self._accept_loop, args=(srv, port, ordered), daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self):
        self._stop.set()
        for srv in self._servers:
            try:
                srv.close()
            except OSError:
                pass
        self._servers.clear()

    def wait(self):
        while not self._stop.is_set():
            self._stop.wait(1.0)


def main():
    host = os.environ.get("CF_FWD_LISTEN_HOST", DEFAULT_HOST)
    ports = parse_ports()
    proxy_addr = os.environ.get("SAND_EGRESS_TUNNEL_PROXY_ADDR", DEFAULT_PROXY)
    targets = parse_targets()
    timeout = parse_float(None, "CF_FWD_CONNECT_TIMEOUT", DEFAULT_CONNECT_TIMEOUT)
    budget = parse_float(None, "CF_FWD_RETRY_BUDGET", DEFAULT_RETRY_BUDGET)
    race = parse_bool(None, "CF_FWD_RACE", True)
    fwd = EdgeForwarder(
        host,
        ports,
        proxy_addr,
        targets,
        connect_timeout=timeout,
        retry_budget=budget,
        race=race,
    )

    def _on_sig(signum, _frame):
        log(f"received signal {signum}; shutting down")
        fwd.stop()

    signal.signal(signal.SIGTERM, _on_sig)
    signal.signal(signal.SIGINT, _on_sig)
    fwd.start()
    fwd.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
