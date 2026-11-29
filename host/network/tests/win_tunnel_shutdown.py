"""Windows proof that killing the host leaves no cloudflared.exe.

Run on windows-latest (workflow_dispatch or a v*/host-alpha-* tag). Locally,
the pure helpers are what the unit test exercises. ``taskkill /F`` is not
``/T``: cloudflared is in its own process group, so only the job object
(KILL_ON_JOB_CLOSE) or the console-close handler can take it down.
"""

from __future__ import annotations

import os
import sys
import textwrap
from pathlib import Path

IMAGE = "cloudflared.exe"


def taskkill_force(pid: int) -> list[str]:
    """Kill one process. No ``/T``: the tree is the job's job."""
    return ["taskkill", "/F", "/PID", str(int(pid))]


def cloudflared_rows(rows: list[dict]) -> list[dict]:
    return [row for row in rows if str(row.get("name", "")).lower() == IMAGE.lower()]


def assert_no_cloudflared(rows: list[dict]) -> None:
    left = cloudflared_rows(rows)
    if left:
        pids = ", ".join(str(row.get("pid")) for row in left)
        raise SystemExit(f"{IMAGE} still running: {pids}")


def _csc() -> Path | None:
    candidates = [
        Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
        Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"),
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


_FAKE_CS = textwrap.dedent(
    """
    using System;
    using System.IO;
    using System.Threading;
    class Program {
        static int Main(string[] args) {
            string pidFile = Environment.GetEnvironmentVariable("STARPARTY_TEST_PIDS");
            if (!string.IsNullOrEmpty(pidFile)) {
                File.WriteAllText(pidFile, ProcessId());
            }
            Console.Error.WriteLine("https://shutdown-test.trycloudflare.com");
            Console.Error.Flush();
            DateTime end = DateTime.UtcNow.AddSeconds(120);
            while (DateTime.UtcNow < end) Thread.Sleep(200);
            return 0;
        }
        static string ProcessId() {
            return System.Diagnostics.Process.GetCurrentProcess().Id.ToString();
        }
    }
    """
)


def write_fake_cloudflared(root: Path) -> Path:
    """Compile a one-process cloudflared.exe that prints a URL and then waits."""
    import subprocess

    compiler = _csc()
    if compiler is None:
        raise SystemExit("csc.exe is not on this machine; cannot build the fake cloudflared.exe")
    source = root / "fake-cloudflared.cs"
    source.write_text(_FAKE_CS, encoding="utf-8")
    binary = root / "bin" / IMAGE
    binary.parent.mkdir(parents=True, exist_ok=True)
    compiled = subprocess.run(
        [str(compiler), "/nologo", "/t:exe", f"/out:{binary}", str(source)],
        check=False,
        capture_output=True,
        text=True,
    )
    if compiled.returncode != 0 or not binary.is_file():
        sys.stderr.write(compiled.stdout)
        sys.stderr.write(compiled.stderr)
        raise SystemExit("the fake cloudflared.exe did not compile")
    return binary


def _free_port() -> int:
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
    finally:
        sock.close()
    from host.network.ports import DEFAULT_PORT

    if port == DEFAULT_PORT:
        return _free_port()
    return port


def _run_once(root: Path, *, close_console: bool) -> None:
    import json
    import subprocess
    import time
    import urllib.request

    port = _free_port()
    env = os.environ.copy()
    env["STARPARTY_HOME"] = str(root)
    env["STARPARTY_APP"] = str(root)
    env["STARPARTY_PORT"] = str(port)
    env["STARPARTY_PLATFORM"] = "windows"
    env["STARPARTY_TEST_PIDS"] = str(root / "pids.txt")
    env.pop("HOST_STUBS", None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "host.core.run", "--root", str(root), "--no-browser"],
        env=env,
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
    )
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/host/api/health", timeout=2) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.2)
        else:
            raise SystemExit("host did not open its port")
        secret = json.loads((root / "secrets.json").read_text(encoding="utf-8"))["host_key"]
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/host/api/session",
            data=json.dumps({"key": secret}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(request, timeout=5):
            pass
        tunnel = urllib.request.Request(
            f"http://127.0.0.1:{port}/host/api/network/tunnel",
            data=json.dumps({"enabled": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(tunnel, timeout=5):
            pass
        pid_path = root / "pids.txt"
        end = time.monotonic() + 20
        while time.monotonic() < end and not pid_path.is_file():
            time.sleep(0.1)
        if not pid_path.is_file():
            raise SystemExit("fake cloudflared did not start")
        if close_console and not _close_console(proc.pid):
            # The console could not be signalled. taskkill /F is the other shutdown path.
            subprocess.run(taskkill_force(proc.pid), check=False)
        elif not close_console:
            subprocess.run(taskkill_force(proc.pid), check=False)
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            subprocess.run(taskkill_force(proc.pid), check=False)
            proc.wait(timeout=10)
        time.sleep(1.0)
        assert_no_cloudflared(_tasklist())
    finally:
        if proc.poll() is None:
            subprocess.run(taskkill_force(proc.pid), check=False)


def _close_console(pid: int) -> bool:
    """Send CTRL_BREAK to the host console. CTRL_CLOSE_EVENT cannot be generated."""
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.FreeConsole.argtypes = []
    kernel.FreeConsole.restype = ctypes.c_int
    kernel.AttachConsole.argtypes = [ctypes.c_uint]
    kernel.AttachConsole.restype = ctypes.c_int
    kernel.SetConsoleCtrlHandler.argtypes = [ctypes.c_void_p, ctypes.c_int]
    kernel.SetConsoleCtrlHandler.restype = ctypes.c_int
    kernel.GenerateConsoleCtrlEvent.argtypes = [ctypes.c_uint, ctypes.c_uint]
    kernel.GenerateConsoleCtrlEvent.restype = ctypes.c_int
    attach_parent = ctypes.c_uint(0xFFFFFFFF)
    if not kernel.FreeConsole():
        return False
    if not kernel.AttachConsole(ctypes.c_uint(pid)):
        kernel.AttachConsole(attach_parent)
        return False
    # Ignore the break in this process, then signal the attached console.
    kernel.SetConsoleCtrlHandler(None, 1)
    sent = bool(kernel.GenerateConsoleCtrlEvent(1, 0))
    kernel.SetConsoleCtrlHandler(None, 0)
    kernel.FreeConsole()
    kernel.AttachConsole(attach_parent)
    return sent


def _tasklist() -> list[dict]:
    import csv
    import subprocess

    completed = subprocess.run(
        ["tasklist", "/FO", "CSV", "/NH"],
        check=False,
        capture_output=True,
        text=True,
    )
    rows = []
    for record in csv.reader(completed.stdout.splitlines()):
        if len(record) < 2:
            continue
        name, pid_text = record[0], record[1]
        try:
            pid = int(pid_text)
        except ValueError:
            continue
        rows.append({"name": name, "pid": pid})
    return rows


def main() -> int:
    if sys.platform != "win32":
        sys.stderr.write("win_tunnel_shutdown.py runs on Windows.\n")
        return 2
    import tempfile

    root = Path(tempfile.mkdtemp(prefix="starparty-win-tunnel-"))
    write_fake_cloudflared(root)
    _run_once(root, close_console=False)
    _run_once(root, close_console=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
