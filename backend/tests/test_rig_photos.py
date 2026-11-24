"""Rig photos as avatars (rig-avatars SPEC 1.3-1.5): upload, EXIF/GPS strip, orientation, sizes, lift, blurhash,
immutable serving, privacy, replace/delete cleanup, rate limit, members payload, admin delete.

The fixture photo (tests/fixtures/rig_photo_fixture.jpg) is a Creative Design placeholder used only as test data
for throwaway users; it is never a default avatar."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import rig_photos as P
from app import rigs as R
from app import rigs_routes
from app.db import Base
from app.models import Party, PartyMember, User

FIXTURE = Path(__file__).parent / "fixtures" / "rig_photo_fixture.jpg"
RIG = {"name": "Backyard EAA", "camera": {"model": "ZWO ASI2600MC Pro", "color": "osc", "pixel_um": 3.76,
                                         "width_px": 6248, "height_px": 4176},
       "telescope": {"model": "RedCat 51", "aperture_mm": 51, "focal_mm": 250},
       "mount": {"model": "Sky-Watcher HEQ5 Pro"}, "filter": {"model": "L-Pro"}, "binning": 1}


def _gps_jpeg(size=(800, 600), orientation: int | None = None) -> bytes:
    img = Image.new("RGB", size, (20, 30, 60))
    img.paste((240, 40, 40), (0, 0, size[0] // 2, size[1]))  # left half red: shows the orientation
    exif = Image.Exif()
    exif[0x010F] = "SecretCam"  # Make
    exif[0x0131] = "SecretSoftware"
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2], gps[3], gps[4] = "N", (45.0, 30.0, 12.0), "W", (73.0, 34.0, 1.0)
    if orientation:
        exif[0x0112] = orientation
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif.tobytes(), quality=90)
    return buf.getvalue()


# ---------------------------------------------------------------- pure processing
def test_exif_and_gps_are_gone_from_every_size():
    raw = _gps_jpeg()
    assert b"GPS" in raw or b"SecretCam" in raw  # the input really carries metadata
    out = P.process(raw)
    for size, data in out["files"].items():
        with Image.open(io.BytesIO(data)) as im:
            assert im.size == (size, size)
            assert len(im.getexif()) == 0, size
            assert "exif" not in im.info and "icc_profile" not in im.info
        assert b"SecretCam" not in data and b"SecretSoftware" not in data and b"Exif" not in data


def test_orientation_is_applied_before_stripping():
    # 6 = rotate 90 CW on display: an 800x600 landscape becomes portrait; red (left) ends up on top.
    out = P.process(_gps_jpeg((800, 600), orientation=6))
    with Image.open(io.BytesIO(out["files"][512])) as im:
        top = im.getpixel((256, 20))
        bottom = im.getpixel((256, 490))
    assert top[0] > 180 and top[2] < 120, top
    assert bottom[0] < 100, bottom


def test_sizes_hash_blurhash_and_lift():
    data = FIXTURE.read_bytes()
    out = P.process(data)
    assert sorted(out["files"]) == [96, 192, 512]
    assert len(out["hash"]) == 64 and out["hash"] == __import__("hashlib").sha256(out["files"][512]).hexdigest()
    assert len(out["blurhash"]) == 4 + 2 * (4 * 4 - 1) + 2  # 4x4 components
    # the 96² copy is lifted: brighter than a plain downscale of the 512² copy
    with Image.open(io.BytesIO(out["files"][512])) as big, Image.open(io.BytesIO(out["files"][96])) as small:
        plain = big.convert("L").resize((96, 96), Image.LANCZOS)
        lifted = small.convert("L").tobytes()
        assert sum(lifted) > sum(plain.tobytes()) * 1.05
    # a dark night-sky photo is lifted too (the contrast step must not undo the exposure lift)
    dark = Image.new("RGB", (256, 256), (25, 30, 45))
    dark.paste((70, 80, 90), (100, 100, 160, 160))
    assert sum(P.lift(dark).convert("L").tobytes()) > sum(dark.convert("L").tobytes()) * 1.08
    dc = P.blurhash_decode_dc(out["blurhash"])
    with Image.open(io.BytesIO(out["files"][96])) as small:
        px = small.convert("RGB").tobytes()
        mean = [sum(px[i::3]) / (len(px) // 3) for i in range(3)]
    assert all(abs(a - b) < 40 for a, b in zip(dc, mean)), (dc, mean)


def test_blurhash_matches_reference_vector():
    # Reference value from the published `blurhash` package (blurhash.encode(np.array(img), 4, 4)), computed once on
    # the box; our in-house encoder must produce the identical string.
    img = Image.new("RGB", (32, 32), (20, 30, 60))
    img.paste((240, 40, 40), (0, 0, 16, 32))
    img.paste((10, 200, 90), (16, 20, 32, 32))
    assert P.blurhash(img) == "U~KRdd{hsAKMm:o_j@aMg1e:f7fjoxnjjabG"
    assert P.blurhash_decode_dc(P.blurhash(Image.new("RGB", (8, 8), (128, 128, 128)))) == (128, 128, 128)


@pytest.mark.parametrize("data,code", [
    (b"not an image at all", 415),
    (b"\x00\x00\x00\x18ftypheic" + b"\x00" * 64, 415),
    (b"\xff\xd8\xff" + b"\x00" * 64, 415),  # JPEG magic, garbage body
])
def test_bad_inputs(data, code):
    with pytest.raises(P.PhotoError) as e:
        P.process(data)
    assert e.value.code == code


def test_too_many_pixels_is_refused():
    buf = io.BytesIO()
    Image.new("L", (8000, 6000)).save(buf, "PNG")  # 48 MP, tiny file
    with pytest.raises(P.PhotoError) as e:
        P.process(buf.getvalue())
    assert e.value.code == 413


def test_too_many_bytes_is_refused():
    with pytest.raises(P.PhotoError) as e:
        P.process(b"\xff\xd8\xff" + b"\x00" * (P.MAX_BYTES + 1))
    assert e.value.code == 413


def test_png_with_alpha_and_misleading_name():
    buf = io.BytesIO()
    Image.new("RGBA", (300, 200), (255, 0, 0, 0)).save(buf, "PNG")
    out = P.process(buf.getvalue())
    with Image.open(io.BytesIO(out["files"][192])) as im:
        assert im.format == "JPEG" and im.mode == "RGB"


def test_rate_limit():
    P.reset_rate()
    for i in range(P.UPLOADS_PER_HOUR):
        P.check_rate(7, now=1000.0 + i)
    with pytest.raises(P.PhotoError) as e:
        P.check_rate(7, now=1100.0)
    assert e.value.code == 429
    P.check_rate(7, now=1000.0 + 3601 + P.UPLOADS_PER_HOUR)  # an hour later it's fine
    P.reset_rate()


def test_rig_filter_field():
    assert R.validate(RIG)["filter"] == {"model": "L-Pro"}
    assert R.validate({**RIG, "filter": "UV/IR cut"})["filter"] == {"model": "UV/IR cut"}
    no = {k: v for k, v in RIG.items() if k != "filter"}
    assert R.validate(no)["filter"] is None  # old rigs without a filter still validate
    assert R.validate({**RIG, "filter": {"model": ""}})["filter"] is None
    with pytest.raises(R.RigError, match="Filter model"):
        R.validate({**RIG, "filter": {"model": "x" * 81}})
    with pytest.raises(R.RigError, match="filter must be"):
        R.validate({**RIG, "filter": 5})


# ---------------------------------------------------------------- routes
@pytest.fixture()
def client(monkeypatch):
    store = P.MemoryStore()
    monkeypatch.setattr(P, "STORE", store)
    P.reset_rate()
    engine = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    with Session() as db:
        db.add_all([User(email="rp-j@example.com", password_hash="x", display_name="Justin"),
                    User(email="rp-a@example.com", password_hash="x", display_name="Amy")])
        db.commit()

    def get_db():
        with Session() as db:
            yield db

    def uid(request: Request) -> int:
        u = request.headers.get("x-test-user")
        if not u:
            raise HTTPException(401, "Sign in first.")
        return int(u)

    app = FastAPI()
    app.include_router(rigs_routes.router)
    app.dependency_overrides[rigs_routes.get_db] = get_db
    app.dependency_overrides[rigs_routes.current_user_id] = uid
    c = TestClient(app)
    c.Session, c.store = Session, store
    yield c
    P.reset_rate()


J, A = {"x-test-user": "1"}, {"x-test-user": "2"}


def _upload(client, rid, data=None, headers=J):
    return client.post(f"/api/me/rigs/{rid}/photo", headers=headers,
                       files={"file": ("rig.jpg", data or FIXTURE.read_bytes(), "image/jpeg")})


def test_upload_serve_replace_delete(client):
    rid = client.post("/api/me/rigs", json=RIG, headers=J).json()["id"]
    assert client.get(f"/api/me/rigs/{rid}", headers=J).json()["photo"] is None  # no photo: the app draws the badge
    r = _upload(client, rid)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body["photo"]) == {"96", "192", "512"} and body["blurhash"]
    url = body["photo"]["96"]
    got = client.get(url)
    assert got.status_code == 200 and got.headers["content-type"] == "image/jpeg"
    assert "immutable" in got.headers["cache-control"]
    keys = set(client.store.objects)
    assert len(keys) == 3 and all(k.startswith(f"rig_photos/1/{rid}/") for k in keys)
    # replace: new hash, old objects gone, old URL 404
    r2 = _upload(client, rid, _gps_jpeg())
    assert r2.json()["photo"]["96"] != url
    assert client.get(url).status_code == 404
    assert len(client.store.objects) == 3 and not keys & set(client.store.objects)
    # delete
    d = client.delete(f"/api/me/rigs/{rid}/photo", headers=J).json()
    assert d["photo"] is None and client.store.objects == {}
    assert client.get(r2.json()["photo"]["512"]).status_code == 404


def test_photo_privacy_and_bad_paths(client):
    rid = client.post("/api/me/rigs", json=RIG, headers=J).json()["id"]
    assert _upload(client, rid, headers=A).status_code == 404  # someone else's rig looks like no rig
    assert client.delete(f"/api/me/rigs/{rid}/photo", headers=A).status_code == 404
    assert client.post(f"/api/me/rigs/{rid}/photo", files={"file": ("x.jpg", b"nope", "image/jpeg")}).status_code == 401
    assert _upload(client, rid, b"definitely not a jpeg").status_code == 415
    url = _upload(client, rid).json()["photo"]["192"]
    for bad in (url.replace("_192", "_100"), url.replace("/1/", "/2/"), url[:-5] + "x.jpg", "/api/rig-photos/1/1/..%2F..%2Fetc"):
        assert client.get(bad).status_code == 404, bad


def test_delete_rig_removes_its_photo_and_duplicate_does_not_copy_it(client):
    rid = client.post("/api/me/rigs", json=RIG, headers=J).json()["id"]
    _upload(client, rid)
    dup = client.post(f"/api/me/rigs/{rid}/duplicate", headers=J).json()
    assert dup["photo"] is None
    client.delete(f"/api/me/rigs/{rid}", headers=J)
    assert client.store.objects == {}


def test_upload_rate_limited_route(client):
    rid = client.post("/api/me/rigs", json=RIG, headers=J).json()["id"]
    small = io.BytesIO()
    Image.new("RGB", (64, 64), (9, 9, 9)).save(small, "JPEG")
    for _ in range(P.UPLOADS_PER_HOUR):
        assert _upload(client, rid, small.getvalue()).status_code == 200
    assert _upload(client, rid, small.getvalue()).status_code == 429
    assert len(client.store.objects) == 3  # replaced each time, never piled up


def test_public_rig_and_active_rigs(client):
    r1 = client.post("/api/me/rigs", json=RIG, headers=J).json()
    r2 = client.post("/api/me/rigs", json={**RIG, "name": "Grab and go"}, headers=J).json()
    _upload(client, r2["id"])
    with client.Session() as db:
        assert rigs_routes.active_rigs(db, [1])[1].id == r1["id"]
        client.post(f"/api/me/rigs/{r2['id']}/default", headers=J)  # "Use as my avatar"
    with client.Session() as db:
        act = rigs_routes.active_rigs(db, [1, 2])
        assert act[1].id == r2["id"] and 2 not in act
        pub = rigs_routes.public_rig(act[1])
    assert pub["name"] == "Grab and go" and pub["filter"] == "L-Pro" and pub["mount"] == "Sky-Watcher HEQ5 Pro"
    assert pub["image_scale"] == pytest.approx(3.102, abs=1e-3) and pub["photo"]["512"].endswith("_512.jpg")
    assert "id" not in pub and "rig_id" not in pub and "user_id" not in pub  # privacy: never the rig id


# ---------------------------------------------------------------- members payload (party cards, Tools sheet)
def _manifest(root: Path, sid: str, party_id: int, subs: dict, calibration: dict | None = None) -> None:
    d = root / sid
    d.mkdir(parents=True, exist_ok=True)
    (d / "manifest.json").write_text(json.dumps({"party_id": party_id, "subs": subs, "calibration": calibration or {}}))


def test_party_members_payload(client, monkeypatch, tmp_path):
    from datetime import timedelta

    from app import engine_routes, party_logic
    from app.models import utcnow

    monkeypatch.setattr(engine_routes, "stacks_root", lambda: tmp_path)
    party_logic._member_activity_cache.clear()
    now = utcnow()
    with client.Session() as db:
        db.add(User(email="rp-m@example.com", password_hash="x", display_name="Marco"))
        p = Party(host_user_id=1, status="live", night_label="Tue", vote_closes_at=now)
        db.add(p)
        db.commit()
        for u in (1, 2, 3):
            db.add(PartyMember(party_id=p.id, user_id=u, joined_at=now - timedelta(hours=3 - u)))
        db.commit()
        pid = p.id
    rid = client.post("/api/me/rigs", json=RIG, headers=A).json()["id"]
    _upload(client, rid, headers=A)
    _manifest(tmp_path, "aaaaaa000001", pid, {
        "s1": {"member": "2", "received_at": (now - timedelta(minutes=50)).isoformat(), "status": "accepted"},
        "s2": {"member": "3", "received_at": (now - timedelta(minutes=5)).isoformat(), "status": "rejected"},
        "s3": {"member": "1", "received_at": (now - timedelta(minutes=29)).isoformat(), "status": "accepted"},
    }, {"2": {"r12": {"flat": True, "dark": True, "bias": False}}})
    _manifest(tmp_path, "bbbbbb000002", pid + 1, {"x": {"member": "2", "received_at": now.isoformat()}})  # other party
    with client.Session() as db:
        party = db.get(Party, pid)
        members = party_logic.party_members(db, party)
    assert [m["display_name"] for m in members] == ["Justin", "Marco", "Amy"]  # host, then most recent sub
    by = {m["display_name"]: m for m in members}
    assert by["Amy"]["rig"]["camera"] == "ZWO ASI2600MC Pro" and by["Amy"]["rig"]["photo"]["96"]
    assert by["Justin"]["rig"] is None  # no rig: the app shows the fallback badge, never a stock photo
    assert by["Amy"]["calibration"] == {"flat": True, "dark": True, "bias": False, "darkflat": False}
    assert by["Marco"]["calibration"] == {"flat": False, "dark": False, "bias": False, "darkflat": False}
    assert by["Justin"]["shooting"] and by["Marco"]["shooting"] and not by["Amy"]["shooting"]  # 30 min window
    assert party_logic.rigs_shooting(members) == 2
    st = party_logic.engine_member_stats(pid, 2)
    assert (st["subs"], st["minutes"]) == (1, 0.0)


def test_no_design_placeholder_is_a_default():
    """Only users' own uploads become avatars: nothing in the app code references the design sample photos."""
    app_dir = Path(rigs_routes.__file__).parent
    for f in app_dir.rglob("*.py"):
        text = f.read_text(errors="ignore")
        assert "rig_justin" not in text and "rig_avatars/img" not in text and "rig_photo_fixture" not in text, f
