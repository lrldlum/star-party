from __future__ import annotations

import asyncio
import threading

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import get_settings, require_database_url


class Base(DeclarativeBase):
    pass


def _engine():
    url = require_database_url(get_settings().database_url)
    kwargs = {}
    if str(url).startswith("sqlite"):
        kwargs["connect_args"] = {"timeout": 5}
    engine = create_engine(url, pool_pre_ping=True, future=True, **kwargs)
    if str(url).startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _busy_timeout(dbapi_conn, _record):
            cursor = dbapi_conn.cursor()
            try:
                # A party starting all at once holds the lock for a few seconds.
                # 2 s turned those first uploads into 503. 5 s lets them wait.
                cursor.execute("PRAGMA busy_timeout=5000")
            finally:
                cursor.close()
    return engine


def is_db_locked(exc: BaseException) -> bool:
    """A temporary sqlite or file-table failure. The client should retry, never see a 500."""
    import errno

    if isinstance(exc, OSError) and getattr(exc, "errno", None) in {errno.EMFILE, errno.ENFILE}:
        return True
    text_ = str(exc).lower()
    return (
        "database is locked" in text_
        or "database is busy" in text_
        or "unable to open database file" in text_
        or "too many open files" in text_
    )


class DbBusyMiddleware:
    """sqlite 'database is locked' retries briefly, then 503. Never a 500."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        from fastapi.responses import JSONResponse
        seen_body = False
        started = False

        async def watching_receive():
            nonlocal seen_body
            message = await receive()
            if message.get("type") == "http.request" and (
                message.get("body") or not message.get("more_body", True)
            ):
                seen_body = True
            return message

        async def watching_send(message):
            nonlocal started
            if message.get("type") == "http.response.start":
                started = True
            await send(message)

        for attempt in range(3):
            try:
                await self.app(scope, watching_receive, watching_send)
                return
            except Exception as exc:
                if not is_db_locked(exc):
                    raise
                # The body can only be read once. After that, answer 503 and do not run the app again.
                if seen_body or started or attempt == 2:
                    if not started:
                        try:
                            from host.core.busy_log import log_busy
                            log_busy(str(exc), path=str(scope.get("path") or ""))
                        except Exception:
                            pass
                        response = JSONResponse(
                            {"detail": "The host is busy. Retrying."},
                            status_code=503,
                            headers={"Retry-After": "2"},
                        )
                        await response(scope, receive, send)
                    return
                await asyncio.sleep(0.05 * (attempt + 1))


_engine_obj = None
SessionLocal = None
_init_lock = threading.Lock()


def init_db() -> None:
    global _engine_obj, SessionLocal
    from . import models  # noqa: F401

    # Two callers (a test finishing and the next one starting) used to both
    # pass create_all's "does this table exist?" check and one then died with
    # "table users already exists".
    with _init_lock:
        settings = get_settings()
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.spool_dir.mkdir(parents=True, exist_ok=True)
        settings.cache_dir.mkdir(parents=True, exist_ok=True)
        _engine_obj = _engine()
        SessionLocal = sessionmaker(bind=_engine_obj, expire_on_commit=False, future=True)
        Base.metadata.create_all(_engine_obj)
    with _engine_obj.begin() as conn:
        _patch_schema(conn, settings.database_url)
    try:
        from .party_logic import backfill_party_names

        with SessionLocal() as db:
            backfill_party_names(db)
    except Exception:
        pass


# Columns added after the first release. Postgres keeps ADD COLUMN IF NOT EXISTS.
# SQLite has no IF NOT EXISTS on ALTER TABLE, so host mode inspects PRAGMA table_info.
# DOUBLE PRECISION and TIMESTAMP WITH TIME ZONE appear only in the Postgres statements.
_SQLITE_COLUMNS = (
    ("users", "latitude", "FLOAT"),
    ("users", "longitude", "FLOAT"),
    ("users", "bortle", "INTEGER"),
    ("users", "bortle_source", "VARCHAR(16)"),
    ("users", "bortle_manual", "INTEGER"),
    ("users", "sqm", "FLOAT"),
    ("users", "sqm_measured_at", "DATETIME"),
    ("users", "sqm_device", "VARCHAR(80)"),
    ("users", "bortle_latitude", "FLOAT"),
    ("users", "bortle_longitude", "FLOAT"),
    ("users", "ecosystem_id", "VARCHAR(32)"),
    ("parties", "latitude", "FLOAT"),
    ("parties", "longitude", "FLOAT"),
    ("parties", "discovery_radius_miles", "INTEGER"),
    ("parties", "reference_fov_width", "FLOAT"),
    ("parties", "reference_fov_height", "FLOAT"),
    ("parties", "target_match_radius_deg", "FLOAT"),
    ("parties", "site_name", "VARCHAR(80)"),
    ("parties", "elevation_m", "FLOAT"),
    ("party_members", "session_bortle", "INTEGER"),
    ("targets", "previous_preview_key", "VARCHAR(240)"),
    ("subs", "channel", "VARCHAR(8)"),
    ("party_members", "last_read_message_id", "INTEGER"),
    ("parties", "target_label", "VARCHAR(160)"),
    ("parties", "name", "VARCHAR(80)"),
    ("party_messages", "client_id", "VARCHAR(64)"),
    ("rigs", "photo_key", "VARCHAR(240)"),
    ("rigs", "photo_hash", "VARCHAR(64)"),
    ("rigs", "photo_blurhash", "VARCHAR(64)"),
    ("rigs", "photo_updated_at", "DATETIME"),
    ("devices", "expires_at", "DATETIME"),
    ("devices", "invite_id", "VARCHAR(32)"),
    # Phase 2 party access, vote policy, and member roles (Dec 2026).
    ("parties", "visibility", "VARCHAR(16) NOT NULL DEFAULT 'public'"),
    ("parties", "session_starts_at", "DATETIME"),
    ("parties", "session_ends_at", "DATETIME"),
    ("parties", "max_rigs", "INTEGER NOT NULL DEFAULT 12"),
    ("parties", "join_approval", "INTEGER NOT NULL DEFAULT 0"),
    ("parties", "voting_policy", "TEXT"),
    ("parties", "acquisition_policy", "TEXT"),
    ("parties", "export_policy", "TEXT"),
    ("parties", "tie_break", "VARCHAR(24) NOT NULL DEFAULT 'votes'"),
    ("parties", "remote_control", "INTEGER NOT NULL DEFAULT 0"),
    ("parties", "max_spectators", "INTEGER NOT NULL DEFAULT 25"),
    ("parties", "waitlist_enabled", "INTEGER NOT NULL DEFAULT 0"),
    ("parties", "cohost_can_approve", "INTEGER NOT NULL DEFAULT 1"),
    ("party_members", "role", "VARCHAR(16) NOT NULL DEFAULT 'contributor'"),
    ("party_members", "terms_accepted_at", "DATETIME"),
    ("party_members", "join_status", "VARCHAR(16) NOT NULL DEFAULT 'active'"),
    ("parties", "close_reason", "VARCHAR(16)"),
    ("parties", "activity_at", "DATETIME"),
    ("parties", "ingest_selected", "INTEGER NOT NULL DEFAULT 0"),
    ("parties", "status_before_close", "VARCHAR(16)"),
    ("party_members", "filter_goals", "TEXT"),
    # Co-host heartbeat, failover, and replica revision (Dec 2026).
    ("parties", "host_heartbeat_at", "DATETIME"),
    ("parties", "heartbeat_timeout_s", "INTEGER"),
    ("parties", "acting_host_user_id", "INTEGER"),
    ("parties", "failover_at", "DATETIME"),
    ("parties", "failover_reason", "VARCHAR(16)"),
    ("parties", "replica_revision", "INTEGER NOT NULL DEFAULT 0"),
    ("parties", "replica_updated_at", "DATETIME"),
    ("party_members", "last_heartbeat_at", "DATETIME"),
    ("parties", "host_mode", "VARCHAR(16) NOT NULL DEFAULT 'pc'"),
    ("parties", "max_members", "INTEGER"),
    ("parties", "spectator_token_hash", "VARCHAR(64)"),
    ("parties", "spectator_token", "VARCHAR(80)"),
    ("users", "notify_join_requests", "INTEGER NOT NULL DEFAULT 1"),
    ("users", "notify_party_reminders", "INTEGER NOT NULL DEFAULT 1"),
    ("users", "notify_stalled_rigs", "INTEGER NOT NULL DEFAULT 1"),
)


# Linear schema scripts. 003 is the target-match radius from the catalog work.
# The equipment snapshot script that also wanted number 003 was not included:
# live view does not read reference_fov_snapshotted.
POSTGRES_MIGRATIONS = (
    "002_phase2_party_access.sql",
    "003_target_match_radius.sql",
    "004_party_lifecycle.sql",
    "005_party_status_before_close.sql",
    "006_filter_goals.sql",
    "007_rig_filter_goals.sql",
    "008_cohost_failover.sql",
    "009_mobile_2p_host.sql",
    "010_ecosystem_onboarding.sql",
    "011_spectator_link.sql",
    "012_club_nights_rsvp_push.sql",
    "013_party_pins.sql",
)


def _apply_sql_file(conn, name: str) -> None:
    """Run one migration script. Comments are dropped. Each statement ends with a semicolon."""
    from pathlib import Path

    raw = (Path(__file__).resolve().parent.parent / "migrations" / name).read_text(encoding="utf-8")
    lines = [line for line in raw.splitlines() if not line.strip().startswith("--")]
    for statement in "\n".join(lines).split(";"):
        statement = statement.strip()
        if statement:
            conn.execute(text(statement))


def _patch_schema(conn, database_url: str) -> None:
    if str(database_url).startswith("sqlite"):
        _sqlite_patch(conn)
        return
    conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS latitude DOUBLE PRECISION"))
    conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS longitude DOUBLE PRECISION"))
    conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS bortle INTEGER"))
    conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS bortle_source VARCHAR(16)"))
    conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS bortle_manual INTEGER"))
    conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS sqm DOUBLE PRECISION"))
    conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS sqm_measured_at TIMESTAMP WITH TIME ZONE"))
    conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS sqm_device VARCHAR(80)"))
    conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS bortle_latitude DOUBLE PRECISION"))
    conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS bortle_longitude DOUBLE PRECISION"))
    conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS ecosystem_id VARCHAR(32)"))
    conn.execute(text("ALTER TABLE parties ADD COLUMN IF NOT EXISTS latitude DOUBLE PRECISION"))
    conn.execute(text("ALTER TABLE parties ADD COLUMN IF NOT EXISTS longitude DOUBLE PRECISION"))
    conn.execute(text("ALTER TABLE parties ADD COLUMN IF NOT EXISTS discovery_radius_miles INTEGER"))
    conn.execute(text("ALTER TABLE parties ADD COLUMN IF NOT EXISTS reference_fov_width DOUBLE PRECISION"))
    conn.execute(text("ALTER TABLE parties ADD COLUMN IF NOT EXISTS reference_fov_height DOUBLE PRECISION"))
    conn.execute(text("ALTER TABLE parties ADD COLUMN IF NOT EXISTS target_match_radius_deg DOUBLE PRECISION"))
    conn.execute(text("ALTER TABLE parties ADD COLUMN IF NOT EXISTS site_name VARCHAR(80)"))
    conn.execute(text("ALTER TABLE parties ADD COLUMN IF NOT EXISTS elevation_m DOUBLE PRECISION"))
    conn.execute(text("ALTER TABLE party_members ADD COLUMN IF NOT EXISTS session_bortle INTEGER"))
    conn.execute(text("ALTER TABLE targets ADD COLUMN IF NOT EXISTS previous_preview_key VARCHAR(240)"))
    conn.execute(text("ALTER TABLE subs ADD COLUMN IF NOT EXISTS channel VARCHAR(8)"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_subs_channel ON subs (channel)"))
    # Party chat unread tracking (Nov 21 2026).
    conn.execute(text("ALTER TABLE party_members ADD COLUMN IF NOT EXISTS last_read_message_id INTEGER"))
    # Many parties, any target, host can change it (Nov 21 2026). Nullable: old rows keep working.
    conn.execute(text("ALTER TABLE parties ADD COLUMN IF NOT EXISTS target_label VARCHAR(160)"))
    # Party names (Nov 22 2026); existing parties get "<target> · <date>" below.
    conn.execute(text("ALTER TABLE parties ADD COLUMN IF NOT EXISTS name VARCHAR(80)"))
    # Chat: client message id, so a resend after a reconnect is stored once (Nov 22 2026).
    conn.execute(text("ALTER TABLE party_messages ADD COLUMN IF NOT EXISTS client_id VARCHAR(64)"))
    # Rig photos as avatars (rig-avatars SPEC 1.5, Nov 24 2026). Nullable: rigs without a photo show the badge.
    for col, typ in (("photo_key", "VARCHAR(240)"), ("photo_hash", "VARCHAR(64)"), ("photo_blurhash", "VARCHAR(64)"),
                     ("photo_updated_at", "TIMESTAMP WITH TIME ZONE")):
        conn.execute(text(f"ALTER TABLE rigs ADD COLUMN IF NOT EXISTS {col} {typ}"))
    conn.execute(text("ALTER TABLE devices ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP WITH TIME ZONE"))
    conn.execute(text("ALTER TABLE devices ADD COLUMN IF NOT EXISTS invite_id VARCHAR(32)"))
    conn.execute(text("ALTER TABLE parties ADD COLUMN IF NOT EXISTS spectator_token_hash VARCHAR(64)"))
    conn.execute(text("ALTER TABLE parties ADD COLUMN IF NOT EXISTS spectator_token VARCHAR(80)"))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_parties_spectator_token_hash "
        "ON parties (spectator_token_hash) WHERE spectator_token_hash IS NOT NULL"
    ))
    conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_party_messages_client ON party_messages (party_id, user_id, client_id) WHERE client_id IS NOT NULL"))
    # Numbered scripts run in order. SQLite uses the matching column list above.
    for name in POSTGRES_MIGRATIONS:
        _apply_sql_file(conn, name)


def _sqlite_add(conn, statement: str) -> None:
    """One statement of its own. A later failure must not roll back a column that already landed."""
    nested = conn.begin_nested()
    try:
        conn.execute(text(statement))
        nested.commit()
    except Exception:
        nested.rollback()
        raise


def _sqlite_patch(conn) -> None:
    for table, column, typ in _SQLITE_COLUMNS:
        try:
            rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
        except Exception:
            continue
        have = {row[1] for row in rows}
        if column not in have:
            try:
                _sqlite_add(conn, f"ALTER TABLE {table} ADD COLUMN {column} {typ}")
            except Exception:
                continue
    try:
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_subs_channel ON subs (channel)"))
    except Exception:
        pass
    try:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_party_messages_client "
            "ON party_messages (party_id, user_id, client_id) WHERE client_id IS NOT NULL"
        ))
    except Exception:
        pass
    conn.execute(text(
        "CREATE TABLE IF NOT EXISTS vote_vetoes ("
        "id INTEGER PRIMARY KEY, party_id INTEGER NOT NULL, user_id INTEGER NOT NULL, "
        "nomination_id INTEGER NOT NULL, reason VARCHAR(500) NOT NULL, created_at DATETIME)"
    ))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_vote_vetoes_party ON vote_vetoes (party_id)"))
    conn.execute(text(
        "CREATE TABLE IF NOT EXISTS framing_locks ("
        "id INTEGER PRIMARY KEY, party_id INTEGER NOT NULL, version INTEGER NOT NULL, "
        "ra FLOAT NOT NULL, dec FLOAT NOT NULL, reference_field VARCHAR(160) NOT NULL, "
        "rotation_deg FLOAT NOT NULL DEFAULT 0, mosaic_tile VARCHAR(80), filters_json TEXT NOT NULL DEFAULT '[]', "
        "note VARCHAR(500), created_by INTEGER, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "UNIQUE (party_id, version))"
    ))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_framing_locks_party ON framing_locks (party_id)"))
    try:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_parties_spectator_token_hash "
            "ON parties (spectator_token_hash) WHERE spectator_token_hash IS NOT NULL"
        ))
    except Exception:
        pass
    conn.execute(text(
        "CREATE TABLE IF NOT EXISTS party_rsvps ("
        "id INTEGER PRIMARY KEY, party_id INTEGER NOT NULL, user_id INTEGER NOT NULL, "
        "created_at DATETIME, UNIQUE (party_id, user_id))"
    ))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_party_rsvps_party ON party_rsvps (party_id)"))
    conn.execute(text(
        "CREATE TABLE IF NOT EXISTS push_dispatches ("
        "id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind VARCHAR(32) NOT NULL, "
        "dedupe_key VARCHAR(160) NOT NULL, created_at DATETIME, "
        "UNIQUE (user_id, kind, dedupe_key))"
    ))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_push_dispatches_user ON push_dispatches (user_id)"))
    conn.execute(text(
        "CREATE TABLE IF NOT EXISTS party_pins ("
        "id INTEGER PRIMARY KEY, party_id INTEGER NOT NULL, user_id INTEGER NOT NULL, "
        "x FLOAT NOT NULL, y FLOAT NOT NULL, note VARCHAR(140) NOT NULL, author VARCHAR(80) NOT NULL, "
        "color VARCHAR(16), icon VARCHAR(16), pinned INTEGER NOT NULL DEFAULT 0, ttl_s INTEGER, "
        "created_at DATETIME, deleted_at DATETIME)"
    ))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_party_pins_party ON party_pins (party_id)"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_party_pins_user ON party_pins (user_id)"))


def session():
    if SessionLocal is None:
        init_db()
    return SessionLocal()
