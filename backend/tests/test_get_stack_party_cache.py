"""QA b856fcc (info): GET /api/stacks/{id} is what phones poll. It opened a database session per poll to check
whether the party ended (for the raw-retention date). Now cached per party for PARTY_END_TTL_S.
Fails on b856fcc: two polls opened two sessions."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

from app import db as DB
from app import engine_routes as ER


def test_party_end_is_cached_per_party(monkeypatch):
    opened = []
    closed_at = datetime(2026, 11, 25, 4, tzinfo=timezone.utc)

    class FakeDB:
        def get(self, _model, pid):
            return SimpleNamespace(status="closed", closed_at=closed_at)

    @contextmanager
    def fake_session():
        opened.append(1)
        yield FakeDB()

    monkeypatch.setattr(DB, "session", fake_session)
    if hasattr(ER, "_party_end_cache"):
        ER._party_end_cache.clear()
    for _ in range(5):
        assert ER._party_end(901) == (True, closed_at)
    assert len(opened) == 1
    ER._party_end(902)
    assert len(opened) == 2  # per party
    if hasattr(ER, "PARTY_END_TTL_S"):
        monkeypatch.setattr(ER, "PARTY_END_TTL_S", 0.0)
        ER._party_end(901)
        assert len(opened) == 3  # expires
