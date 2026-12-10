from io import BytesIO

import numpy as np
import pytest
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy.wcs import WCS
from sqlalchemy import create_engine, inspect, select, text

from app.db import _apply_sql_file
from app.engine.mosaic import nearest_panel, panel_grid, panel_overlap, stitch_panels, tangent_grid, union_grid
from app.engine.session import StackSession
from app.models import User
from test_party_multi import env  # noqa: F401


def test_grid_center_wrap_overlap_and_rotation():
    ra, dec = 359.9, 73
    straight = panel_grid(ra, dec, 2, 2, 2, 1)
    rotated = panel_grid(ra, dec, 2, 2, 2, 1, 15, 90)
    assert [p["panel_id"] for p in straight] == ["A1", "A2", "B1", "B2"]
    assert all(0 <= p["ra"] < 360 for p in straight)
    for panels, rotation in [(straight, 0), (rotated, 90)]:
        grid = tangent_grid(ra, dec, rotation)
        sky = SkyCoord([p["ra"] for p in panels], [p["dec"] for p in panels], unit="deg")
        x, y = grid.world_to_pixel(sky)
        np.testing.assert_allclose(x, [-.85, .85, -.85, .85], atol=1e-10)
        np.testing.assert_allclose(y, [.425, .425, -.425, -.425], atol=1e-10)
    assert rotated[0]["ra"] != pytest.approx(straight[0]["ra"])


def test_nearest_panel_and_outside_rejection():
    panels = panel_grid(359.9, 72, 1, 2, 2, 1, 20, 33)
    for panel in panels:
        center = SkyCoord(panel["ra"], panel["dec"], unit="deg")
        assert nearest_panel(center, panels, 2, 1) == panel["panel_id"]
    edge = tangent_grid(359.9, 72, 33).pixel_to_world(.1, 0)
    assert nearest_panel(edge, panels, 2, 1) == "A2"
    assert nearest_panel(SkyCoord(180, -50, unit="deg"), panels, 2, 1) is None


@pytest.mark.parametrize("rig,expected", [((1, 1), True), ((.99, 1), False), ((3, 3), True), ((4, .4), False)])
def test_panel_matching_uses_half_of_panel_area(rig, expected):
    assert (panel_overlap(rig, (2, 1)) >= .5) == expected


def _tiles():
    size = 56
    for x, y, bias in [(0, 0, 0), (46, 0, 20), (0, 46, -12), (46, 46, 8)]:
        wcs = tangent_grid(15, 20)
        wcs.wcs.cd *= .01
        wcs.wcs.crpix = [1 - x, 1 - y]
        yp, xp = np.mgrid[y:y+size, x:x+size]
        signal = 80 + .22*xp + .35*yp + 5*np.sin(xp / 14) * np.cos(yp / 13)
        yield (signal + bias).astype(np.float32), wcs


def test_stitch_2x2_matches_background_preserves_signal_and_inputs():
    tiles = list(_tiles())
    grid, shape = union_grid([(wcs, image.shape) for image, wcs in tiles])
    copies = [im.copy() for im, _ in tiles]
    image, mask = stitch_panels([(im, np.ones(im.shape, bool), wcs) for im, wcs in tiles], grid, shape)
    assert min(shape) >= 100
    yy, xx = np.indices(shape)
    xp, yp = tiles[0][1].world_to_pixel(grid.pixel_to_world(xx, yy))
    model = 80 + .22*xp + .35*yp + 5*np.sin(xp / 14) * np.cos(yp / 13)
    interior = mask & (xp > 1) & (yp > 1) & (xp < 100) & (yp < 100)
    residual = image[interior] - model[interior]
    assert interior.sum() > 9_000
    # Residual should only be the shared additive level, including both seams.
    assert np.max(np.abs(residual - np.median(residual))) < .15
    for before, (after, _) in zip(copies, tiles):
        np.testing.assert_array_equal(before, after)


def test_migration_is_repeatable_and_preserves_framing_tile(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'before.db'}")
    with engine.begin() as db:
        for table in ("parties", "targets", "users", "rigs"):
            db.execute(text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"))
        db.execute(text("CREATE TABLE framing_locks (party_id INTEGER, mosaic_tile TEXT)"))
        db.execute(text("INSERT INTO framing_locks VALUES (1, 'existing free text')"))
        for _ in range(2):
            _apply_sql_file(db, "003_mosaic.sql")
        assert set(inspect(db).get_table_names()) >= {"party_mosaics", "mosaic_panels", "mosaic_assignments"}
        assert db.execute(text("SELECT mosaic_tile FROM framing_locks")).scalar() == "existing free text"
        assert db.execute(text("SELECT count(*) FROM party_mosaics")).scalar() == 0
    engine.dispose()


def _save_rig(client, headers, width=6248, height=4176):
    response = client.post("/api/me/rigs", headers=headers, json={
        "name": "Test optical rig", "camera": {"model": "Test", "pixel_um": 3.76,
        "width_px": width, "height_px": height}, "telescope": {"model": "Test", "focal_mm": 600, "aperture_mm": 100},
    })
    assert response.status_code in (200, 201), response.text


@pytest.fixture
def mosaic_env(env, monkeypatch):
    from app import db as database, engine_routes, mosaic_routes, rigs_routes

    client, _old, auth, Session, _ = env
    monkeypatch.setattr(mosaic_routes, "session", Session)
    monkeypatch.setattr(database, "session", Session)
    client.app.include_router(mosaic_routes.router)
    client.app.include_router(rigs_routes.router)
    client.app.include_router(engine_routes.router)
    return env


def test_permissions_assignment_matching_and_coverage(mosaic_env):
    client, _old, auth, Session, _ = mosaic_env
    _save_rig(client, auth["Justin"])
    _save_rig(client, auth["Amy"], width=3200)
    made = client.post("/api/parties", headers=auth["Justin"], json={"target": {"name": "M31"}})
    assert made.status_code == 200, made.text
    party = made.json()["id"]
    base = f"/api/parties/{party}/mosaic"
    host, amy, eve = (auth[name] for name in ("Justin", "Amy", "Eve"))
    assert client.get(base, headers=host).json()["enabled"] is False
    assert client.get(base).status_code == 401
    for suffix in ("", "/coverage.png", "/download/fits", "/download/jpg"):
        assert client.get(base + suffix, headers=eve).status_code == 403
    assert client.put(base, headers=eve, json={}).status_code == 403
    assert client.post(f"/api/parties/{party}/join", headers=amy).status_code == 200
    assert client.put(base, headers=amy, json={}).status_code == 403
    result = client.put(base, headers=host, json={})
    assert result.status_code == 200, result.text
    assert result.json()["overlap_pct"] == 15
    assert result.json()["rig_name"] == "Test optical rig"
    assert len(result.json()["panels"]) == 4
    assert client.get(base + "/coverage.png", headers=amy).headers["content-type"] == "image/png"
    claim = base + "/panels/A1/assignment"
    assert client.put(claim, headers=amy, json={"user_ids": []}).status_code == 403
    result = client.put(claim, headers=amy, json={})
    assert result.status_code == 200, result.text
    with Session() as db:
        amy_id = db.scalar(select(User.id).where(User.display_name == "Amy"))
    assert result.json()["panels"][0]["assigned"] == [amy_id]
    assert client.put(claim, headers=host, json={}).status_code == 409
    matches = client.get("/api/parties/discover?view=matches", headers=amy).json()["parties"]
    assert party in {row["id"] for row in matches}
    assert client.post(f"/api/parties/{party}/members/{amy_id}/role", headers=host,
                       json={"role": "co-host"}).status_code == 200
    edited = client.put(base, headers=amy, json={"rows": 1, "rotation": 25})
    assert edited.status_code == 200, edited.text
    assert edited.json()["rotation"] == 25


@pytest.mark.parametrize("use_accumulator", ["false", "true"])
def test_engine_mosaic_lights_outputs_filters_and_rejection(tmp_path, monkeypatch, use_accumulator):
    monkeypatch.setenv("PARTY_ACCUMULATOR_ENABLED", use_accumulator)
    ra, dec = 15, 20
    stack = StackSession.create(tmp_path / "stack", live={"write_outputs": True})
    stack.join("1", host=True)
    size = 80
    scale = .015
    panels = panel_grid(ra, dec, 2, 2, size*scale, size*scale)
    with stack._locked():
        stack.m["mosaic"] = dict(panels=panels, width=size*scale, height=size*scale)
    rng = np.random.default_rng(41)
    yy, xx = np.mgrid[:size, :size]
    for index, panel in enumerate(panels):
        wcs = tangent_grid(panel["ra"], panel["dec"])
        wcs.wcs.cd *= scale
        wcs.wcs.crpix = [(size+1)/2] * 2
        image = 700 + 30*index + rng.normal(0, 1, (size, size))
        for x, y in rng.uniform(6, 74, (35, 2)):
            image += 200*np.exp(-((xx-x)**2 + (yy-y)**2)/3)
        for channel in ("L", "Ha") if index == 0 else ("L",):
            hdr = wcs.to_header()
            hdr["IMAGETYP"] = "LIGHT"
            hdr["FILTER"] = channel
            hdr["EXPTIME"] = 120 if channel == "L" else 90
            light = tmp_path / f"{panel['panel_id']}-{channel}.fits"
            fits.writeto(light, (image + (1 if channel == "Ha" else 0)).astype(np.float32), hdr)
            result = stack.add_sub("1", light, integrate_now=False)
            assert result["status"] == "accepted", result["reason"]
            assert result["panel_id"] == panel["panel_id"]
    outside = tmp_path / "outside.fits"
    hdr["CRVAL1"] = 180
    fits.writeto(outside, image.astype(np.float32), hdr)
    result = stack.add_sub("1", outside, integrate_now=False)
    assert result["status"] == "rejected"
    assert "outside every mosaic panel" in result["reason"]
    result = stack.integrate()
    assert result["mode"] == "mosaic"
    assert result["channels"] == {"L": 4, "Ha": 1}
    assert stack.channel_master("L").shape == stack.channel_master("Ha").shape
    master = stack.root / "outputs" / "master.fits"
    assert WCS(fits.getheader(master)).has_celestial
    assert (stack.root / "outputs" / "channels" / "L" / "preview.jpg").is_file()
    panel = stack.root / "outputs" / "panels" / "A1" / "L" / "master_linear.npy"
    before = panel.read_bytes()
    stack.blend(target="L", source="Ha")
    assert panel.read_bytes() == before


def test_mosaic_upload_progress_and_downloads(mosaic_env, monkeypatch):
    from app import engine_routes

    client, _old, auth, _Session, _ = mosaic_env
    host = auth["Justin"]
    monkeypatch.setattr(engine_routes, "ASYNC_INGEST", False)
    monkeypatch.setattr(engine_routes, "BACKGROUND_INTEGRATE", False)
    _save_rig(client, host)
    party = client.post("/api/parties", headers=host, json={"target": {"name": "M31"}}).json()["id"]
    base = f"/api/parties/{party}/mosaic"
    grid = client.put(base, headers=host, json={}).json()
    stack = client.post("/api/stacks", headers=host, json={"party_id": party}).json()["id"]
    panel = grid["panels"][0]
    wcs = tangent_grid(panel["ra"], panel["dec"])
    wcs.wcs.crpix = [48.5, 48.5]
    wcs.wcs.cd *= .014
    hdr = wcs.to_header()
    hdr["IMAGETYP"], hdr["FILTER"], hdr["EXPTIME"] = "LIGHT", "L", 180
    yy, xx = np.indices((96, 96))
    random = np.random.default_rng(724)
    data = 600 + random.normal(0, 1, xx.shape)
    for x, y in random.uniform(5, 90, (45, 2)):
        data += 120 * np.exp(-((xx-x)**2+(yy-y)**2)/4)
    buffer = BytesIO()
    fits.writeto(buffer, data.astype(np.float32), hdr)
    uploaded = client.post(f"/api/stacks/{stack}/subs", headers=host, files={"file": ("light.fits", buffer.getvalue())})
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["sub"]["panel_id"] == "A1"
    assert uploaded.json()["sub"]["status"] == "accepted"
    plan = client.get(base, headers=host).json()
    assert plan["frozen"]
    assert plan["panels"][0]["coverage"] == {"L": {"subs": 1, "seconds": 180}}
    assert client.put(base, headers=host, json={"enabled": False}).status_code == 409
    assert client.get(f"/api/parties/{party}", headers=auth["Eve"]).json()["party"]["stack"] is None
    assert client.get(f"/api/stacks/{stack}", headers=auth["Eve"]).status_code == 403
    mosaic_fits = client.get(base + "/download/fits", headers=host)
    assert mosaic_fits.status_code == 200
    assert WCS(fits.getheader(BytesIO(mosaic_fits.content))).has_celestial
    assert client.get(base + "/download/jpg", headers=host).headers["content-type"] == "image/jpeg"
