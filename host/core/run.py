"""``python -m host.core.run`` — single-host Star Party.

Binds 127.0.0.1 only. The port is ``STARPARTY_PORT``, else config ``port``,
else 8741. A busy port exits within 5 seconds. ``port_fallback: true`` may
try the next 10 ports; the chosen port is printed, shown on the start page
and reported as ``network.port``.
"""

from __future__ import annotations

import argparse
import atexit
import asyncio
import os
import signal
import sys
import threading
import time
from pathlib import Path

from host.core.config import load_config
from host.core.log import configure_host_log
from host.core.ports import PortError, bind_host_socket, chosen_port, port_fallback_enabled, resolve_port
from host.core.secrets import SecretError, load_or_create_secrets
from host.platform import get_platform


def console_lines(port: int, host_key: str) -> tuple[str, str]:
    base = f"http://127.0.0.1:{port}/host/"
    return (f"Star Party Host is at {base}", f"Sign in at {base}#key={host_key}")


def _prepare(argv: list[str] | None):
    parser = argparse.ArgumentParser(prog="python -m host.core.run")
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--stubs", action="store_true")
    args = parser.parse_args(argv)
    os.environ["HOST_MODE"] = "1"
    if args.stubs:
        os.environ["HOST_STUBS"] = "1"
    platform = get_platform()
    root = Path(args.root) if args.root else platform.root_dir()
    if args.root:
        os.environ["STARPARTY_HOME"] = str(root)
    root.mkdir(parents=True, exist_ok=True)
    config = load_config(root / "config.json")
    try:
        secrets_data = load_or_create_secrets(root / "secrets.json")
    except SecretError as exc:
        print(str(exc), file=sys.stderr)
        return None
    requested = resolve_port(config)
    try:
        sock = bind_host_socket("127.0.0.1", requested, fallback=port_fallback_enabled(config))
    except PortError as exc:
        print(str(exc), file=sys.stderr)
        return None
    port = chosen_port(sock)
    data_dir = Path(config["data_dir"]) if config.get("data_dir") else root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "db").mkdir(parents=True, exist_ok=True)
    os.environ["JWT_SECRET"] = secrets_data["jwt_secret"]
    os.environ["DATABASE_URL"] = "sqlite:///" + str((data_dir / "db" / "host.sqlite").resolve())
    os.environ["STORAGE_BACKEND"] = "local"
    os.environ["DATA_DIR"] = str(data_dir.resolve())
    os.environ["STACK_BACKEND"] = str(config.get("stack_backend") or "auto")
    os.environ["HOST_CORS_ORIGINS"] = f"http://127.0.0.1:{port},http://localhost:{port}"
    slots = config.get("max_concurrent_stacks")
    if slots is None:
        slots = platform.default_max_concurrent_stacks()
    os.environ["HOST_MAX_CONCURRENT_STACKS"] = str(int(slots))
    logger = configure_host_log(root / "logs", [secrets_data["host_key"], secrets_data["jwt_secret"]])
    from host.core.app import build_state, create_app
    state = build_state(
        root=root,
        config=config,
        secrets_data=secrets_data,
        port=port,
        platform=platform,
        stubs=args.stubs or os.environ.get("HOST_STUBS") == "1",
        data_dir=data_dir,
    )
    state.log = logger  # type: ignore[attr-defined]
    app = create_app(state, mount_backend=True)
    return args, app, sock, state


def _stop_network(state) -> None:
    network = getattr(state, "network", None)
    close = getattr(network, "close", None)
    if not callable(close):
        return
    try:
        close()
    except Exception:
        return


def _stop_ingest(state, timeout: float = 2.0) -> None:
    sink = getattr(state, "frame_sink", None)
    shutdown = getattr(sink, "shutdown", None)
    if not callable(shutdown):
        return
    try:
        shutdown(timeout=timeout)
    except Exception:
        return


_quit_lock = threading.Lock()
_quit_done = False


def _stop_asiair(state, timeout: float) -> None:
    air = getattr(state, "asiair", None)
    stop = getattr(air, "stop", None)
    if not callable(stop):
        return
    try:
        stop(timeout=timeout)
    except Exception:
        return


def _asiair_still_running(state) -> bool:
    air = getattr(state, "asiair", None)
    thread = getattr(air, "_thread", None)
    alive = getattr(thread, "is_alive", None)
    return bool(callable(alive) and alive())


def _quit(state, timeout: float = 2.0) -> None:
    """Stop the puller once and leave an in-flight register on disk.

    The register runs on a daemon worker. Joining it from every shutdown path
    stacked the waits, so Quit took as long as the register. The puller thread
    is not a daemon: if it is still inside a call that ignores stop, exit anyway.
    """
    global _quit_done
    with _quit_lock:
        if _quit_done:
            return
        _quit_done = True
    deadline = time.monotonic() + max(0.0, timeout)
    stopper = threading.Thread(target=_stop_asiair, args=(state, timeout), name="quit-asiair", daemon=True)
    stopper.start()
    _stop_ingest(state, timeout=0.0)
    remaining = deadline - time.monotonic()
    stopper.join(max(0.0, remaining))
    if _asiair_still_running(state):
        os._exit(0)


def _abandon_blocked_threads() -> None:
    """Thread-pool workers are not daemons. They keep the process up after SIGTERM."""
    blocked = []
    for thread in threading.enumerate():
        if not thread.is_alive() or thread.daemon or thread is threading.main_thread():
            continue
        name = thread.name or ""
        if name.startswith("asyncio") or name.startswith("AnyIO"):
            continue
        blocked.append(name)
    if blocked:
        os._exit(0)


def serve(app, sock, state=None) -> None:
    import uvicorn

    from host.core.lan_bind import LanListener

    port = chosen_port(sock)
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
        proxy_headers=False,
        timeout_graceful_shutdown=1,
    )
    server = uvicorn.Server(config)
    if state is not None:
        original_exit = server.handle_exit

        def handle_exit(sig, frame) -> None:
            _quit(state, timeout=2.0)
            server.force_exit = True
            original_exit(sig, frame)

        server.handle_exit = handle_exit  # type: ignore[method-assign]
    listener = None
    sockets = [sock]
    if state is not None:
        listener = LanListener(state, server)
        listener.install()
        sockets.extend(listener.handoff())
        original = server.startup

        async def startup(sockets=None):  # noqa: A002 — matches uvicorn.Server.startup
            await original(sockets=sockets)
            listener.set_loop(asyncio.get_running_loop())

        server.startup = startup  # type: ignore[method-assign]
    try:
        server.run(sockets=sockets)
    finally:
        if state is not None:
            _quit(state)
        if listener is not None:
            listener.close()
        if state is not None:
            _stop_network(state)


def main(argv: list[str] | None = None) -> int:
    prepared = _prepare(argv)
    if prepared is None:
        return 1
    args, app, sock, state = prepared
    public, admin = console_lines(state.port, state.secrets["host_key"])
    print(public, flush=True)
    print(admin, flush=True)
    state.log.info(public)
    if not args.no_browser:
        try:
            state.platform.open_browser(admin)
        except Exception:
            state.log.info("Could not open a browser. Use the address printed above.")
    _install_shutdown(state)
    try:
        serve(app, sock, state)
    finally:
        _stop_network(state)
        try:
            sock.close()
        except OSError:
            pass
        _abandon_blocked_threads()
    return 0


def _install_shutdown(state) -> None:
    """Stop the tunnel on normal exit, Ctrl+C, SIGTERM, and a Windows console close."""

    def stop(*_args) -> None:
        _quit(state, timeout=2.0)
        _stop_network(state)
        _abandon_blocked_threads()

    atexit.register(stop)
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            previous = signal.getsignal(signum)

            def _handler(received, frame, earlier=previous):
                stop()
                if callable(earlier) and earlier not in (signal.SIG_DFL, signal.SIG_IGN):
                    earlier(received, frame)

            signal.signal(signum, _handler)
        except (OSError, ValueError):
            continue
    if sys.platform == "win32":
        _install_windows_console_close(stop)


def _install_windows_console_close(stop) -> None:
    import ctypes

    handler_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)

    def _console(ctrl_type: int) -> int:
        # CLOSE, LOGOFF, and SHUTDOWN are the console-window paths.
        if ctrl_type in {0, 1, 2, 5, 6}:
            stop()
        return 0

    callback = handler_type(_console)
    if ctypes.windll.kernel32.SetConsoleCtrlHandler(callback, 1):
        _install_windows_console_close.callback = callback  # type: ignore[attr-defined]


if __name__ == "__main__":
    sys.exit(main())
