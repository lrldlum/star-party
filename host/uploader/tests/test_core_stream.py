"""One frame through host.core's real stream endpoint on a free port.

The in-test fake host covers status codes. This test is the compatibility check:
redeem on the host app, then the uploader's stream client against the engine
routes mounted by ``create_app(..., mount_backend=True)``.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path

import pytest

from host.contracts.types import PulledFrame
from host.contracts.uploader import UploadTarget
from host.uploader.http_uploader import create_uploader


def _tiny_fits(path: Path) -> str:
    """A whole 2x2 FITS. The engine rejects a header that promises more bytes than arrived."""
    def card(text: str) -> bytes:
        return text.encode("ascii").ljust(80)[:80]

    header = b"".join(
        card(line)
        for line in (
            "SIMPLE  =                    T",
            "BITPIX  =                   16",
            "NAXIS   =                    2",
            "NAXIS1  =                    2",
            "NAXIS2  =                    2",
            "END",
        )
    ).ljust(2880)
    blob = header + (b"\0" * 2880)
    path.write_bytes(blob)
    return hashlib.sha256(blob).hexdigest()


def _wait_health(port: int) -> None:
    import httpx

    deadline = time.time() + 20
    last = ""
    while time.time() < deadline:
        try:
            response = httpx.get(f"http://127.0.0.1:{port}/host/api/health", timeout=0.5)
            if response.status_code == 200 and response.json().get("ok") is True:
                return
            last = f"HTTP {response.status_code}"
        except Exception as exc:
            last = type(exc).__name__
        time.sleep(0.05)
    raise AssertionError(f"host.core did not answer /host/api/health ({last})")


def test_uploader_streams_one_frame_to_host_core(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("uvicorn")
    backend = str(Path(__file__).resolve().parents[3] / "backend")
    import sys
    if backend not in sys.path:
        sys.path.insert(0, backend)
    port_holder = {}
    server = None
    thread = None
    sock = None
    uploader = None
    try:
        monkeypatch.setenv("HOST_MODE", "1")
        monkeypatch.setenv("STARPARTY_PLATFORM", "fake")
        monkeypatch.setenv("STARPARTY_HOME", str(tmp_path))
        monkeypatch.setenv("STARPARTY_PORT", "0")
        monkeypatch.setenv("STACK_BACKEND", "cpu")
        monkeypatch.setenv("STORAGE_BACKEND", "local")
        monkeypatch.delenv("STARPARTY_UPLOADER_PORT", raising=False)

        from host.core.config import default_config, save_config
        from host.core.secrets import load_or_create_secrets

        config = default_config()
        config["port"] = 0
        config["disk_cap_gb"] = 0
        config["min_free_gb"] = 0
        config["stack_backend"] = "cpu"
        save_config(tmp_path / "config.json", config)
        secrets_data = load_or_create_secrets(tmp_path / "secrets.json")
        data = tmp_path / "data"
        (data / "stacks").mkdir(parents=True)
        (data / "db").mkdir(parents=True)
        monkeypatch.setenv("JWT_SECRET", secrets_data["jwt_secret"])
        monkeypatch.setenv("DATA_DIR", str(data.resolve()))
        monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str((data / "db" / "host.sqlite").resolve()))
        monkeypatch.setenv("STACKS_DIR", str((data / "stacks").resolve()))

        from app.config import get_settings
        get_settings.cache_clear()
        import app.db as db
        db._engine_obj = None
        db.SessionLocal = None

        from host.core.app import build_state, create_app
        from host.core.ports import bind_host_socket, chosen_port
        from host.platform.fake import FakePlatform

        sock = bind_host_socket("127.0.0.1", 0, fallback=False)
        port = chosen_port(sock)
        port_holder["port"] = port
        assert port not in (8741, 8742)
        platform = FakePlatform()
        state = build_state(
            root=tmp_path,
            config=config,
            secrets_data=secrets_data,
            port=port,
            platform=platform,
            stubs=True,
            data_dir=data,
        )
        app = create_app(state, mount_backend=True)

        import uvicorn
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        server.install_signal_handlers = lambda: None
        thread = threading.Thread(target=lambda: server.run(sockets=[sock]), name="host-core-test", daemon=True)
        thread.start()
        _wait_health(port)

        import httpx
        admin = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10)
        signed = admin.post("/host/api/session", json={"key": secrets_data["host_key"]})
        assert signed.status_code == 200, signed.status_code
        party = admin.put("/host/api/party", json={"name": "Friday party", "target": "M42"})
        assert party.status_code == 200, party.status_code
        made = admin.post("/host/api/invites", json={"label": "guest", "ttl_minutes": 30, "max_uses": 2})
        assert made.status_code == 201, made.status_code
        invite = made.json()["token"]
        admin.close()

        guest = tmp_path / "guest"
        uploader = create_uploader(guest / "uploader", platform, config)
        uploader.configure(UploadTarget(f"http://127.0.0.1:{port}", invite))
        stored = json.loads((guest / "uploader" / "secrets.json").read_text(encoding="utf-8"))
        _register_guest_on_the_engine(stored)

        frame_path = guest / "Light_core.fit"
        digest = _tiny_fits(frame_path)
        uploader.start()
        uploader.accept(
            PulledFrame(
                local_path=frame_path,
                name="Light_core.fit",
                size=frame_path.stat().st_size,
                sha256=digest,
                frame_type="light",
                remote_key="EMMC Images/Light_core.fit",
                mtime=frame_path.stat().st_mtime,
            )
        )
        deadline = time.time() + 30
        last = uploader.status()
        while time.time() < deadline:
            last = uploader.status()
            if last.uploaded >= 1 and last.queued == 0 and last.uploading == 0:
                break
            time.sleep(0.05)
        else:
            raise AssertionError(f"upload did not finish ({last.last_error})")
        assert last.failed == 0
        assert last.uploaded == 1
        assert digest in (guest / "uploader" / "sent-sha256.txt").read_text(encoding="utf-8")
        assert _engine_has_sha(data / "stacks" / stored["stack_id"], digest)
    finally:
        if uploader is not None:
            uploader.stop()
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(timeout=5)
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        _reset_host_process()


def _register_guest_on_the_engine(stored: dict) -> None:
    """The host redeem book is in memory. The engine authorizes the sqlite Device row."""
    from datetime import datetime, timedelta, timezone

    from app.db import init_db, session
    from app.engine.session import StackSession
    from app.engine_routes import stacks_root
    from app.models import Device, User
    from app.security import hash_token

    init_db()
    db = session()
    try:
        user = User(
            email="guest-uploader@example.com",
            password_hash="not-a-password",
            display_name="guest",
            share_consent=True,
        )
        db.add(user)
        db.flush()
        db.add(
            Device(
                user_id=user.id,
                name="guest",
                token_hash=hash_token(stored["device_token"]),
                expires_at=datetime.now(timezone.utc) + timedelta(days=7),
            )
        )
        db.commit()
        user_id = str(user.id)
    finally:
        db.close()
    root = stacks_root() / stored["stack_id"]
    stack = StackSession.create(root, name="Friday party", session_id=stored["stack_id"], party_id=int(stored["party_id"]))
    stack.join(user_id, "guest", host=False)


def _engine_has_sha(stack_root: Path, digest: str) -> bool:
    incoming = stack_root / "incoming"
    if incoming.is_dir():
        for path in incoming.glob("*.json"):
            try:
                meta = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if meta.get("sha256") == digest:
                return True
        if (incoming / f"{digest}.fits").is_file():
            return True
    manifest_path = stack_root / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for sub in (manifest.get("subs") or {}).values():
            if sub.get("sha256") == digest:
                return True
    return False


def _reset_host_process() -> None:
    import asyncio
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            asyncio.set_event_loop(asyncio.new_event_loop())
    except RuntimeError:
        asyncio.set_event_loop(asyncio.new_event_loop())
    try:
        from host.core.disk import install_monitor
        from host.core.limits import reset_limits
        install_monitor(None)
        reset_limits()
    except Exception:
        pass
    try:
        from app.config import get_settings
        get_settings.cache_clear()
    except Exception:
        pass
    try:
        from app.party_hub import hub
        hub.loop = None
    except Exception:
        pass
    try:
        import logging
        app_log = logging.getLogger("stacktogether")
        for handler in list(app_log.handlers):
            if getattr(handler, "_stacktogether", False):
                app_log.removeHandler(handler)
                handler.close()
    except Exception:
        pass
    try:
        import app.db as db
        db._engine_obj = None
        db.SessionLocal = None
    except Exception:
        pass
