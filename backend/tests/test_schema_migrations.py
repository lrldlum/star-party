"""Numbered migrations stay linear, on a fresh database and on a #90 database."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, text

from app.db import POSTGRES_MIGRATIONS, _sqlite_patch
from app.models import Party

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def _numbers(names: list[str]) -> list[int]:
    return [int(name.split("_", 1)[0]) for name in names]


def test_migration_numbers_are_unique_and_linear():
    files = sorted(path.name for path in MIGRATIONS.glob("*.sql"))
    numbers = _numbers(files)
    assert numbers == list(range(numbers[0], numbers[0] + len(numbers)))
    assert _numbers(list(POSTGRES_MIGRATIONS)) == numbers
    assert files == list(POSTGRES_MIGRATIONS)
    assert "003_target_match_radius.sql" in files
    assert "003_party_reference_snapshot.sql" not in files
    assert "003_mosaic.sql" not in files


def test_fresh_database_has_the_target_match_column():
    engine = create_engine("sqlite://")
    from app.db import Base

    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        _sqlite_patch(conn)
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(parties)")).fetchall()}
    assert "target_match_radius_deg" in cols
    assert "target_match_radius_deg" in Party.__table__.columns


def test_existing_dec13_database_gains_the_column_and_keeps_its_rows():
    """A database from integration/windows-dec13 has every table, and no target_match_radius_deg."""
    from datetime import datetime, timezone

    from app.db import Base

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    when = datetime(2026, 12, 13, tzinfo=timezone.utc).isoformat()
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO users (email, password_hash, display_name, share_consent, created_at) "
            "VALUES ('host@example.com', 'x', 'Host', 0, :when)"
        ), {"when": when})
        conn.execute(text(
            "INSERT INTO parties (host_user_id, status, night_label, vote_closes_at, name, target_label, created_at) "
            "VALUES (1, 'voting', 'Dec 13', :when, 'Orion night', 'M42', :when)"
        ), {"when": when})
        conn.execute(text("ALTER TABLE parties DROP COLUMN target_match_radius_deg"))
        before = {row[1] for row in conn.execute(text("PRAGMA table_info(parties)")).fetchall()}
        assert "target_match_radius_deg" not in before
        _sqlite_patch(conn)
        _sqlite_patch(conn)
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(parties)")).fetchall()}
        row = conn.execute(text(
            "SELECT name, target_label, target_match_radius_deg FROM parties WHERE name = 'Orion night'"
        )).one()
    assert "target_match_radius_deg" in cols
    assert row[0] == "Orion night" and row[1] == "M42" and row[2] is None
