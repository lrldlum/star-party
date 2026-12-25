"""Lifetime profile stats: zero-data, multi-party aggregation, star-average math, and the public card."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.engine.quality import standings

T0 = datetime(2026, 11, 24, 22, 0, tzinfo=timezone.utc)


def _subs_with(member, plan, at=T0, prefix=None, sha_prefix=None):
    """plan: [(stars, minutes_each, count)] -> already-rated accepted records."""
    out, i = {}, 0
    for stars, mins, count in plan:
        for _ in range(count):
            sid = f"{prefix or member}{i:03d}"
            out[sid] = {
                "id": sid,
                "member": member,
                "status": "accepted",
                "received_at": (at + timedelta(minutes=i)).isoformat(),
                "sha256": f"{sha_prefix or prefix or member}-{sid}",
                "header": {"exptime": mins * 60},
                "stars": stars,
                "points": mins * stars,
                "rating": {"fwhm_as": 6.0 - stars * 0.5, "final": True},
            }
            i += 1
    return out


@pytest.fixture()
def api(monkeypatch, tmp_path):
    from app import engine_routes, profile_routes
    from app.db import Base
    from app.models import Party, PartyMember, User, utcnow
    from app.security import user_token

    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(profile_routes, "session", Session)
    monkeypatch.setattr(engine_routes, "stacks_root", lambda: tmp_path)

    db = Session()
    users = [
        User(email="life0@example.com", password_hash="x", display_name="Nova", latitude=12.3, longitude=45.6),
        User(email="life1@example.com", password_hash="x", display_name="Justin"),
        User(email="life2@example.com", password_hash="x", display_name="Marco"),
    ]
    db.add_all(users)
    db.commit()
    nova, justin, marco = users
    hosted = Party(host_user_id=justin.id, status="live", night_label="Tue", vote_closes_at=utcnow())
    joined = Party(host_user_id=marco.id, status="closed", night_label="Sun", vote_closes_at=utcnow())
    db.add_all([hosted, joined])
    db.commit()
    db.add_all([
        PartyMember(party_id=hosted.id, user_id=justin.id, role="host", join_status="active"),
        PartyMember(party_id=hosted.id, user_id=marco.id, join_status="active"),
        PartyMember(party_id=joined.id, user_id=marco.id, role="host", join_status="active"),
        PartyMember(party_id=joined.id, user_id=justin.id, join_status="active"),
        PartyMember(party_id=joined.id, user_id=nova.id, join_status="pending"),
    ])
    db.commit()

    j, m = str(justin.id), str(marco.id)
    tonight = _subs_with(j, [(5, 4, 8), (4, 4, 10), (3, 4, 6)])  # 392 pts, 96 min, avg ★ 4.1
    (tmp_path / "aaaaaa000001").mkdir()
    (tmp_path / "aaaaaa000001" / "manifest.json").write_text(json.dumps(
        {"id": "aaaaaa000001", "party_id": hosted.id, "subs": tonight, "members": {j: {"name": "Justin"}}}
    ))
    older = _subs_with(j, [(5, 10, 6)], at=T0 - timedelta(days=3), prefix="old")  # 300 pts, 60 min, avg ★ 5.0
    older_m = _subs_with(m, [(3, 10, 3)], at=T0 - timedelta(days=3), prefix="mz")
    (tmp_path / "bbbbbb000002").mkdir()
    (tmp_path / "bbbbbb000002" / "manifest.json").write_text(json.dumps(
        {"id": "bbbbbb000002", "party_id": joined.id, "subs": {**older, **older_m},
         "members": {j: {"name": "Justin"}, m: {"name": "Marco"}}}
    ))

    app = FastAPI()
    app.include_router(profile_routes.router)
    client = TestClient(app)
    auth = {
        "Nova": {"Authorization": f"Bearer {user_token(nova.id)}"},
        "Justin": {"Authorization": f"Bearer {user_token(justin.id)}"},
        "Marco": {"Authorization": f"Bearer {user_token(marco.id)}"},
    }
    yield client, auth, {"nova": nova.id, "justin": justin.id, "marco": marco.id}, tmp_path
    db.close()


def test_lifetime_requires_sign_in(api):
    client, _auth, ids, _root = api
    assert client.get("/api/me/lifetime").status_code == 401
    assert client.get(f"/api/users/{ids['justin']}/profile").status_code == 401


def test_zero_data_user_is_all_zeros(api):
    client, auth, ids, _root = api
    body = client.get("/api/me/lifetime", headers=auth["Nova"]).json()
    assert body["points"] == 0
    assert body["avg_stars"] is None
    assert body["minutes"] == 0
    assert body["accepted_frames"] == 0
    assert body["parties_joined"] == 0  # pending join does not count
    assert body["parties_hosted"] == 0
    card = client.get(f"/api/users/{ids['nova']}/profile", headers=auth["Justin"]).json()
    assert card["user"] == {"id": ids["nova"], "display_name": "Nova"}
    assert card["lifetime"]["points"] == 0
    dumped = json.dumps(card)
    assert "latitude" not in dumped and "longitude" not in dumped
    assert "email" not in dumped and "life0@example.com" not in dumped


def test_multi_party_aggregation_and_star_average(api):
    client, auth, ids, _root = api
    body = client.get("/api/me/lifetime", headers=auth["Justin"]).json()
    # Party 1: 392 pts / 96 min. Party 2: 6 × 10 min × ★5 = 300 pts / 60 min.
    assert body["points"] == 392 + 300
    assert body["minutes"] == 96.0 + 60.0
    assert body["rated_minutes"] == 156.0
    assert body["accepted_frames"] == 24 + 6
    assert body["avg_stars"] == round((392 + 300) / 156.0, 1)  # 4.4
    assert body["parties_joined"] == 2
    assert body["parties_hosted"] == 1
    marco = client.get("/api/me/lifetime", headers=auth["Marco"]).json()
    assert marco["points"] == 90  # 3 × 10 min × ★3
    assert marco["avg_stars"] == 3.0
    assert marco["parties_hosted"] == 1
    assert marco["parties_joined"] == 2
    card = client.get(f"/api/users/{ids['justin']}/profile", headers=auth["Marco"]).json()
    assert card["lifetime"]["points"] == body["points"]
    assert card["lifetime"]["avg_stars"] == body["avg_stars"]


def test_star_average_is_points_over_rated_minutes():
    justin = _subs_with("4", [(5, 4, 8), (4, 4, 10), (3, 4, 6)])
    rows = standings([{"subs": justin, "members": {"4": {"name": "Justin"}}}])
    assert rows[0]["points"] == 392
    assert rows[0]["minutes"] == 96.0
    assert rows[0]["avg_stars"] == 4.1
    mixed = {**_subs_with("4", [(5, 10, 1)], prefix="a"), **_subs_with("4", [(3, 10, 1)], prefix="b")}
    row = standings([{"subs": mixed, "members": {}}])[0]
    assert row["points"] == 80
    assert row["avg_stars"] == 4.0  # (50 + 30) / 20


def test_same_file_counts_once_across_parties(api):
    client, auth, _ids, root = api
    first = json.loads((root / "aaaaaa000001" / "manifest.json").read_text())
    second = json.loads((root / "bbbbbb000002" / "manifest.json").read_text())
    sid = next(iter(first["subs"]))
    dup_id = next(k for k, rec in second["subs"].items() if rec["member"] == first["subs"][sid]["member"])
    second["subs"][dup_id]["sha256"] = first["subs"][sid]["sha256"]
    (root / "bbbbbb000002" / "manifest.json").write_text(json.dumps(second))
    body = client.get("/api/me/lifetime", headers=auth["Justin"]).json()
    dropped = first["subs"][sid]
    assert body["accepted_frames"] == 24 + 6 - 1
    assert body["points"] == 692 - int(dropped["points"])
    assert body["minutes"] == 156.0 - (dropped["header"]["exptime"] / 60.0)


def test_unknown_member_profile_is_404(api):
    client, auth, _ids, _root = api
    assert client.get("/api/users/99999/profile", headers=auth["Justin"]).status_code == 404
