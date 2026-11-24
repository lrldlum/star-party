#!/usr/bin/env python3
"""Multi-port Cloudflare-tunnel edge forwarder for the box.

The box has no direct TCP egress to the argotunnel edge (DNS returns a fake 198.18.x
address), but the egress proxy at 127.0.0.1:8791 accepts HTTP CONNECT.

By default this script listens on four local ports (7844, 7845, 7846, 7847) and
alternates their primary upstream Cloudflare edge region across region1 and region2
(with automatic fallback to the other region if CONNECT fails).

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
import signal
import socket
import sys
import threading
import time

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORTS = "7844,7845,7846,7847"
DEFAULT_PROXY = "127.0.0.1:8791"
DEFAULT_TARGETS = "region1.v2.argotunnel.com:7844,region2.v2.argotunnel.com:7844"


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


def targets_for_index(targets, idx):
    """Rotate target list so successive ports alternate primary Cloudflare regions."""
    if not targets:
        return []
    shift = idx % len(targets)
    return list(targets[shift:]) + list(targets[:shift])


def configure_socket(sock):
    """Enable low-latency writes and fast Linux TCP keepalive probes."""
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if hasattr(socket, "TCP_KEEPIDLE"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 30)
        if hasattr(socket, "TCP_KEEPINTVL"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 10)
        if hasattr(socket, "TCP_KEEPCNT"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)
    except OSError:
        pass


def log(msg):
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg, flush=True)


def open_upstream(proxy_addr, targets, timeout=15):
    ph, pp = proxy_addr.rsplit(":", 1)
    last = None
    for target in targets:
        try:
            s = socket.create_connection((ph, int(pp)), timeout=timeout)
            configure_socket(s)
            s.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
            head, _, rest = buf.partition(b"\r\n\r\n")
            first_line = head.split(b"\r\n", 1)[0]
            if b" 200" not in first_line:
                s.close()
                last = f"proxy CONNECT {target} failed: {head[:200]!r}"
                continue
            s.settimeout(None)
            return s, rest, target
        except OSError as e:
            last = f"proxy CONNECT {target} error: {e}"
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
    def __init__(self, host, ports, proxy_addr, targets, logger=log):
        self.host = host
        self.ports = list(ports)
        self.proxy_addr = proxy_addr
        self.targets = list(targets)
        self.logger = logger
        self._stop = threading.Event()
        self._servers = []
        self._threads = []

    def _handle(self, client, port, ordered_targets):
        configure_socket(client)
        try:
            up, rest, chosen = open_upstream(self.proxy_addr, ordered_targets)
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
                f"listening on {self.host}:{port} -> CONNECT {ordered[0]} (fallback {','.join(ordered[1:]) or 'none'}) via {self.proxy_addr}"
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
    fwd = EdgeForwarder(host, ports, proxy_addr, targets)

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
