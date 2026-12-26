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
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path

from host.core.config import load_config
from host.core.log import configure_host_log
from host.core.local_paths import local_path
from host.core.ports import PortError, bind_host_socket, chosen_port, port_fallback_enabled, resolve_port
from host.core.secrets import SecretError, load_or_create_secrets
from host.platform import get_platform


def publish_bound_port(port: int) -> None:
    """Print the bound port and, if asked, write it where a harness can wait.

    ``ready <port>`` is one line on stdout, flushed. ``STARPARTY_READY_FILE``
    gets the same port, written by replace so a reader never sees a partial file.
    """
    print(f"ready {int(port)}", flush=True)
    _publish_port_file(os.environ.get("STARPARTY_READY_FILE"), port)


def publish_desktop_port(port: int) -> None:
    """The Electron shell reads this. cloudflared is not given the path."""
    _publish_port_file(os.environ.get("STARPARTY_DESKTOP_PORT_FILE"), port)


def _publish_port_file(raw: str | None, port: int) -> None:
    if not raw:
        return
    target = Path(raw)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(f"{int(port)}\n")
    os.replace(tmp, target)


def open_desktop_listener():
    """A 127.0.0.1 socket the desktop secret may use. None unless this is the desktop child.

    cloudflared is pointed at the main port or at tunnel.origin_port, never at this one.
    """
    if os.environ.get("STARPARTY_DESKTOP") != "1":
        return None
    # A stable port keeps the desktop window's origin (http://127.0.0.1:<port>) the same across
    # restarts, so localStorage (red-light mode, remembered email) survives. Ephemeral only if busy.
    preferred = desktop_preferred_port()
    if preferred:
        try:
            return bind_host_socket("127.0.0.1", preferred, fallback=False)
        except PortError:
            logging.getLogger("starparty.host").warning("desktop port %s is busy; using an ephemeral desktop port", preferred)
    return bind_host_socket("127.0.0.1", 0, fallback=False)


DESKTOP_PORT_PROD = 28411
DESKTOP_PORT_TEST = 28412


def desktop_preferred_port() -> int:
    """STARPARTY_DESKTOP_PORT if set (0 = ephemeral), else 28412 for the Test build, 28411 for production."""
    raw = os.environ.get("STARPARTY_DESKTOP_PORT", "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = -1
        if 0 <= value < 65536:
            return value
    variant = os.environ.get("STARPARTY_DESKTOP_VARIANT", "").strip().lower()
    if variant == "test":
        return DESKTOP_PORT_TEST
    if variant in {"prod", "production"}:
        return DESKTOP_PORT_PROD
    data = os.environ.get("STARPARTY_USER_DATA", "")
    return DESKTOP_PORT_TEST if "StarPartyTest" in data else DESKTOP_PORT_PROD


def raise_open_file_limit() -> None:
    """Raise the soft open-file limit so a burst of stalls cannot exhaust it.

    The target is the hard limit, or 4096 when that is lower (or the hard limit
    is unlimited). A failure is logged and does not stop the host. macOS and Linux only.
    """
    log = logging.getLogger("starparty.host")
    if sys.platform not in {"linux", "darwin"}:
        return
    try:
        import resource
    except ImportError:
        log.info("open-file limit left unchanged: resource is not available")
        return
    try:
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    except (OSError, ValueError) as exc:
        log.info("open-file limit left unchanged: %s", exc)
        return
    if hard == resource.RLIM_INFINITY:
        target = 4096
        new_hard = hard
    else:
        hard_n = int(hard)
        target = hard_n if hard_n < 4096 else 4096
        new_hard = hard
    if int(soft) >= target:
        log.info("open-file limit is already %s (hard %s)", soft, hard)
        return
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (target, new_hard))
    except (OSError, ValueError) as exc:
        log.info("open-file limit left at %s (hard %s): %s", soft, hard, exc)
        return
    log.info("open-file limit raised from %s to %s (hard %s)", soft, target, hard)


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
    # Before the slow imports. A harness reads this instead of polling for a listener.
    publish_bound_port(port)
    data_dir = Path(config["data_dir"]) if config.get("data_dir") else root / "data"
    # Keep the Windows device prefix out of the SQLite URL (it contains ?).
    (local_path(data_dir) / "db").mkdir(parents=True, exist_ok=True)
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
    logs_override = os.environ.get("STARPARTY_LOGS", "").strip()
    logs_dir = Path(logs_override).expanduser() if logs_override else root / "logs"
    logger = configure_host_log(logs_dir, [secrets_data["host_key"], secrets_data["jwt_secret"]])
    raise_open_file_limit()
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
    desktop_sock = open_desktop_listener()
    if desktop_sock is not None:
        state.desktop_port = chosen_port(desktop_sock)
        state.desktop_socket = desktop_sock  # type: ignore[attr-defined]
        state.desktop_nonce = os.urandom(16).hex()  # type: ignore[attr-defined]
        publish_desktop_port(state.desktop_port)
    app = create_app(state, mount_backend=True)
    publish_tunnel_origin_port(state)
    return args, app, sock, state


def publish_tunnel_origin_port(state) -> None:
    """Tell the mounted backend which loopback port cloudflared targets, so auth rate limiting trusts
    CF-Connecting-IP only on that port and tunnel clients get their own buckets (QA RC low 12)."""
    origin = getattr(state, "tunnel_origin_port", None)
    if isinstance(origin, int) and not isinstance(origin, bool) and origin > 0:
        os.environ["STARPARTY_TUNNEL_ORIGIN_PORT"] = str(origin)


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


def _quit(state, timeout: float = 2.0) -> None:
    """Stop the puller once and leave an in-flight register on disk.

    The register runs on a daemon worker. The puller is stopped and joined so
    Quit can return normally. A thread that will not die is handled later,
    after tunnel, spool, and log cleanup.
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


_cleanup_done = False


def _flush_spool(state) -> None:
    root = getattr(state, "data_dir", None)
    if root is None:
        return
    spool = local_path(root) / "spool"
    if not spool.is_dir():
        return
    for path in spool.rglob("*"):
        if not path.is_file():
            continue
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError:
            continue
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _flush_logs(state) -> None:
    import logging

    loggers = []
    own = getattr(state, "log", None)
    if own is not None:
        loggers.append(own)
    loggers.append(logging.getLogger("starparty.host"))
    seen: set[int] = set()
    for logger in loggers:
        if id(logger) in seen:
            continue
        seen.add(id(logger))
        for handler in list(getattr(logger, "handlers", ())):
            try:
                handler.flush()
                stream = getattr(handler, "stream", None)
                fileno = getattr(stream, "fileno", None)
                if callable(fileno):
                    os.fsync(fileno())
            except Exception:
                continue


def _quit_cleanup(state) -> None:
    """Tunnel stop, spool fsync, and a flushed log line. Safe to call twice."""
    global _cleanup_done
    if state is None:
        return
    with _quit_lock:
        if _cleanup_done:
            return
        _cleanup_done = True
    _stop_network(state)
    _flush_spool(state)
    log = getattr(state, "log", None)
    if log is not None:
        try:
            log.info("host quit cleanup: tunnel stopped, spool flushed")
        except Exception:
            pass
    _flush_logs(state)
    root = getattr(state, "root", None)
    if root is None:
        return
    path = Path(root) / "logs" / "quit-cleanup"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    except OSError:
        return
    try:
        os.write(fd, b"tunnel\nspool\nlog\n")
        os.fsync(fd)
    finally:
        os.close(fd)


def _blocked_threads() -> list[str]:
    blocked = []
    for thread in threading.enumerate():
        if not thread.is_alive() or thread.daemon or thread is threading.main_thread():
            continue
        name = thread.name or ""
        if name.startswith("asyncio") or name.startswith("AnyIO"):
            continue
        blocked.append(name)
    return blocked


def _abandon_blocked_threads(state=None) -> None:
    """Last resort when a non-daemon pool thread will not die. Cleanup runs first."""
    if not _blocked_threads():
        return
    _quit_cleanup(state)
    os._exit(0)


def serve(app, sock, state=None) -> None:
    import uvicorn

    raise_open_file_limit()

    from host.core.http_limits import HeaderWatchProtocol, bind_connection_limits

    if state is not None:
        bind_connection_limits(state)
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
        http=HeaderWatchProtocol,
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
    desktop_sock = getattr(state, "desktop_socket", None) if state is not None else None
    if desktop_sock is not None:
        sockets.append(desktop_sock)
    if state is not None:
        listener = LanListener(state, server)
        listener.install()
        sockets.extend(listener.handoff())
        original = server.startup

        async def startup(sockets=None):  # noqa: A002 — matches uvicorn.Server.startup
            loop = asyncio.get_running_loop()

            def _quiet_cancel(loop, context):
                exc = context.get("exception")
                if isinstance(exc, asyncio.CancelledError):
                    return
                loop.default_exception_handler(context)

            loop.set_exception_handler(_quiet_cancel)
            await original(sockets=sockets)
            listener.set_loop(asyncio.get_running_loop())

        server.startup = startup  # type: ignore[method-assign]
    try:
        server.run(sockets=sockets)
    except asyncio.CancelledError:
        return
    finally:
        if state is not None:
            _quit(state)
        if listener is not None:
            listener.close()
        if state is not None:
            _quit_cleanup(state)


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
    if os.environ.get("STARPARTY_DESKTOP") == "1":
        from host.core.factories import autostart_desktop_asiair

        autostart_desktop_asiair(state)
    try:
        serve(app, sock, state)
    finally:
        _quit_cleanup(state)
        try:
            sock.close()
        except OSError:
            pass
        _abandon_blocked_threads(state)
    return 0


def _install_shutdown(state) -> None:
    """Stop the tunnel on normal exit, Ctrl+C, SIGTERM, and a Windows console close."""

    def stop(*_args) -> None:
        _quit(state, timeout=2.0)
        _quit_cleanup(state)
        _abandon_blocked_threads(state)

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
