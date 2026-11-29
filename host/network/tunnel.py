"""cloudflared quick-tunnel process manager.

The command is ``cloudflared tunnel --no-autoupdate --url http://127.0.0.1:<origin>
--metrics 127.0.0.1:<metrics>``. ``<origin>`` is a loopback port of this
supervisor's, not the host's public port, so the host can tell tunnel
traffic from a local client. There is no named tunnel, no credentials file,
and no download. The only line this module logs is the public trycloudflare URL.

Unexpected exits restart with backoff 2, 4, 8, ... seconds, capped at 60.
``stop_tunnel`` kills the process group: SIGTERM then SIGKILL on POSIX,
CTRL_BREAK_EVENT then terminate on Windows.
"""

from __future__ import annotations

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

from host.core.ports import DEFAULT_PORT, PortError, bind_host_socket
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


def _configured_origin(config: Mapping[str, object], host_port: int) -> int | None:
    """``tunnel.origin_port`` when it is a real port and not the public one."""
    tunnel = config.get("tunnel") if isinstance(config, Mapping) else None
    if not isinstance(tunnel, Mapping):
        return None
    raw = tunnel.get("origin_port")
    if isinstance(raw, bool) or not isinstance(raw, int):
        return None
    if raw <= 0 or raw > 65535 or raw in {host_port, DEFAULT_PORT}:
        return None
    return raw


def _open_origin(config: Mapping[str, object], host_port: int):
    """Listen on the tunnel's own loopback port and return ``(socket, port)``."""
    pinned = _configured_origin(config, host_port)
    if pinned is not None:
        try:
            sock = bind_host_socket("127.0.0.1", pinned, fallback=False)
            return sock, pinned
        except (OSError, PortError):
            pass
    sock = bind_host_socket("127.0.0.1", 0, fallback=False)
    port = int(sock.getsockname()[1])
    if port in {host_port, DEFAULT_PORT}:
        sock.close()
        sock = bind_host_socket("127.0.0.1", 0, fallback=False)
        port = int(sock.getsockname()[1])
    return sock, port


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
        self._backoffs: list[float] = []
        self._metrics_port: int | None = None
        self._origin_sock, self._origin_port = _open_origin(config, port)
        self._proc: subprocess.Popen[bytes] | None = None
        self._thread: threading.Thread | None = None
        self._queue: queue.Queue[str] = queue.Queue()
        self._pumps: list[threading.Thread] = []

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
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=8)
        self._join_pumps()
        with self._lock:
            self._proc = None

    def snapshot(self) -> tuple[str, str | None, str | None, int]:
        with self._lock:
            return self._state, self._url, self._error, self._restarts

    @property
    def origin_port(self) -> int:
        """Loopback port cloudflared is aimed at. Not the host's public port."""
        return self._origin_port

    def take_origin_socket(self):
        """Hand the listening origin socket to the HTTP server. One take."""
        sock = self._origin_sock
        self._origin_sock = None
        return sock

    def close_origin(self) -> None:
        sock = self._origin_sock
        self._origin_sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def __del__(self) -> None:
        try:
            self.close_origin()
        except Exception:
            return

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
                continue
            return

    def _note_restart(self) -> float:
        with self._lock:
            if self._stop.is_set():
                return 0.0
            self._restarts += 1
            delay = backoff_seconds(self._restarts)
            self._backoffs.append(delay)
            self._state = "starting"
            self._url = None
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
            f"http://127.0.0.1:{self._origin_port}",
            "--metrics",
            f"127.0.0.1:{metrics}",
        ]
        try:
            proc = _spawn(cmd)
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
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(cmd, **kwargs)


def _terminate_process_tree(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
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


def _terminate_windows(proc: subprocess.Popen[bytes]) -> None:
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
