"""Evicting connections at a 256 fd limit must not answer 500.

QA 6375a09: churn produced one 500 when the file table was exhausted. EMFILE,
ENFILE and a sqlite open failure during that churn are 503 with Retry-After.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


_CHILD = r"""
import errno
import os
import resource
import socket
import threading
import time

soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
resource.setrlimit(resource.RLIMIT_NOFILE, (256, hard))
assert resource.getrlimit(resource.RLIMIT_NOFILE)[0] == 256

os.environ["STARPARTY_CONN_GLOBAL"] = "48"
os.environ["STARPARTY_TUNNEL_CONN_CAP"] = "24"
os.environ["STARPARTY_HEADER_IDLE_S"] = "3"
os.environ["STARPARTY_BODY_IDLE_S"] = "3"
os.environ["STARPARTY_BODY_MIN_BYTES"] = "0"
os.environ["STARPARTY_BODY_SLOT_AFTER_S"] = "0.05"

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from host.core.http_limits import HeaderWatchProtocol, reset_connection_caps
from host.core.upload_guard import UploadCap, _fd_or_sqlite, reset_body_slots

api = FastAPI()

@api.exception_handler(OSError)
async def capacity(_request, exc):
    if _fd_or_sqlite(exc):
        return JSONResponse({"detail": "The host is busy. Retrying."}, status_code=503, headers={"Retry-After": "2"})
    raise exc

@api.post("/api/diag/events")
async def diag(request: Request):
    await request.body()
    # Opening one more file while the table is tight is the eviction-churn failure.
    handle = open("/dev/null", "rb")
    handle.close()
    return {"ok": True}

reset_body_slots()
reset_connection_caps()
app = UploadCap(api, cap_bytes=1024 * 1024)
sock = socket.socket()
sock.bind(("127.0.0.1", 0))
port = sock.getsockname()[1]
server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False, http=HeaderWatchProtocol))
thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
thread.start()
deadline = time.time() + 5
while time.time() < deadline and not server.started:
    time.sleep(0.02)

held_files = []
try:
    while True:
        try:
            held_files.append(open("/dev/null", "rb"))
        except OSError:
            break
        if len(held_files) > 400:
            break
    # Leave a handful of descriptors so the listener can still accept.
    for _ in range(20):
        if not held_files:
            break
        held_files.pop().close()

    codes = []
    clients = []

    def one(index: int) -> None:
        client = socket.create_connection(("127.0.0.1", port), timeout=2)
        clients.append(client)
        body = b'{"events":[]}'
        try:
            client.sendall(
                b"POST /api/diag/events HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                + body
            )
            client.settimeout(2)
            data = b""
            try:
                while True:
                    piece = client.recv(4096)
                    if not piece:
                        break
                    data += piece
            except OSError:
                pass
            if data.startswith(b"HTTP/1.1 "):
                code = int(data.split(b" ", 2)[1])
                codes.append(code)
                if code == 500 and "SAMPLE" not in globals():
                    globals()["SAMPLE"] = data[:180]
                    print("SAMPLE", data[:180])
            else:
                codes.append(0)
        except OSError:
            codes.append(0)
        finally:
            try:
                client.close()
            except OSError:
                pass

    workers = [threading.Thread(target=one, args=(index,)) for index in range(40)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=8)
    print("CODES", ",".join(str(code) for code in codes))
    if any(code == 500 for code in codes):
        raise SystemExit("saw 500")
    if not any(code in {200, 503} for code in codes):
        raise SystemExit("no answer")
finally:
    for handle in held_files:
        try:
            handle.close()
        except OSError:
            pass
    server.should_exit = True
    thread.join(timeout=3)
"""


def test_a_missing_temp_dir_under_fd_pressure_is_a_retry():
    from host.core.upload_guard import _fd_or_sqlite

    exc = FileNotFoundError(2, "No usable temporary directory found in ['/tmp']")
    assert _fd_or_sqlite(exc)


def test_eviction_churn_at_256_never_answers_500():
    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(root), str(root / "backend")])
    proc = subprocess.run(
        [sys.executable, "-c", _CHILD],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        timeout=40,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "500" not in proc.stdout.split("CODES", 1)[-1].split("\n", 1)[0].split(",")
