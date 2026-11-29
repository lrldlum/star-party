"""``python -m host.core.run`` — single-host Star Party.

Binds 127.0.0.1 only. The port is ``STARPARTY_PORT``, else config ``port``,
else 8741. A busy port exits within 5 seconds. ``port_fallback: true`` may
try the next 10 ports; the chosen port is printed, shown on the start page
and reported as ``network.port``.
"""

from __future__ import annotations

import argparse
import os
import sys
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
    origin_sock = None
    take = getattr(state.network, "take_origin_socket", None)
    if callable(take):
        origin_sock = take()
    state.origin_socket = origin_sock  # type: ignore[attr-defined]
    return args, app, sock, state


def serve(app, sock, origin_sock=None) -> None:
    import uvicorn

    port = chosen_port(sock)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="info", access_log=False)
    server = uvicorn.Server(config)
    sockets = [sock]
    if origin_sock is not None:
        sockets.append(origin_sock)
    server.run(sockets=sockets)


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
    try:
        serve(app, sock, getattr(state, "origin_socket", None))
    finally:
        for held in (sock, getattr(state, "origin_socket", None)):
            if held is None:
                continue
            try:
                held.close()
            except OSError:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
