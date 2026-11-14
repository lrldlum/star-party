"""Star Party membership in the database: leaving keeps subs by default, opt-out withdraws them."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app import models
from app.models import Job, Party, PartyMember, PartyMessage, Sub, Target, User, utcnow
from app.party_logic import join_party, leave_party


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False, future=True)() as session:
        yield session


def _setup(db):
    host = User(email="j@example.com", password_hash="x", display_name="Justin")
    amy = User(email="a@example.com", password_hash="x", display_name="Amy")
    target = Target(name="M42", center_ra=83.82, center_dec=-5.39)
    db.add_all([host, amy, target])
    db.commit()
    party = Party(host_user_id=host.id, status="live", night_label="Nov 14", vote_closes_at=utcnow(),
                  target_id=target.id, created_at=utcnow() - timedelta(hours=1))
    db.add(party)
    db.commit()
    subs = []
    for i, user in enumerate([host, amy, amy, amy]):
        subs.append(Sub(user_id=user.id, target_id=target.id, filename=f"s{i}.fits", sha256=f"{i:064d}",
                        size_bytes=1, object_key=f"k{i}", status="accepted"))
    # One of Amy's subs predates the party: it is not "her party subs".
    old = Sub(user_id=amy.id, target_id=target.id, filename="old.fits", sha256="f" * 64, size_bytes=1,
              object_key="old", status="accepted", created_at=utcnow() - timedelta(days=3))
    db.add_all(subs + [old])
    db.commit()
    return host, amy, party, target, old


def test_leave_keeps_subs_by_default(db):
    host, amy, party, target, _ = _setup(db)
    join_party(db, party, amy)
    result = leave_party(db, party, amy)
    assert result["subs_on_leave"] == "kept" and result["withdrawn"] == 0 and result["kept"] == 3
    statuses = db.scalars(select(Sub.status).where(Sub.user_id == amy.id)).all()
    assert statuses == ["accepted"] * 4
    assert db.scalar(select(Job).where(Job.kind == "stack")) is None  # no restack needed
    member = db.scalar(select(PartyMember).where(PartyMember.user_id == amy.id))
    assert member.left_at is not None and member.subs_on_leave == "kept"
    msg = db.scalars(select(PartyMessage.body)).all()[-1]
    assert "stay in the stack" in msg


def test_leave_with_opt_out_withdraws_party_subs_and_restacks(db):
    host, amy, party, target, old = _setup(db)
    join_party(db, party, amy)
    result = leave_party(db, party, amy, remove_subs=True)
    assert result["subs_on_leave"] == "withdrawn" and result["withdrawn"] == 3
    rows = db.scalars(select(Sub).where(Sub.user_id == amy.id)).all()
    assert sorted(s.status for s in rows) == ["accepted", "withdrawn", "withdrawn", "withdrawn"]
    assert db.get(Sub, old.id).status == "accepted"  # pre-party sub untouched
    assert db.scalars(select(Sub.status).where(Sub.user_id == host.id)).all() == ["accepted"]
    job = db.scalar(select(Job).where(Job.kind == "stack"))
    assert job is not None and job.target_id == target.id
    # Rejoining does not resurrect withdrawn subs.
    join_party(db, party, amy)
    assert db.scalar(select(PartyMember).where(PartyMember.user_id == amy.id)).left_at is None
    assert sum(s.status == "withdrawn" for s in db.scalars(select(Sub).where(Sub.user_id == amy.id))) == 3
