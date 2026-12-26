"""Party Recap Card: PNG generation, empty parties, missing rigs, and fetch access."""

from __future__ import annotations

import io
import json
from PIL import Image

from app.models import Party, Rig, User
from app.party_recap import (
    CARD_HEIGHT,
    CARD_WIDTH,
    PNG_MAGIC,
    build_card,
    generate_and_store,
    recap_path,
    render_recap_png,
    rig_summary,
)
from test_party_multi import env  # noqa: F401


def _create(client, auth, who="Justin", **body):
    response = client.post(
        "/api/parties",
        json={"target": {"name": "M42", "ra": 83.8, "dec": -5.4}, **body},
        headers=auth[who],
    )
    assert response.status_code == 200, response.text
    return response.json()


def _png_ok(data: bytes) -> Image.Image:
    assert data.startswith(PNG_MAGIC)
    assert len(data) > 1000
    image = Image.open(io.BytesIO(data))
    image.load()
    assert image.format == "PNG"
    assert image.size == (CARD_WIDTH, CARD_HEIGHT)
    return image


def test_render_recap_png_has_fixed_dimensions_and_is_a_valid_png():
    card = {
        "target_name": "M42 · Orion Nebula",
        "designation": "M42",
        "date_label": "25 December 2026",
        "duration_label": "6.2 h",
        "frames": 42,
        "integration_s": 12600,
        "integration_label": "3.5 h",
        "contributors": [
            {"username": "Justin", "rig": "Home rig · 80mm APO · ASI2600MC", "frames": 20, "integration_s": 6000, "integration_label": "1.7 h"},
            {"username": "Amy", "rig": "Travel · RedCat 51 · ASI533MC", "frames": 22, "integration_s": 6600, "integration_label": "1.8 h"},
        ],
    }
    stack = Image.new("RGB", (640, 480), (40, 20, 60))
    png = render_recap_png(card, stack)
    image = _png_ok(png)
    # The framed stack is not a flat fill: some pixel in the picture area differs from the page background.
    sample = image.getpixel((CARD_WIDTH // 2, 300))
    assert sample != (8, 15, 28)


def test_zero_frames_and_missing_rig_names_still_make_a_card():
    assert rig_summary(None) == "Unnamed rig"
    assert rig_summary({}) == "Unnamed rig"
    assert rig_summary({"name": "", "camera": "", "telescope": ""}) == "Unnamed rig"
    card = {
        "target_name": "Unknown field",
        "designation": None,
        "date_label": "25 December 2026",
        "duration_label": "0 min",
        "frames": 0,
        "integration_s": 0,
        "integration_label": "0 min",
        "contributors": [
            {"username": "Justin", "rig": "Unnamed rig", "frames": 0, "integration_s": 0, "integration_label": "0 min"},
        ],
    }
    png = render_recap_png(card, None)
    _png_ok(png)


def test_close_with_zero_frames_persists_a_recap_and_omits_private_fields(env):
    client, _old, auth, Session, _stacks = env
    party = _create(client, auth)
    with Session() as db:
        host = db.query(User).filter(User.display_name == "Justin").one()
        host.email = "justin-secret@example.com"
        host.latitude = 12.34
        host.longitude = -56.78
        saved = db.get(Party, party["id"])
        saved.latitude = 12.34
        saved.longitude = -56.78
        saved.site_name = "Secret field"
        db.commit()
    closed = client.post(f"/api/parties/{party['id']}/end", headers=auth["Justin"])
    assert closed.status_code == 200, closed.text
    assert closed.json()["recap_url"] == f"/api/parties/{party['id']}/recap.png"
    path = recap_path(party["id"])
    assert path.is_file()
    _png_ok(path.read_bytes())
    meta = client.get(f"/api/parties/{party['id']}/recap", headers=auth["Justin"])
    assert meta.status_code == 200, meta.text
    body = meta.json()
    blob = json.dumps(body)
    assert "justin-secret@example.com" not in blob
    assert "12.34" not in blob and "-56.78" not in blob
    assert "Secret field" not in blob
    assert "latitude" not in blob and "longitude" not in blob
    assert body["frames"] == 0
    png = client.get(f"/api/parties/{party['id']}/recap.png", headers=auth["Justin"])
    assert png.status_code == 200
    assert png.headers["content-type"] == "image/png"
    _png_ok(png.content)


def test_missing_rig_name_on_a_closed_party_still_generates(env):
    client, _old, auth, Session, _stacks = env
    party = _create(client, auth)
    with Session() as db:
        host = db.query(User).filter(User.display_name == "Justin").one()
        db.add(Rig(user_id=host.id, name="", spec=json.dumps({
            "name": "",
            "camera": {"model": "", "color": "osc"},
            "telescope": {"model": ""},
        }), is_default=True))
        db.commit()
        card = build_card(db, db.get(Party, party["id"]))
        assert card["contributors"]
        assert card["contributors"][0]["rig"] == "Unnamed rig"
        png = generate_and_store(db, db.get(Party, party["id"]))
        _png_ok(png)
    closed = client.post(f"/api/parties/{party['id']}/end", headers=auth["Justin"])
    assert closed.status_code == 200
    _png_ok(client.get(f"/api/parties/{party['id']}/recap.png", headers=auth["Justin"]).content)


def test_recap_fetch_is_members_only_and_spectators_on_a_shared_party(env):
    client, _old, auth, Session, stacks = env
    party = _create(client, auth, visibility="public")
    client.post(f"/api/parties/{party['id']}/join", json={"role": "contributor"}, headers=auth["Amy"])
    client.post(f"/api/parties/{party['id']}/join", json={"role": "spectator"}, headers=auth["Eve"])
    assert client.post(f"/api/parties/{party['id']}/end", headers=auth["Justin"]).status_code == 200

    assert client.get(f"/api/parties/{party['id']}/recap.png").status_code == 401
    member = client.get(f"/api/parties/{party['id']}/recap.png", headers=auth["Amy"])
    assert member.status_code == 200, member.text
    _png_ok(member.content)
    spectator = client.get(f"/api/parties/{party['id']}/recap.png", headers=auth["Eve"])
    assert spectator.status_code == 200, spectator.text
    _png_ok(spectator.content)

    outsider_headers = None
    with Session() as db:
        outsider = User(email="outsider@example.com", password_hash="x", display_name="Outsider")
        db.add(outsider)
        db.commit()
        from app.security import user_token
        outsider_headers = {"Authorization": f"Bearer {user_token(outsider.id)}"}
    denied = client.get(f"/api/parties/{party['id']}/recap.png", headers=outsider_headers)
    assert denied.status_code == 403
    assert client.get(f"/api/parties/{party['id']}/recap", headers=outsider_headers).status_code == 403


def test_invite_only_spectator_who_joined_can_fetch_and_open_party_cannot(env):
    client, _old, auth, Session, _stacks = env
    party = _create(client, auth, visibility="invite", join_approval=True)
    asked = client.post(
        f"/api/parties/{party['id']}/join",
        json={"accept_terms": True, "role": "spectator"},
        headers=auth["Eve"],
    )
    assert asked.status_code == 200, asked.text
    with Session() as db:
        eve_id = db.query(User).filter(User.display_name == "Eve").one().id
    if asked.json().get("status") == "pending":
        review = client.post(
            f"/api/parties/{party['id']}/members/{eve_id}/review",
            json={"decision": "approve", "role": "spectator"},
            headers=auth["Justin"],
        )
        assert review.status_code == 200, review.text
    open_denied = client.get(f"/api/parties/{party['id']}/recap.png", headers=auth["Justin"])
    assert open_denied.status_code == 409
    assert client.post(f"/api/parties/{party['id']}/end", headers=auth["Justin"]).status_code == 200
    fetched = client.get(f"/api/parties/{party['id']}/recap.png", headers=auth["Eve"])
    assert fetched.status_code == 200, fetched.text
    _png_ok(fetched.content)


def test_on_demand_get_rebuilds_a_missing_card(env):
    client, _old, auth, _Session, _stacks = env
    party = _create(client, auth)
    assert client.post(f"/api/parties/{party['id']}/end", headers=auth["Justin"]).status_code == 200
    path = recap_path(party["id"])
    path.unlink()
    rebuilt = client.get(f"/api/parties/{party['id']}/recap.png", headers=auth["Justin"])
    assert rebuilt.status_code == 200
    _png_ok(rebuilt.content)
    assert path.is_file()


def test_stack_preview_is_framed_when_a_preview_exists(env):
    client, _old, auth, _Session, stacks = env
    party = _create(client, auth)
    stack_dir = stacks / "abc123def456"
    outputs = stack_dir / "outputs"
    outputs.mkdir(parents=True)
    Image.new("RGB", (320, 240), (180, 40, 40)).save(outputs / "preview.png")
    (stack_dir / "manifest.json").write_text(json.dumps({
        "id": "abc123def456",
        "party_id": party["id"],
        "counts": {"accepted": 2},
        "members": {"1": {"name": "Justin"}},
        "subs": {
            "s1": {"member": "1", "status": "accepted", "header": {"exptime": 120}, "rig_profile": {"name": "Widefield", "camera": "ASI2600MC", "telescope": "RedCat 51"}},
            "s2": {"member": "1", "status": "accepted", "header": {"exptime": 120}, "rig_profile": {"name": "Widefield", "camera": "ASI2600MC", "telescope": "RedCat 51"}},
        },
    }))
    assert client.post(f"/api/parties/{party['id']}/end", headers=auth["Justin"]).status_code == 200
    png = client.get(f"/api/parties/{party['id']}/recap.png", headers=auth["Justin"])
    image = _png_ok(png.content)
    # The red preview should tint the framed picture area.
    reds = 0
    for x in range(80, 200, 20):
        pixel = image.getpixel((x, 280))
        if pixel[0] > pixel[2] and pixel[0] > 80:
            reds += 1
    assert reds >= 1
    meta = client.get(f"/api/parties/{party['id']}/recap", headers=auth["Justin"]).json()
    assert meta["frames"] == 2
    assert meta["contributors"][0]["username"] == "Justin"
    assert "Widefield" in meta["contributors"][0]["rig"]
