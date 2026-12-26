"""Live plate-solve annotations: WCS projection, in-bounds labels, offline catalog."""

from __future__ import annotations

import math

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import engine_routes
from app.engine.annotations import (
    ANDROMEDA_GROUP,
    BODE_GROUP,
    MARKARIAN_CHAIN,
    annotations_for_stack,
    lookup_catalog,
    make_tan_wcs,
    pixel_to_normalized,
    project_objects,
    tangent_plane_pixel,
    world_to_pixel,
)
from app.engine.session import StackSession
from app.engine.sky import project as tangent_project
from engine_helpers import justin_rig, write_lights
from test_stack_api import H, _who


def test_tangent_plane_center_maps_to_image_center():
    width, height, scale = 400, 300, 1.29
    ra0, dec0 = 10.684792, 41.269056
    pix = tangent_plane_pixel(ra0, dec0, ra0=ra0, dec0=dec0, width=width, height=height, scale_arcsec_px=scale)
    assert pix is not None
    assert pix[0] == pytest.approx((width - 1) / 2.0, abs=1e-6)
    assert pix[1] == pytest.approx((height - 1) / 2.0, abs=1e-6)
    nx, ny = pixel_to_normalized(*pix, width, height)
    assert nx == pytest.approx(0.5, abs=1e-6)
    assert ny == pytest.approx(0.5, abs=1e-6)


def test_tangent_plane_matches_sky_project_and_east_is_left():
    width, height, scale = 400, 300, 2.0
    ra0, dec0 = 83.82, -5.39
    # One arcminute east of center.
    ra = ra0 + (1.0 / 60.0) / math.cos(math.radians(dec0))
    xi, eta = tangent_project(ra, dec0, ra0, dec0)
    assert xi == pytest.approx(1.0 / 60.0, rel=1e-3)
    assert eta == pytest.approx(0.0, abs=1e-4)
    pix = tangent_plane_pixel(ra, dec0, ra0=ra0, dec0=dec0, width=width, height=height, scale_arcsec_px=scale, pa_deg=0.0)
    assert pix is not None
    # PA 0, east left: a source east of center lands left of center (smaller x).
    assert pix[0] < (width - 1) / 2.0
    assert pix[1] == pytest.approx((height - 1) / 2.0, abs=0.05)
    expected_dx = -(xi * 3600.0) / scale
    assert pix[0] == pytest.approx((width - 1) / 2.0 + expected_dx, abs=0.05)


def test_wcs_world_to_pixel_round_trip_with_rotation():
    wcs = make_tan_wcs(148.888208, 69.065306, width=640, height=480, scale_arcsec_px=1.5, pa_deg=30.0)
    pix = world_to_pixel(wcs, 148.888208, 69.065306)
    assert pix is not None
    assert pix[0] == pytest.approx((640 - 1) / 2.0, abs=1e-5)
    assert pix[1] == pytest.approx((480 - 1) / 2.0, abs=1e-5)


def test_in_bounds_filtering_drops_objects_outside_the_frame():
    # Tiny field on M31: M32 (~24' south) must fall outside a 4' field.
    wcs = make_tan_wcs(10.684792, 41.269056, width=200, height=200, scale_arcsec_px=1.2, pa_deg=0.0)
    objects = project_objects(wcs, 200, 200, include_stars=False, limit=50)
    ids = {item["catalog_id"] for item in objects}
    assert "M31" in ids
    assert "M32" not in ids
    for item in objects:
        assert 0.0 <= item["x"] <= 1.0 or item.get("ellipse")
        assert -0.05 <= item["x"] <= 1.05
        assert -0.05 <= item["y"] <= 1.05


def test_offline_catalog_m31_group_m42_m81_markarian():
    for query in ("M31", "M32", "M110", "M42", "M81", "M82", "NGC 4435", "NGC 4438"):
        card = lookup_catalog(query)
        assert card is not None, query
        assert card["ra"] is not None and card["dec"] is not None

    m31 = lookup_catalog("M31")
    wcs = make_tan_wcs(m31["ra"], m31["dec"], width=1200, height=900, scale_arcsec_px=4.0)
    ids = {item["catalog_id"] for item in project_objects(wcs, 1200, 900, include_stars=False, limit=80)}
    for name in ANDROMEDA_GROUP:
        assert name in ids, name

    m42 = lookup_catalog("M42")
    wcs = make_tan_wcs(m42["ra"], m42["dec"], width=800, height=600, scale_arcsec_px=2.0)
    ids = {item["catalog_id"] for item in project_objects(wcs, 800, 600, include_stars=True, limit=80)}
    assert "M42" in ids

    m81 = lookup_catalog("M81")
    wcs = make_tan_wcs(m81["ra"], m81["dec"], width=1400, height=1200, scale_arcsec_px=4.0)
    ids = {item["catalog_id"] for item in project_objects(wcs, 1400, 1200, include_stars=False, limit=80)}
    for name in BODE_GROUP:
        assert name in ids, name

    m86 = lookup_catalog("M86")
    wcs = make_tan_wcs(m86["ra"], m86["dec"], width=1800, height=1400, scale_arcsec_px=5.0)
    ids = {item["catalog_id"] for item in project_objects(wcs, 1800, 1400, include_stars=False, limit=120)}
    found = [name for name in MARKARIAN_CHAIN if name in ids]
    assert len(found) >= 4, found
    ranked = project_objects(wcs, 1400, 1000, include_stars=False, limit=120)
    assert ranked[0]["prominence"] >= ranked[-1]["prominence"]
    assert "show_label" in ranked[0]["declutter"] or ranked[0]["show_label"] in (True, False)


def test_projected_objects_carry_type_name_size_and_magnitude():
    m31 = lookup_catalog("M31")
    wcs = make_tan_wcs(m31["ra"], m31["dec"], width=900, height=700, scale_arcsec_px=3.5)
    hit = next(item for item in project_objects(wcs, 900, 700, include_stars=False) if item["catalog_id"] == "M31")
    assert hit["kind"] == "messier"
    assert hit["common_name"]
    assert hit["magnitude"] is not None
    assert hit["major_arcmin"] and hit["major_arcmin"] > 10
    assert hit["ellipse"] and hit["ellipse"]["rx"] > 0
    assert hit["type"]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def test_annotations_endpoint_fallback_without_wcs(client, tmp_path):
    lights = write_lights(tmp_path / "l", justin_rig(), 1)
    sid = client.post("/api/stacks", json={"name": "M42"}, headers=H("justin")).json()["id"]
    with open(lights[0], "rb") as fh:
        uploaded = client.post(f"/api/stacks/{sid}/subs", files={"file": (lights[0].name, fh, "application/fits")}, headers=H("justin"))
    assert uploaded.status_code == 200
    assert client.get(f"/api/stacks/{sid}/annotations", headers=H("mallory")).status_code == 403
    body = client.get(f"/api/stacks/{sid}/annotations", headers=H("justin")).json()
    assert body["offline"] is True
    assert body["wcs"]["status"] in {"approximate", "plate-solved", "unavailable"}
    # Synthetic ASIAIR lights have pointing RA/Dec and a pixel scale, but no CD matrix.
    assert body["wcs"]["approximate"] is True
    assert body["wcs"]["plate_solved"] is False
    assert body["wcs"]["status"] == "approximate"
    ids = {item["catalog_id"] for item in body["objects"]}
    assert "M42" in ids
    m42 = next(item for item in body["objects"] if item["catalog_id"] == "M42")
    assert 0.0 <= m42["x"] <= 1.0
    assert 0.0 <= m42["y"] <= 1.0


def test_annotations_for_stack_graceful_when_empty(tmp_path):
    session = StackSession.create(tmp_path / "empty", "empty")
    body = annotations_for_stack(session)
    assert body["objects"] == []
    assert body["wcs"]["status"] == "unavailable"
    assert body["offline"] is True
