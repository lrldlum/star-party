"""cloudflared quick-tunnel process manager.

The command is ``cloudflared tunnel --no-autoupdate --url http://127.0.0.1:<origin>
--metrics 127.0.0.1:<metrics>``. ``port`` is the origin ``NetworkManager``
keeps in memory (a ``tunnel.origin_port`` pin, or an ephemeral loopback
port). It is not written to config.json and it is not the host's public
port. There is no named tunnel, no credentials file,
and no download. The only line this module logs is the public trycloudflare URL.

Unexpected exits restart with backoff 2, 4, 8, ... seconds, capped at 60.
``stop_tunnel`` kills the process group: SIGTERM then SIGKILL on POSIX,
CTRL_BREAK_EVENT then terminate on Windows.
"""

from __future__ import annotations

import atexit
import logging
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Mapping
from pathlib import Path

from host.network.clock import RealClock
from host.network.ports import (
    PortInUseError,
    ephemeral_port,
    probe_bind,
    resolve_metrics_port,
)

_LOG = logging.getLogger("host.network")
_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
_MISSING = "cloudflared is not installed. Run setup again."
_TIMEOUT = "The tunnel did not start. Check the internet connection."
_SPAWN = "The tunnel did not start. cloudflared could not be started."
DEFAULT_STARTUP_TIMEOUT_S = 30.0


def backoff_seconds(restarts: int) -> float:
    """Delay before restart number ``restarts`` (1-based). Caps at 60."""
    if restarts < 1:
        return 0.0
    return min(60.0, float(2**restarts))


class TunnelSupervisor:
    """Runs one quick tunnel. ``start`` is non-blocking. ``stop`` leaves no child."""

    def __init__(
        self,
        *,
        port: int,
        config: Mapping[str, object],
        cloudflared_path,
        clock: RealClock | None = None,
        startup_timeout_s: float = DEFAULT_STARTUP_TIMEOUT_S,
    ) -> None:
        self._port = port
        self._config = config
        self._cloudflared_path = cloudflared_path
        self._clock = clock if clock is not None else RealClock()
        self._startup_timeout_s = startup_timeout_s
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._state = "off"
        self._url: str | None = None
        self._error: str | None = None
        self._restarts = 0
        self._restart_marks: list[float] = []
        self._storm = False
        self._backoffs: list[float] = []
        self._metrics_port: int | None = None
        self._proc: subprocess.Popen[bytes] | None = None
        self._thread: threading.Thread | None = None
        self._queue: queue.Queue[str] = queue.Queue()
        self._pumps: list[threading.Thread] = []

    def use_port(self, port: int) -> None:
        """Aim cloudflared at the origin port the manager is serving."""
        self._port = int(port)

    def start(self) -> None:
        """Begin starting the tunnel. Returns after the state is ``starting`` or ``error``."""
        with self._lock:
            if (
                self._thread is not None
                and self._thread.is_alive()
                and self._state
                in {
                    "starting",
                    "up",
                }
            ):
                return
        if self._thread is not None and self._thread.is_alive():
            self.stop()
        path = self._cloudflared_path()
        with self._lock:
            self._stop.clear()
            self._storm = False
            self._restart_marks = []
            self._url = None
            self._error = None
            if path is None:
                self._state = "error"
                self._error = _MISSING
                return
            self._state = "starting"
        metrics = self._choose_metrics_port()
        if metrics is None:
            return
        with self._lock:
            if self._stop.is_set():
                self._state = "off"
                return
            self._metrics_port = metrics
            self._thread = threading.Thread(
                target=self._supervise,
                name="host.network.tunnel",
                args=(path, metrics),
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        """Kill the tunnel process tree and join the supervisor."""
        thread = None
        with self._lock:
            self._stop.set()
            proc = self._proc
            thread = self._thread
            self._state = "off"
            self._url = None
            self._error = None
        if proc is not None:
            _terminate_process_tree(proc)
        _stop_watchers(proc)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=8)
        self._join_pumps()
        with self._lock:
            self._proc = None

    def snapshot(self) -> tuple[str, str | None, str | None, int]:
        with self._lock:
            return self._state, self._url, self._error, self._restarts

    @property
    def metrics_port(self) -> int | None:
        with self._lock:
            return self._metrics_port

    @property
    def backoffs(self) -> list[float]:
        with self._lock:
            return list(self._backoffs)

    @property
    def pid(self) -> int | None:
        with self._lock:
            proc = self._proc
        if proc is None or proc.poll() is not None:
            return None
        return proc.pid

    def _choose_metrics_port(self) -> int | None:
        pinned = resolve_metrics_port(self._config)
        if pinned is not None:
            if pinned == self._port:
                self._set_error(
                    "The metrics port must be different from the host port."
                )
                return None
            try:
                probe_bind("127.0.0.1", pinned, timeout_s=5.0)
            except (PortInUseError, OSError):
                self._set_error(f"Metrics port {pinned} is in use.")
                return None
            return pinned
        for _ in range(8):
            candidate = ephemeral_port()
            if candidate != self._port:
                return candidate
        self._set_error("The tunnel did not start. No free metrics port was available.")
        return None

    def _set_error(self, message: str) -> None:
        with self._lock:
            if self._stop.is_set():
                return
            self._state = "error"
            self._error = message
            self._url = None

    def _supervise(self, path: Path, metrics: int) -> None:
        while not self._stop.is_set():
            outcome = self._run_once(path, metrics)
            if outcome in {"stopped", "timeout", "spawn-error"}:
                return
            if outcome == "exit":
                if self._stop.is_set():
                    return
                delay = self._note_restart()
                self._clock.sleep(delay, cancel=self._stop)
                if self._storm:
                    return
                continue
            return

    def _note_restart(self) -> float:
        with self._lock:
            if self._stop.is_set():
                return 0.0
            now = self._clock.monotonic() if hasattr(self._clock, "monotonic") else time.monotonic()
            self._restart_marks = [stamp for stamp in self._restart_marks if now - stamp <= 120]
            self._restart_marks.append(now)
            self._restarts += 1
            delay = backoff_seconds(self._restarts)
            self._backoffs.append(delay)
            self._url = None
            if len(self._restart_marks) >= 3:
                self._storm = True
                self._state = "error"
                count = len(self._restart_marks)
                self._error = (
                    f"The internet link keeps dropping ({count} restarts in 2 min). "
                    "Try again when the connection is steady."
                )
            else:
                self._state = "starting"
                self._error = None
            return delay

    def _run_once(self, path: Path, metrics: int) -> str:
        if self._stop.is_set():
            return "stopped"
        cmd = [
            str(path),
            "tunnel",
            "--no-autoupdate",
            "--url",
            f"http://127.0.0.1:{self._port}",
            "--metrics",
            f"127.0.0.1:{metrics}",
        ]
        try:
            proc = _spawn(cmd)
            _arm_parent_death(proc)
        except OSError:
            self._set_error(_SPAWN)
            return "spawn-error"
        with self._lock:
            self._proc = proc
            if self._stop.is_set():
                should_stop = True
            else:
                should_stop = False
        if should_stop:
            _terminate_process_tree(proc)
            return "stopped"
        self._start_pumps(proc)
        found = self._wait_for_url(proc)
        if found == "STOP":
            _terminate_process_tree(proc)
            return "stopped"
        if found == "EXIT":
            return "exit"
        if found is None:
            _terminate_process_tree(proc)
            if not self._stop.is_set():
                self._set_error(_TIMEOUT)
            return "timeout"
        with self._lock:
            if self._stop.is_set():
                _terminate_process_tree(proc)
                return "stopped"
            self._state = "up"
            self._url = found
            self._error = None
        _LOG.info("%s", found)
        while not self._stop.is_set():
            self._discard_output()
            if proc.poll() is not None:
                self._discard_output()
                return "exit"
            self._stop.wait(0.05)
        _terminate_process_tree(proc)
        return "stopped"

    def _start_pumps(self, proc: subprocess.Popen[bytes]) -> None:
        self._join_pumps()
        self._queue = queue.Queue()
        pumps = []
        for stream in (proc.stdout, proc.stderr):
            if stream is None:
                continue
            thread = threading.Thread(
                target=_pump,
                args=(stream, self._queue),
                name="host.network.tunnel-read",
                daemon=True,
            )
            thread.start()
            pumps.append(thread)
        self._pumps = pumps

    def _join_pumps(self) -> None:
        with self._lock:
            pumps = list(self._pumps)
            self._pumps = []
        for thread in pumps:
            thread.join(timeout=1)

    def _wait_for_url(self, proc: subprocess.Popen[bytes]) -> str | None:
        """Return the URL, ``EXIT`` if the process ended, ``STOP`` if cancelled, else None."""
        buf = ""
        # The URL deadline is real time. The injected clock is only the restart backoff.
        deadline = time.monotonic() + self._startup_timeout_s
        while True:
            if self._stop.is_set():
                return "STOP"
            if proc.poll() is not None:
                # Let the reader threads finish so a URL written just before
                # exit is not mistaken for a crash with no URL.
                self._join_pumps()
                buf = _absorb(buf, self._discard_output())
                match = _URL_RE.search(buf)
                return match.group(0) if match else "EXIT"
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                buf = _absorb(buf, self._discard_output())
                match = _URL_RE.search(buf)
                return match.group(0) if match else None
            try:
                chunk = self._queue.get(timeout=min(0.05, remaining))
            except queue.Empty:
                continue
            buf = _absorb(buf, chunk)
            match = _URL_RE.search(buf)
            if match:
                return match.group(0)

    def _discard_output(self) -> str:
        parts: list[str] = []
        while True:
            try:
                parts.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return "".join(parts)


def _absorb(buf: str, chunk: str) -> str:
    if not chunk:
        return buf
    combined = buf + chunk
    if len(combined) > 2048:
        return combined[-2048:]
    return combined


def _pump(stream, output: queue.Queue[str]) -> None:
    try:
        while True:
            # read1 returns whatever has arrived. read(n) waits until n bytes
            # or EOF, which hides a short URL line for the whole run.
            data = stream.read1(256)
            if not data:
                break
            output.put(data.decode("utf-8", errors="replace"))
    except Exception:
        return
    finally:
        try:
            stream.close()
        except Exception:
            return


def _spawn(cmd: list[str]) -> subprocess.Popen[bytes]:
    kwargs: dict = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "stdin": subprocess.DEVNULL,
    }
    if sys.platform != "win32":
        kwargs["start_new_session"] = True
        kwargs["preexec_fn"] = _posix_child_setup
    proc = subprocess.Popen(
        cmd,
        creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)) if sys.platform == "win32" else 0,
        **kwargs,
    )
    if sys.platform == "win32":
        job = _assign_windows_job(proc)
        if job is not None:
            _remember_job(proc, job)
    return proc


def _terminate_process_tree(proc: subprocess.Popen[bytes]) -> None:
    # Still tear down the group when the leader has already exited. A forked
    # child keeps the metrics listener open after the parent pid is gone.
    if sys.platform == "win32":
        _terminate_windows(proc)
    else:
        _terminate_posix(proc)


def _terminate_posix(proc: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        proc.terminate()
    _wait(proc, 5.0)
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            proc.kill()
        _wait(proc, 2.0)


def _terminate_windows(proc: subprocess.Popen[bytes], kernel32=None) -> None:
    job = _pop_job(proc)
    if job is not None and _terminate_job(job, kernel32=kernel32):
        if proc.poll() is None:
            _wait(proc, 2.0)
        return
    if proc.poll() is not None:
        return
    break_event = getattr(signal, "CTRL_BREAK_EVENT", None)
    if break_event is not None:
        try:
            proc.send_signal(break_event)
        except (ValueError, OSError):
            pass
    _wait(proc, 5.0)
    if proc.poll() is None:
        proc.terminate()
        _wait(proc, 2.0)
    if proc.poll() is None:
        proc.kill()
        _wait(proc, 2.0)


def _wait(proc: subprocess.Popen[bytes], seconds: float) -> None:
    try:
        proc.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        return


_JOBS: dict[int, object] = {}
_WATCHERS: dict[int, subprocess.Popen[bytes]] = {}

_WATCH_CODE = """
import os, signal, sys, time
target = int(sys.argv[1])
parent = int(sys.argv[2])

def die(*_args):
    try:
        os.killpg(target, signal.SIGKILL)
    except OSError:
        try:
            os.kill(target, signal.SIGKILL)
        except OSError:
            pass
    os._exit(0)

signal.signal(signal.SIGTERM, die)
signal.signal(signal.SIGHUP, die)
if sys.platform.startswith("linux"):
    import ctypes
    ctypes.CDLL("libc.so.6").prctl(1, signal.SIGTERM)
while True:
    if os.getppid() != parent:
        die()
    try:
        os.kill(target, 0)
    except OSError:
        die()
    time.sleep(0.2)
"""


def _remember_job(proc: subprocess.Popen[bytes], job: object) -> None:
    _JOBS[proc.pid] = job


def _pop_job(proc: subprocess.Popen[bytes]) -> object | None:
    return _JOBS.pop(getattr(proc, "pid", -1), None)


def _bind_kernel32(kernel32):
    """Set restype and argtypes on every job-object call. A missing restype truncates HANDLEs."""
    import ctypes
    from ctypes import wintypes

    handle = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = handle
    kernel32.SetInformationJobObject.argtypes = [
        handle,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [handle, handle]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.TerminateJobObject.argtypes = [handle, wintypes.UINT]
    kernel32.TerminateJobObject.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [handle]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def _kernel32():
    import ctypes

    return _bind_kernel32(ctypes.WinDLL("kernel32", use_last_error=True))


def _close_job_handle(kernel32, job) -> bool:
    if not job:
        return True
    closed = bool(kernel32.CloseHandle(job))
    if not closed:
        _LOG.warning("CloseHandle failed for the cloudflared job")
    return closed


def _terminate_job(job: object, kernel32=None) -> bool:
    """Kill every process in a Windows job and close its handle."""
    if job is None:
        return False
    if kernel32 is None:
        if sys.platform != "win32":
            return False
        kernel32 = _kernel32()
    killed = bool(kernel32.TerminateJobObject(job, 1))
    closed = _close_job_handle(kernel32, job)
    if not killed:
        _LOG.warning("TerminateJobObject failed for the cloudflared job")
    return killed and closed


def _assign_windows_job(proc: subprocess.Popen[bytes], kernel32=None) -> object | None:
    """Put ``proc`` in a job that dies when this process closes the job handle."""
    import ctypes
    from ctypes import wintypes

    kernel32 = kernel32 or _kernel32()
    _bind_kernel32(kernel32)
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        _LOG.warning("CreateJobObjectW failed; cloudflared will not die with the host")
        return None

    class BasicLimit(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class ExtendedLimit(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimit),
            ("IoInfo", ctypes.c_ulonglong * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    info = ExtendedLimit()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        _LOG.warning("SetInformationJobObject failed; the cloudflared job was not armed")
        _close_job_handle(kernel32, job)
        return None
    handle = getattr(proc, "_handle", None)
    if not handle or not kernel32.AssignProcessToJobObject(job, handle):
        _LOG.warning("AssignProcessToJobObject failed; cloudflared was not added to the job")
        _close_job_handle(kernel32, job)
        return None
    return job


def _posix_child_setup() -> None:
    """Ask Linux to kill this child if the host dies before stop_tunnel runs."""
    if not sys.platform.startswith("linux"):
        return
    try:
        import ctypes

        # PR_SET_PDEATHSIG = 1. SIGKILL cannot be caught by cloudflared.
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, int(signal.SIGKILL))
        if os.getppid() == 1:
            os.kill(os.getpid(), signal.SIGKILL)
    except Exception:
        return


def _arm_parent_death(proc: subprocess.Popen[bytes]) -> None:
    """Kill the cloudflared process group if the host dies without calling stop."""
    if sys.platform == "win32":
        return
    watcher = subprocess.Popen(
        [sys.executable, "-c", _WATCH_CODE, str(proc.pid), str(os.getpid())],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
    )
    _WATCHERS[proc.pid] = watcher


def _stop_watchers(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None:
        watchers = list(_WATCHERS.values())
        _WATCHERS.clear()
    else:
        watcher = _WATCHERS.pop(proc.pid, None)
        watchers = [watcher] if watcher is not None else []
    for watcher in watchers:
        if watcher.poll() is not None:
            continue
        try:
            watcher.terminate()
            watcher.wait(timeout=2)
        except Exception:
            try:
                watcher.kill()
            except Exception:
                pass


def _stop_all_watchers() -> None:
    for pid in list(_WATCHERS):
        watcher = _WATCHERS.pop(pid, None)
        if watcher is None or watcher.poll() is not None:
            continue
        try:
            watcher.terminate()
        except Exception:
            pass


atexit.register(_stop_all_watchers)
