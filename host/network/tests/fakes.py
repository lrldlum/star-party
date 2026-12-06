"""In-memory platform and a fake cloudflared script for tunnel tests."""

from __future__ import annotations

import stat
from dataclasses import dataclass
from pathlib import Path

FAKE_CLOUDFLARED = r'''#!/usr/bin/env python3
"""Stand-in for cloudflared. Behaviour is selected with FAKE_MODE."""
import json
import os
import pathlib
import socket
import sys
import time

mode = os.environ.get("FAKE_MODE", "url")
argv_path = os.environ.get("FAKE_ARGV")
if argv_path:
    with open(argv_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(sys.argv) + "\n")

url = os.environ.get("FAKE_URL", "https://alpha-beta.trycloudflare.com")
url2 = os.environ.get("FAKE_URL2", "https://second-run.trycloudflare.com")
noise = os.environ.get("FAKE_NOISE", "SECRET-DO-NOT-LOG")


def hold() -> None:
    # A failed test used to leave this process running. Die even if nobody kills it.
    deadline = time.monotonic() + float(os.environ.get("STARPARTY_FAKE_CLOUDFLARED_TIMEOUT", "120"))
    while time.monotonic() < deadline:
        time.sleep(0.2)


if mode == "url":
    sys.stdout.write(noise + "\n")
    sys.stdout.flush()
    sys.stderr.write(url + "\n")
    sys.stderr.flush()
    hold()
elif mode == "stdout-url":
    sys.stdout.write("noise " + url + "\n")
    sys.stdout.flush()
    hold()
elif mode == "delay":
    time.sleep(float(os.environ.get("FAKE_DELAY", "0.5")))
    marker = os.environ.get("FAKE_READY")
    if marker:
        pathlib.Path(marker).write_text("ready", encoding="utf-8")
    print(url, flush=True)
    hold()
elif mode == "silent":
    hold()
elif mode == "exit":
    sys.exit(3)
elif mode == "restart":
    state = pathlib.Path(os.environ["FAKE_STATE"])
    count = int(state.read_text(encoding="utf-8")) if state.exists() else 0
    state.write_text(str(count + 1), encoding="utf-8")
    if count == 0:
        sys.exit(3)
    print(url2, flush=True)
    hold()
elif mode == "tree":
    port_file = pathlib.Path(os.environ["FAKE_PORT_FILE"])
    pid = os.fork()
    if pid == 0:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        port = sock.getsockname()[1]
        port_file.write_text(f"{os.getpid()} {port}", encoding="utf-8")
        try:
            hold()
        finally:
            sock.close()
        os._exit(0)
    print(url, flush=True)
    hold()
else:
    sys.stderr.write("unknown FAKE_MODE\n")
    sys.exit(2)
'''


@dataclass
class Lan:
    ip: str
    iface: str
    netmask: str = "255.255.255.0"
    is_private: bool = True


class FakePlatform:
    """Enough of Platform for the network package. Records forbidden calls."""

    def __init__(
        self, addresses: list[Lan] | None = None, cloudflared: Path | None = None
    ) -> None:
        self.addresses = list(addresses or [])
        self.cloudflared = cloudflared
        self.hint_ports: list[int] = []
        self.downloads = 0

    def lan_addresses(self) -> list[Lan]:
        return list(self.addresses)

    def cloudflared_path(self) -> Path | None:
        return self.cloudflared

    def cloudflared_download(self) -> None:
        self.downloads += 1
        raise AssertionError("runtime must not download cloudflared")

    def firewall_hint(self, port: int) -> str:
        self.hint_ports.append(port)
        return f"Allow Star Party Host on private networks (port {port})."

    def local_network_hint(self) -> None:
        return None


def write_fake_cloudflared(directory: Path) -> Path:
    path = directory / "cloudflared"
    path.write_text(FAKE_CLOUDFLARED, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return path


def free_port() -> int:
    """An unused localhost port. Never the default host port."""
    import socket

    from host.network.ports import DEFAULT_PORT

    for _ in range(8):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", 0))
            port = int(sock.getsockname()[1])
        finally:
            sock.close()
        if port != DEFAULT_PORT:
            return port
    raise RuntimeError("could not allocate a free port")
