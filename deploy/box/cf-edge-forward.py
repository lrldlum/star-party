#!/usr/bin/env python3
"""Cloudflare-tunnel edge forwarder for the box.

The box has no direct TCP egress to the argotunnel edge (DNS returns a fake 198.18.x
address), but the egress proxy at 127.0.0.1:8791 accepts HTTP CONNECT.  cloudflared is
started with `--edge 127.0.0.1:7844 --protocol http2`; this script accepts those TCP
connections and pipes each one through `CONNECT region1.v2.argotunnel.com:7844`.
Installed to /usr/local/bin/cf-edge-forward.py by deploy/box/restore.sh.
"""
import os, socket, sys, threading, time

LISTEN = (os.environ.get("CF_FWD_LISTEN_HOST", "127.0.0.1"), int(os.environ.get("CF_FWD_LISTEN_PORT", "7844")))
PROXY = os.environ.get("SAND_EGRESS_TUNNEL_PROXY_ADDR", "127.0.0.1:8791")
TARGETS = os.environ.get("CF_FWD_TARGETS", "region1.v2.argotunnel.com:7844,region2.v2.argotunnel.com:7844").split(",")


def log(msg):
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg, flush=True)


def open_upstream():
    ph, pp = PROXY.rsplit(":", 1)
    last = None
    for target in TARGETS:
        try:
            s = socket.create_connection((ph, int(pp)), timeout=15)
            s.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
            head, _, rest = buf.partition(b"\r\n\r\n")
            if b" 200" not in head.split(b"\r\n", 1)[0]:
                s.close()
                last = f"proxy CONNECT {target} failed: {head[:200]!r}"
                continue
            s.settimeout(None)
            return s, rest
        except OSError as e:
            last = f"proxy CONNECT {target} error: {e}"
    raise OSError(last)


def pipe(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def handle(client):
    try:
        up, rest = open_upstream()
    except OSError as e:
        log(f"forward error: {e}")
        client.close()
        return
    if rest:
        client.sendall(rest)
    threading.Thread(target=pipe, args=(client, up), daemon=True).start()
    pipe(up, client)
    client.close(); up.close()


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(LISTEN)
    srv.listen(64)
    log(f"listening on {LISTEN[0]}:{LISTEN[1]} -> CONNECT {TARGETS[0]} via {PROXY}")
    while True:
        c, _ = srv.accept()
        c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        threading.Thread(target=handle, args=(c,), daemon=True).start()


if __name__ == "__main__":
    sys.exit(main())
