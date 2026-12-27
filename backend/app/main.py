from __future__ import annotations

import asyncio
import os
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from .config import get_settings
from .log_redact import configure_app_logging, install_log_redaction

install_log_redaction()
configure_app_logging()
from .db import DbBusyMiddleware, init_db, session
from .models import Device, Follow, Notification, PairCode, PushToken, Sub, Target, Upload, User, utcnow


def enqueue(*args, **kwargs):
    """Legacy plate-solve queue. Host mode never imports processing.py."""
    if os.environ.get("HOST_MODE") == "1":
        raise RuntimeError("the legacy job queue is not used in host mode")
    from .processing import enqueue as _enqueue
    return _enqueue(*args, **kwargs)


from .security import hash_password, hash_token, new_device_token, resolve_user, user_token, verify_password
from .serialize import contributors, sub_public, target_public, user_public
from .engine_user_subs import engine_stats, engine_subs_for_user
from .party_hub import hub
from .party_routes import register_pages, router as party_router
from .storage import ensure_bucket, get_bytes, put_bytes

ROOT = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(ROOT / "templates"))
PAIR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _host_disabled(path: str) -> bool:
    """Routes that do not exist in host mode (DESIGN.md 3.6)."""
    if path == "/api/auth/signup" or path.startswith("/api/auth/signup/"):
        return True
    if path == "/api/pair" or path.startswith("/api/pair/") or path.startswith("/api/pair-"):
        return True
    if path == "/api/admin" or path.startswith("/api/admin/"):
        return True
    if path == "/api/uploads" or path.startswith("/api/uploads/"):
        return True
    # Legacy pipeline target pages stay hidden. Catalog search is how a party is named,
    # including on the Windows host, so those routes stay available.
    if path in {"/api/targets/search", "/api/targets/guess", "/api/targets/from-header"}:
        return False
    if path == "/api/targets" or path.startswith("/api/targets/"):
        return True
    if path in {"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}:
        return True
    return False


def _host_origins() -> list[str]:
    return [item.strip() for item in os.environ.get("HOST_CORS_ORIGINS", "").split(",") if item.strip()]


def _scope_header(scope, name: bytes) -> str | None:
    for key, value in scope.get("headers") or []:
        if key.lower() == name:
            return value.decode("latin-1")
    return None


class HostModeASGI:
    """When HOST_MODE=1, hide legacy routes and drop wildcard CORS. No-op otherwise."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or os.environ.get("HOST_MODE") != "1":
            await self.app(scope, receive, send)
            return
        path = scope.get("path") or ""
        if _host_disabled(path):
            body = b'{"detail":"Not found"}'
            await send({
                "type": "http.response.start",
                "status": 404,
                "headers": [(b"content-type", b"application/json")],
            })
            await send({"type": "http.response.body", "body": body})
            return
        origin = _scope_header(scope, b"origin")
        allowed = _host_origins()

        async def send_cors(message):
            if message["type"] == "http.response.start":
                headers = [
                    (key, value)
                    for key, value in (message.get("headers") or [])
                    if key.lower() != b"access-control-allow-origin"
                ]
                if origin and origin in allowed:
                    headers.append((b"access-control-allow-origin", origin.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_cors)


app = FastAPI(title="StackTogether")
app.add_middleware(DbBusyMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(HostModeASGI)
app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")
# Unified web: the v5 Expo app (same as the phones) for /, /login, /signup, /party..., when the export is present.
from .webapp import register_spa  # noqa: E402

SPA_SERVED = register_spa(app)
def guide_media_dir() -> Path:
    """Guide images live in the app bundle when they were shipped.

    The signed .app is read-only, including under Gatekeeper translocation and
    /Applications. Never mkdir next to the code. If the bundle has no images,
    use a folder under DATA_DIR, which the host creates as writable.
    """
    bundled = Path(__file__).resolve().parents[2] / "docs" / "images"
    if bundled.is_dir():
        return bundled
    data = os.environ.get("DATA_DIR", "").strip()
    fallback = Path(data) / "guide-media" if data else Path(os.environ.get("STARPARTY_HOME") or ".") / "data" / "guide-media"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


_GUIDE_MEDIA = guide_media_dir()
app.mount("/guide-media", StaticFiles(directory=str(_GUIDE_MEDIA)), name="guide-media")
app.include_router(party_router)
from .spectator_routes import router as spectator_router  # noqa: E402

app.include_router(spectator_router)
from .engine_routes import party_router as engine_party_router  # noqa: E402
from .engine_routes import router as engine_router  # noqa: E402
from .rigs_routes import router as rigs_router  # noqa: E402
from .diag_routes import router as diag_router  # noqa: E402
from .admin_routes import router as admin_router  # noqa: E402

app.include_router(engine_router)
app.include_router(engine_party_router)
app.include_router(rigs_router)
app.include_router(diag_router)
app.include_router(admin_router)
from .library_routes import router as library_router  # noqa: E402

app.include_router(library_router)
from .final_reprocess_routes import router as final_reprocess_router  # noqa: E402

app.include_router(final_reprocess_router)
from .enhance_routes import router as enhance_router  # noqa: E402

app.include_router(enhance_router)
from .sky_routes import router as sky_router  # noqa: E402
from .profile_routes import router as profile_router  # noqa: E402

app.include_router(sky_router)
app.include_router(profile_router)
from .version_routes import router as version_router  # noqa: E402

app.include_router(version_router)
from .update_routes import router as update_router  # noqa: E402

app.include_router(update_router)
from .onboarding_routes import router as onboarding_router  # noqa: E402

app.include_router(onboarding_router)
from .timelapse_routes import router as timelapse_router  # noqa: E402

app.include_router(timelapse_router)


@app.on_event("startup")
async def startup() -> None:
    from .engine import gpu
    gpu.startup_check()  # STACK_BACKEND=cuda without a usable GPU stops here (default cpu: no-op, CuPy not imported)
    init_db()
    try:
        ensure_bucket()
    except Exception:
        # The worker retries too. Pages still render if object storage is late.
        pass
    hub.loop = asyncio.get_running_loop()
    asyncio.create_task(hub.pump())
    try:  # lights stored but not yet stacked before a restart go back in line
        from .engine_routes import resume_incoming

        resume_incoming()
    except Exception:
        pass
    try:  # master rebuilds / recalibrations cut off by the restart (in-memory timers) run again
        from .engine_routes import resume_calibration

        resume_calibration()
    except Exception:
        pass
    try:  # existing parties get the current Live look (P2-F), in the background
        from .engine_routes import start_live_look_refresh

        if os.environ.get("REFRESH_LIVE_LOOKS", "1") == "1":
            start_live_look_refresh()
    except Exception:
        pass
    try:
        from .party_logic import start_idle_sweep

        start_idle_sweep()
    except Exception:
        pass
    try:
        from .party_failover import start_failover_sweep

        start_failover_sweep()
    except Exception:
        pass


def db_session():
    db = session()
    try:
        yield db
    finally:
        db.close()


class SignupBody(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=200)
    display_name: str = Field(min_length=2, max_length=80)
    share_consent: bool


class LoginBody(BaseModel):
    email: str = ""
    username: str = ""
    password: str
    remember: bool = True


class PairBody(BaseModel):
    code: str
    device_name: str = Field(default="Bridge", max_length=80)


class UploadStart(BaseModel):
    filename: str = Field(max_length=240)
    size: int = Field(gt=0, le=80_000_000)
    sha256: str = Field(min_length=64, max_length=64)


class PushBody(BaseModel):
    token: str
    platform: str = "unknown"


class NotificationPrefsBody(BaseModel):
    join_requests: bool | None = None
    party_reminders: bool | None = None
    stalled_rigs: bool | None = None


def _cookie(response: Response, token: str, remember: bool = True) -> None:
    kwargs = {"httponly": True, "samesite": "lax", "path": "/"}
    if remember:
        kwargs["max_age"] = 30 * 86400
    response.set_cookie("st_session", token, **kwargs)


def _require_consent(user: User) -> None:
    if not user.share_consent:
        raise HTTPException(status_code=403, detail="Shared masters need your consent. Update your account and try again.")


@app.get("/api/health")
def health():
    db = session()
    try:
        db.execute(select(func.count()).select_from(User))
        return {"ok": True, "service": "stacktogether"}
    finally:
        db.close()


@app.get("/api/host/stacking")
def host_stacking(request: Request):
    """CUDA/CuPy/Metal stacking readiness for the desktop host create/start flow."""
    db = session()
    try:
        resolve_user(db, request)
    finally:
        db.close()
    from .stacking_readiness import probe_stacking_readiness

    body = probe_stacking_readiness()
    host_mode = os.environ.get("HOST_MODE") == "1"
    body["host_mode"] = host_mode
    body["applicable"] = host_mode
    return body


@app.post("/api/auth/signup")
def signup(body: SignupBody, request: Request, response: Response):
    from .auth_rate_limit import check as _rate_check

    _rate_check(request, "signup", body.email)
    if not body.share_consent:
        raise HTTPException(status_code=400, detail="Tick the box to share the combined master. That is the point of the project.")
    db = session()
    try:
        email = body.email.strip().lower()
        if "@" not in email or email.startswith("@") or email.endswith("@"):
            raise HTTPException(status_code=400, detail="Enter an email address.")
        existing = db.scalar(select(User).where(User.email == email))
        if existing:
            raise HTTPException(status_code=409, detail="That email already has an account.")
        # Display names double as sign-in usernames, so they must be unique ignoring case and surrounding spaces.
        name = body.display_name.strip()
        name_taken = db.scalar(
            select(func.count()).select_from(User).where(func.lower(func.trim(User.display_name)) == name.lower())
        )
        if name_taken:
            raise HTTPException(status_code=409, detail="That username is already taken.")
        user = User(
            email=email,
            password_hash=hash_password(body.password),
            display_name=name,
            share_consent=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        token = user_token(user.id)
        _cookie(response, token)
        from .onboarding import attach_user

        return attach_user(db, user, {"token": token, "user": user_public(user)})
    finally:
        db.close()


@app.post("/api/auth/login")
def login(body: LoginBody, request: Request, response: Response):
    from .auth_rate_limit import check as _rate_check

    _rate_check(request, "login", body.email)
    db = session()
    try:
        ident = (body.email or body.username or "").strip()
        user = db.scalar(select(User).where(User.email == ident.lower())) if ident else None
        if user is None and ident:
            matches = db.scalars(
                select(User).where(func.lower(func.trim(User.display_name)) == ident.lower())
            ).all()
            if len(matches) > 1:
                # Legacy rows from before display names were unique: say so instead of blaming the password.
                raise HTTPException(status_code=409, detail="Several accounts use that name. Sign in with your email.")
            elif len(matches) == 1:
                user = matches[0]
        if not user or not verify_password(body.password, user.password_hash):
            raise HTTPException(status_code=401, detail="Email or password does not match.")
        token = user_token(user.id)
        _cookie(response, token, remember=body.remember)
        from .onboarding import attach_user

        return attach_user(db, user, {"token": token, "user": user_public(user)})
    finally:
        db.close()


@app.post("/api/auth/logout")
def logout(response: Response):
    response.delete_cookie("st_session", path="/")
    response.delete_cookie("st_boot", path="/")
    return {"ok": True}


def _lifetime(db, user_id: int) -> dict:
    from .lifetime import lifetime_stats

    return lifetime_stats(db, user_id)


def _my_avatar(db, user_id: int) -> dict | None:
    """Header avatar (rig-avatars SPEC 1.2/1.5): the active rig's photo + gear, or None (the app draws the badge)."""
    from .rigs_routes import active_rigs, public_rig

    r = active_rigs(db, [user_id]).get(user_id)
    pub = public_rig(r)
    return {"rig_id": r.id, **pub} if r is not None else None


@app.get("/api/me")
def me(request: Request):
    db = session()
    try:
        # grace keeps a revoked guest signed in for the undo window, including a reload.
        # Uploads and other writes use the default and stay 401 as soon as the invite is off.
        user = resolve_user(db, request, grace=True)
        subs = db.scalars(select(Sub).where(Sub.user_id == user.id)).all()
        accepted = [sub for sub in subs if sub.status == "accepted"]
        targets = {sub.target_id for sub in accepted if sub.target_id}
        devices = db.scalars(select(Device).where(Device.user_id == user.id)).all()
        party = engine_stats(engine_subs_for_user(user.id, user.display_name))
        from .onboarding import attach_user

        payload = {
            "user": user_public(user),
            "stats": {
                # DB uploads plus ASIAIR subs sent to party engine stacks (each party stack counts as a field).
                "sub_count": len(accepted) + party["sub_count"],
                "exposure_s": float(sum(sub.exptime or 0 for sub in accepted)) + party["exposure_s"],
                "target_count": len(targets) + party["stacks"],
                "queued": sum(1 for sub in subs if sub.status in {"queued", "solving"}),
            },
            "devices": [{"id": device.id, "name": device.name, "last_seen": device.last_seen.isoformat() if device.last_seen else None} for device in devices],
            "avatar": _my_avatar(db, user.id),
            "lifetime": _lifetime(db, user.id),
        }
        return attach_user(db, user, payload)
    finally:
        db.close()


@app.post("/api/pair-codes")
def create_pair_code(request: Request):
    db = session()
    try:
        user = resolve_user(db, request)
        code = "".join(secrets.choice(PAIR_ALPHABET) for _ in range(8))
        row = PairCode(user_id=user.id, code=code, expires_at=utcnow() + timedelta(minutes=15))
        db.add(row)
        db.commit()
        return {"code": code, "expires_at": row.expires_at.isoformat()}
    finally:
        db.close()


@app.post("/api/pair")
def pair_device(body: PairBody, request: Request):
    from .auth_rate_limit import check as _rate_check

    code = body.code.strip().upper().replace("-", "").replace(" ", "")
    _rate_check(request, "pair", code)
    db = session()
    try:
        code = body.code.strip().upper().replace("-", "").replace(" ", "")
        row = db.scalar(select(PairCode).where(PairCode.code == code, PairCode.used_at.is_(None)))
        if not row or row.expires_at < utcnow():
            raise HTTPException(status_code=400, detail="That pairing code is expired or unknown.")
        token = new_device_token()
        db.add(Device(user_id=row.user_id, name=body.device_name.strip() or "Bridge", token_hash=hash_token(token)))
        row.used_at = utcnow()
        db.commit()
        user = db.get(User, row.user_id)
        return {"token": token, "user": user_public(user)}
    finally:
        db.close()


def _register_bytes(db, user: User, filename: str, data: bytes) -> dict:
    from .engine.seestar import is_stacked_name
    if filename and is_stacked_name(filename):
        raise HTTPException(
            status_code=422,
            detail=f"{Path(filename).name} is a Seestar on-device stack (Stacked_*.fit), not a light frame. Upload the individual Light_*.fit subs.",
        )
    _require_consent(user)
    digest = hashlib.sha256(data).hexdigest()
    existing = db.scalar(select(Sub).where(Sub.sha256 == digest))
    if existing:
        return {"deduped": True, "sub_id": existing.id, "status": existing.status}
    key = f"subs/{digest}.fits"
    put_bytes(key, data, "application/fits")
    sub = Sub(
        user_id=user.id,
        filename=Path(filename).name[-240:],
        sha256=digest,
        size_bytes=len(data),
        object_key=key,
        status="queued",
    )
    db.add(sub)
    db.flush()
    enqueue(db, "solve", sub_id=sub.id)
    db.commit()
    return {"deduped": False, "sub_id": sub.id, "status": "queued"}


@app.post("/api/uploads")
def start_upload(body: UploadStart, request: Request):
    db = session()
    try:
        user = resolve_user(db, request)
        _require_consent(user)
        digest = body.sha256.lower()
        existing = db.scalar(select(Sub).where(Sub.sha256 == digest))
        if existing:
            return {"deduped": True, "sub_id": existing.id, "status": existing.status, "offset": body.size}
        upload = db.scalar(
            select(Upload).where(Upload.user_id == user.id, Upload.sha256 == digest, Upload.completed.is_(False))
        )
        if upload is None:
            upload = Upload(user_id=user.id, filename=Path(body.filename).name[-240:], sha256=digest, size=body.size, received=0)
            db.add(upload)
            db.commit()
            db.refresh(upload)
        return {"deduped": False, "id": upload.id, "offset": upload.received}
    finally:
        db.close()


@app.put("/api/uploads/{upload_id}")
async def append_upload(upload_id: int, request: Request):
    offset = request.headers.get("upload-offset")
    if offset is None:
        raise HTTPException(status_code=400, detail="Send the Upload-Offset header.")
    db = session()
    try:
        user = resolve_user(db, request)
        upload = db.get(Upload, upload_id)
        if not upload or upload.user_id != user.id or upload.completed:
            raise HTTPException(status_code=404, detail="Upload not found.")
        if int(offset) != upload.received:
            raise HTTPException(status_code=409, detail=f"Offset mismatch. Server has {upload.received}.")
        path = get_settings().spool_dir / f"upload-{upload.id}.part"
        cap = 80_000_000
        total = 0
        with path.open("ab") as handle:
            async for chunk in request.stream():
                if not chunk:
                    continue
                room = cap - upload.received - total
                if room <= 0 or len(chunk) > room:
                    raise HTTPException(status_code=413, detail="That file is over 80 MB.")
                handle.write(chunk)
                total += len(chunk)
        upload.received += total
        db.commit()
        return {"offset": upload.received, "complete": upload.received >= upload.size}
    finally:
        db.close()


@app.post("/api/uploads/{upload_id}/complete")
def complete_upload(upload_id: int, request: Request):
    db = session()
    try:
        user = resolve_user(db, request)
        upload = db.get(Upload, upload_id)
        if not upload or upload.user_id != user.id:
            raise HTTPException(status_code=404, detail="Upload not found.")
        path = get_settings().spool_dir / f"upload-{upload.id}.part"
        if not path.exists() or upload.received < upload.size:
            raise HTTPException(status_code=400, detail="The file is still incomplete.")
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != upload.sha256:
            path.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="Checksum does not match. Send the file again.")
        result = _register_bytes(db, user, upload.filename, data)
        upload.completed = True
        db.commit()
        path.unlink(missing_ok=True)
        return result
    finally:
        db.close()


@app.post("/api/uploads/file")
async def upload_simple(request: Request, file: UploadFile = File(...)):
    data = await file.read()
    if len(data) > 80_000_000:
        raise HTTPException(status_code=413, detail="That file is over 80 MB.")
    db = session()
    try:
        user = resolve_user(db, request)
        return _register_bytes(db, user, file.filename or "sub.fits", data)
    finally:
        db.close()


@app.get("/api/targets")
def list_targets():
    db = session()
    try:
        rows = db.scalars(select(Target).order_by(Target.updated_at.desc())).all()
        return {"targets": [target_public(db, target) for target in rows]}
    finally:
        db.close()


@app.get("/api/targets/{target_id}")
def get_target(target_id: int):
    db = session()
    try:
        target = db.get(Target, target_id)
        if not target:
            raise HTTPException(status_code=404, detail="No such field.")
        subs = db.scalars(select(Sub).where(Sub.target_id == target_id).order_by(Sub.created_at.desc())).all()
        return {"target": target_public(db, target), "contributors": contributors(db, target_id), "subs": [sub_public(db, sub) for sub in subs]}
    finally:
        db.close()


@app.get("/api/targets/{target_id}/preview.png")
def preview(target_id: int, version: int | None = None):
    db = session()
    try:
        target = db.get(Target, target_id)
        key = f"previews/{target_id}/v{version}.png" if version else (target.preview_key if target else None)
        if not key:
            raise HTTPException(status_code=404, detail="No preview yet.")
        try:
            payload = get_bytes(key)
        except Exception as exc:
            raise HTTPException(status_code=404, detail="No preview yet.") from exc
        return Response(content=payload, media_type="image/png", headers={"Cache-Control": "no-cache"})
    finally:
        db.close()


@app.get("/api/targets/{target_id}/master.fits")
def master(target_id: int):
    db = session()
    try:
        target = db.get(Target, target_id)
        if not target or not target.master_key:
            raise HTTPException(status_code=404, detail="The master is not ready.")
        filename = f"StackTogether_{target.id}_v{target.stack_version}.fits"
        return Response(
            content=get_bytes(target.master_key),
            media_type="application/fits",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    finally:
        db.close()


@app.get("/api/targets/{target_id}/masters/{channel}/{kind}")
def channel_master(target_id: int, channel: str, kind: str):
    """One filter's master: preview.png or master.fits (see TargetMaster)."""
    from .models import TargetMaster

    if kind not in ("preview.png", "master.fits"):
        raise HTTPException(status_code=404, detail="Unknown file.")
    db = session()
    try:
        row = db.scalar(select(TargetMaster).where(TargetMaster.target_id == target_id, TargetMaster.channel == channel))
        key = (row.preview_key if kind == "preview.png" else row.master_key) if row else None
        if not key:
            raise HTTPException(status_code=404, detail=f"No subs yet for {channel}.")
        if kind == "preview.png":
            return Response(content=get_bytes(key), media_type="image/png", headers={"Cache-Control": "no-cache"})
        return Response(content=get_bytes(key), media_type="application/fits",
                        headers={"Content-Disposition": f'attachment; filename="StackTogether_{target_id}_{channel}_v{row.stack_version}.fits"'})
    finally:
        db.close()


@app.post("/api/targets/{target_id}/follow")
def follow(target_id: int, request: Request):
    db = session()
    try:
        user = resolve_user(db, request)
        target = db.get(Target, target_id)
        if not target:
            raise HTTPException(status_code=404, detail="No such field.")
        existing = db.scalar(select(Follow).where(Follow.user_id == user.id, Follow.target_id == target_id))
        if existing is None:
            db.add(Follow(user_id=user.id, target_id=target_id))
            db.commit()
        return {"following": True}
    finally:
        db.close()


@app.delete("/api/targets/{target_id}/follow")
def unfollow(target_id: int, request: Request):
    db = session()
    try:
        user = resolve_user(db, request)
        existing = db.scalar(select(Follow).where(Follow.user_id == user.id, Follow.target_id == target_id))
        if existing:
            db.delete(existing)
            db.commit()
        return {"following": False}
    finally:
        db.close()


def _sort_ts(value) -> float:
    from .utc_time import epoch

    return epoch(value) or 0.0


@app.get("/api/me/subs")
def my_subs(request: Request, limit: int = 40):
    db = session()
    try:
        user = resolve_user(db, request)
        limit = max(1, min(limit, 200))
        rows = db.scalars(select(Sub).where(Sub.user_id == user.id).order_by(Sub.created_at.desc()).limit(limit)).all()
        merged = [sub_public(db, sub) for sub in rows] + engine_subs_for_user(user.id, user.display_name)
        merged.sort(key=lambda s: _sort_ts(s.get("created_at")), reverse=True)
        return {"subs": merged[:limit]}
    finally:
        db.close()


@app.get("/api/me/sessions")
def my_sessions(request: Request):
    db = session()
    try:
        user = resolve_user(db, request)
        rows = db.scalars(select(Sub).where(Sub.user_id == user.id).order_by(Sub.created_at.desc())).all()
        grouped: dict[tuple, dict] = {}
        for sub in rows:
            day = sub.created_at.date().isoformat() if sub.created_at else ""
            key = (day, sub.target_id)
            bucket = grouped.setdefault(
                key,
                {"date": day, "target_id": sub.target_id, "target_name": None, "sub_count": 0, "accepted": 0, "exposure_s": 0.0},
            )
            bucket["sub_count"] += 1
            if sub.status == "accepted":
                bucket["accepted"] += 1
                bucket["exposure_s"] += sub.exptime or 0
            if sub.target_id and not bucket["target_name"]:
                target = db.get(Target, sub.target_id)
                bucket["target_name"] = target.name if target else None
        return {"sessions": list(grouped.values())}
    finally:
        db.close()


@app.get("/api/me/notifications")
def my_notifications(request: Request):
    db = session()
    try:
        user = resolve_user(db, request)
        rows = db.scalars(select(Notification).where(Notification.user_id == user.id).order_by(Notification.created_at.desc()).limit(30)).all()
        return {
            "notifications": [
                {
                    "id": row.id,
                    "target_id": row.target_id,
                    "title": row.title,
                    "body": row.body,
                    "created_at": row.created_at.isoformat(),
                    "read": row.read_at is not None,
                }
                for row in rows
            ]
        }
    finally:
        db.close()


@app.post("/api/me/notifications/{note_id}/read")
def read_notification(note_id: int, request: Request):
    db = session()
    try:
        user = resolve_user(db, request)
        row = db.get(Notification, note_id)
        if row and row.user_id == user.id:
            row.read_at = utcnow()
            db.commit()
        return {"ok": True}
    finally:
        db.close()


@app.post("/api/push-tokens")
def register_push(body: PushBody, request: Request):
    db = session()
    try:
        user = resolve_user(db, request)
        token = (body.token or "").strip()
        if not token:
            raise HTTPException(status_code=400, detail="Push token is required.")
        existing = db.scalar(select(PushToken).where(PushToken.token == token[:255]))
        if existing is None:
            db.add(PushToken(user_id=user.id, token=token[:255], platform=(body.platform or "unknown")[:20]))
        else:
            existing.user_id = user.id
            existing.platform = (body.platform or "unknown")[:20]
        db.commit()
        return {"ok": True}
    finally:
        db.close()


@app.get("/api/me/notification-prefs")
def get_notification_prefs(request: Request):
    from .push import notification_prefs

    db = session()
    try:
        user = resolve_user(db, request)
        return {"prefs": notification_prefs(user)}
    finally:
        db.close()


@app.patch("/api/me/notification-prefs")
def patch_notification_prefs(body: NotificationPrefsBody, request: Request):
    from .push import apply_notification_prefs, notification_prefs

    db = session()
    try:
        user = resolve_user(db, request)
        apply_notification_prefs(user, body.model_dump())
        db.commit()
        db.refresh(user)
        return {"prefs": notification_prefs(user)}
    finally:
        db.close()


# --- pages ---

def _page_user(request: Request):
    db = session()
    try:
        return resolve_user(db, request, required=False)
    finally:
        db.close()


@app.get("/", response_class=HTMLResponse)
def landing(request: Request):
    db = session()
    try:
        count = db.scalar(select(func.count()).select_from(Target)) or 0
        exposure = db.scalar(select(func.coalesce(func.sum(Target.total_exposure), 0.0))) or 0
        return templates.TemplateResponse(request, "landing.html", {"user": _page_user(request), "fields": count, "hours": exposure / 3600})
    finally:
        db.close()


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request, "auth.html", {"user": None, "mode": "login"})


@app.get("/signup", response_class=HTMLResponse)
def signup_page(request: Request):
    return templates.TemplateResponse(request, "auth.html", {"user": None, "mode": "signup"})


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request):
    # QA RC low 9: the legacy StackTogether dashboard is retired; the host dashboard lives at /host/dashboard.
    user = _page_user(request)
    if os.environ.get("HOST_MODE") == "1" and user:
        return RedirectResponse("/host/dashboard", status_code=302)
    if not user:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(request, "dashboard.html", {"user": user})


@app.get("/fields", response_class=HTMLResponse)
def fields_page(request: Request):
    from .webapp import SPA_SERVED, spa_response
    if SPA_SERVED:
        return spa_response()
    return templates.TemplateResponse(request, "browse.html", {"user": _page_user(request)})


@app.get("/fields/{target_id}", response_class=HTMLResponse)
def field_page(target_id: int, request: Request):
    from .webapp import SPA_SERVED, spa_response
    if SPA_SERVED:
        return spa_response()
    return templates.TemplateResponse(request, "target.html", {"user": _page_user(request), "target_id": target_id})


@app.get("/account", response_class=HTMLResponse)
def account_page(request: Request):
    user = _page_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(request, "account.html", {"user": user})


@app.get("/guide", response_class=HTMLResponse)
def guide_page(request: Request):
    return _guide(request, "GETTING_STARTED.md", "Getting started")


@app.get("/guide/asiair", response_class=HTMLResponse)
def asiair_page(request: Request):
    return _guide(request, "ASIAIR_STORAGE_SETUP.md", "ASIAIR storage")


def _guide(request: Request, filename: str, title: str):
    from .markdown import render_markdown

    docs = Path(__file__).resolve().parents[2] / "docs"
    text = (docs / filename).read_text()
    return templates.TemplateResponse(
        request,
        "guide.html",
        {"user": _page_user(request), "title": title, "body": render_markdown(text)},
    )


if not SPA_SERVED:
    register_pages(app, templates)
