from __future__ import annotations

import threading

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def _engine():
    return create_engine(get_settings().database_url, pool_pre_ping=True, future=True)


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
    ("parties", "latitude", "FLOAT"),
    ("parties", "longitude", "FLOAT"),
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
)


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
    conn.execute(text("ALTER TABLE parties ADD COLUMN IF NOT EXISTS latitude DOUBLE PRECISION"))
    conn.execute(text("ALTER TABLE parties ADD COLUMN IF NOT EXISTS longitude DOUBLE PRECISION"))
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
    conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_party_messages_client ON party_messages (party_id, user_id, client_id) WHERE client_id IS NOT NULL"))


def _sqlite_patch(conn) -> None:
    for table, column, typ in _SQLITE_COLUMNS:
        try:
            rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
        except Exception:
            continue
        have = {row[1] for row in rows}
        if column not in have:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {typ}"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_subs_channel ON subs (channel)"))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_party_messages_client "
        "ON party_messages (party_id, user_id, client_id) WHERE client_id IS NOT NULL"
    ))


def session():
    if SessionLocal is None:
        init_db()
    return SessionLocal()
