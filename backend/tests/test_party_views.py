import io

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app import engine_routes
from app.engine.session import StackSession
from app.models import PartyMember, User, utcnow
from test_live_party_accumulator import record_sub
from test_party_multi import env  # noqa: F401


@pytest.fixture
def views(env, monkeypatch):
    _, party_id, auth, session, root = env
    monkeypatch.setattr("app.db.session", session)
    monkeypatch.setenv("PARTY_ACCUMULATOR_ENABLED", "true")
    with session() as db:
        users = {user.display_name: user.id for user in db.query(User).all()}
        db.add(PartyMember(party_id=party_id, user_id=users["Amy"]))
        db.add(PartyMember(party_id=party_id, user_id=users["Eve"], join_status="pending"))
        db.commit()
    host, amy = str(users["Justin"]), str(users["Amy"])
    stack_id = "123abcdef"
    stack = StackSession.create(root / stack_id, session_id=stack_id, party_id=party_id,
                                live={"write_outputs": False}, integration={"weighting": "uniform"})
    stack.join(host, host=True)
    stack.join(amy)
    stack.join(str(users["Eve"]))  # Pending in the party despite a stale active engine membership.
    # Same contributor on two rigs, a filter change on one rig, and disjoint RGB planes at one pixel.
    for sid, member, value, optical_filter, channel in (
        ("a", host, 10, "L-eXtreme", "color"),
        ("b", host, 20, "L-eXtreme", "color"),
        ("c", amy, 30, "UV/IR cut", "color"),
        ("d", host, 40, "UV/IR cut", "color"),
        ("e", host, 50, "H-alpha", "Ha"),
    ):
        frame = np.full((12, 16, 3), value, dtype=np.float32)
        frame[0, 0] = np.nan
        if sid == "c":
            frame[0, 1, :2] = np.nan
            frame[0, 2] = np.nan
        elif channel == "color":
            frame[0, 1, 2] = np.nan
        record_sub(stack, sid, member, frame, 1, channel=channel)
        with stack._locked():
            stack.m["subs"][sid]["header"]["filter_name"] = optical_filter
            if sid in ("d", "e"):
                stack.m["subs"][sid]["rig"] = "rig-a"

    app = FastAPI()
    app.include_router(engine_routes.router)
    with TestClient(app) as client:
        yield client, f"/api/stacks/{stack_id}/views", auth, stack, session


def _array(response):
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    return np.load(io.BytesIO(response.content), allow_pickle=False)


def test_party_view_auth_and_personal_isolation(views):
    client, url, auth, stack, session = views
    for view in ("global", "personal", "coverage"):
        assert client.get(f"{url}/{view}").status_code == 401
        assert client.get(f"{url}/{view}", headers=auth["Eve"]).status_code == 403

    host = client.get(f"{url}/personal", headers=auth["Justin"])
    assert host.headers["cache-control"] == "private, no-store"
    assert host.json() == {"fallback": False, "masters": [
        {"rig": "rig-a", "filter": "h-alpha", "channel": "Ha", "subs": 1},
        {"rig": "rig-a", "filter": "l-extreme", "channel": "color", "subs": 1},
        {"rig": "rig-a", "filter": "uv/ir cut", "channel": "color", "subs": 1},
        {"rig": "rig-b", "filter": "l-extreme", "channel": "color", "subs": 1},
    ]}
    amy = client.get(f"{url}/personal", headers=auth["Amy"])
    assert amy.json()["masters"] == [{"rig": "rig-c", "filter": "uv/ir cut", "channel": "color", "subs": 1}]
    for who, other_rig in (("Justin", "rig-c"), ("Amy", "rig-a")):
        response = client.get(f"{url}/personal", headers=auth[who], params={
            "format": "npy", "rig": other_rig, "channel": "color", "filter": "uv/ir cut", "member": "1",
        })
        assert response.status_code == 404

    # A stale engine membership cannot restore party access after leaving.
    with session() as db:
        row = db.query(PartyMember).filter_by(party_id=stack.m["party_id"], join_status="active").all()
        for member in row:
            member.left_at = utcnow()
        db.commit()
    assert client.get(f"{url}/personal", headers=auth["Amy"]).status_code == 403


def test_party_view_arrays_and_preview(views):
    client, url, auth, stack, _ = views
    headers = auth["Justin"]
    global_master = _array(client.get(f"{url}/global?format=npy", headers=headers))
    assert global_master.shape == (12, 16, 3) and global_master.dtype == np.float32
    np.testing.assert_allclose(global_master[5, 5], [25, 25, 25])

    coverage = _array(client.get(f"{url}/coverage?format=npy", headers=headers))
    assert coverage.shape == (12, 16) and coverage.dtype == np.int32
    np.testing.assert_array_equal(coverage[0, :4], [0, 2, 1, 2])
    assert coverage.max() == 2
    mono = _array(client.get(f"{url}/coverage?channel=Ha&format=npy", headers=headers))
    np.testing.assert_array_equal(mono[0, :4], [0, 1, 1, 1])

    personal = _array(client.get(f"{url}/personal", headers=headers, params={
        "format": "npy", "rig": "rig-a", "channel": "Ha", "filter": "h-alpha",
    }))
    assert personal.shape == (12, 16) and personal.dtype == np.float32
    assert personal[5, 5] == pytest.approx(50)

    response = client.get(f"{url}/coverage", headers=headers)
    assert response.headers["content-type"] == "image/png"
    preview = Image.open(io.BytesIO(response.content))
    assert preview.size == (16, 12) and preview.mode == "L"
    np.testing.assert_array_equal(np.array(preview)[0, :4], [0, 255, 128, 255])

    stack.set_excluded(next(mid for mid, member in stack.m["members"].items() if not member["host"]),
                       True, by=next(mid for mid, member in stack.m["members"].items() if member["host"]))
    assert _array(client.get(f"{url}/coverage?format=npy", headers=headers)).max() == 1
    assert len(client.get(f"{url}/personal", headers=auth["Amy"]).json()["masters"]) == 1


def test_party_view_flag_off_uses_current_stack(views, monkeypatch):
    client, url, auth, stack, _ = views
    monkeypatch.setenv("PARTY_ACCUMULATOR_ENABLED", "false")
    stack.integrate()
    stack.live_preview()
    source = (stack.root / "outputs" / "preview.png").read_bytes()
    for view in ("global", "personal", "coverage"):
        account = auth["Amy"]
        response = client.get(f"{url}/{view}?format=png", headers=account)
        assert response.headers["x-party-view-fallback"] == "current-stack"
        assert response.content == source
        np.testing.assert_array_equal(
            _array(client.get(f"{url}/{view}?format=npy", headers=account)), stack.linear_master(),
        )
    assert client.get(f"{url}/personal", headers=auth["Amy"]).json() == {"fallback": True, "masters": []}
    assert not list((stack.root / "cache").glob("party-v1-*.npy"))
    (stack.root / "outputs" / "preview.png").unlink()
    renders = [client.get(f"{url}/{view}?format=png", headers=auth["Amy"])
               for view in ("global", "personal", "coverage")]
    assert all(render.status_code == 200 for render in renders)
    assert renders[0].content == renders[1].content == renders[2].content
