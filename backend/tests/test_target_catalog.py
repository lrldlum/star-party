"""Offline catalog search and the wrong-target check on ingest.

Temporary FITS files live under pytest's tmp_path and are removed with it.
Coordinates are catalog positions (IC 1396, M42), never a home site.
"""

from __future__ import annotations

import time

import numpy as np
import pytest
from astropy.io import fits
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.engine.session import StackSession
from app.pipeline import targets
from app.pipeline.target_match import (
    DIFFERENT_TARGET,
    MISSING_COORDINATES,
    MOSAIC_OUTSIDE,
    angular_separation_deg,
    classify_frame,
    match_radius_deg,
)


def _light(path, ra=None, dec=None, object_name=None, sexagesimal=False):
    header = fits.Header()
    header["IMAGETYP"] = "Light Frame"
    header["EXPTIME"] = 10.0
    if object_name:
        header["OBJECT"] = object_name
    if ra is not None and dec is not None:
        if sexagesimal:
            hours = ra / 15.0
            sign = "-" if dec < 0 else "+"
            adeg = abs(dec)
            header["OBJCTRA"] = f"{int(hours):02d} {int((hours % 1) * 60):02d} {((hours * 60) % 1) * 60:05.2f}"
            header["OBJCTDEC"] = f"{sign}{int(adeg):02d} {int((adeg % 1) * 60):02d} {((adeg * 60) % 1) * 60:04.1f}"
        else:
            header["CTYPE1"] = "RA---TAN"
            header["CTYPE2"] = "DEC--TAN"
            header["CRVAL1"] = ra
            header["CRVAL2"] = dec
            header["CRPIX1"] = 4.0
            header["CRPIX2"] = 4.0
            header["CD1_1"] = -0.0003
            header["CD1_2"] = 0.0
            header["CD2_1"] = 0.0
            header["CD2_2"] = 0.0003
    fits.writeto(path, np.zeros((8, 8), np.float32), header, overwrite=True)


def test_aliases_resolve_ic1396_and_the_common_names():
    targets._index.cache_clear()
    assert targets.search("IC 1396")[0]["designation"] == "IC 1396"
    assert targets.search("IC1396")[0]["designation"] == "IC 1396"
    assert targets.search("ic-1396")[0]["designation"] == "IC 1396"
    assert targets.search("Sh2-131")[0]["designation"] == "IC 1396"
    trunks = {row["designation"] for row in targets.search("Elephant's Trunk")}
    assert "IC 1396" in trunks and "IC 1396A" in trunks
    assert targets.search("Heart")[0]["designation"] == "IC 1805"
    assert targets.search("Soul")[0]["designation"] == "IC 1848"
    assert targets.search("Pelican")[0]["designation"] == "IC 5070"
    assert targets.search("Wizard")[0]["designation"] == "NGC 7380"
    assert targets.search("Rosette")[0]["designation"] == "NGC 2237"
    assert targets.search("Squid")[0]["designation"].startswith("Sh2")
    assert targets.search("Cave")[0]["designation"].startswith("Sh2")
    assert targets.search("Caldwell 20")[0]["designation"] == "NGC 7000"
    assert targets.search("Barnard 33")[0]["common_name"] == "Horsehead Nebula"
    assert targets.search("Melotte 22")[0]["designation"] == "M45"
    coathanger = targets.search("Collinder 399")[0]
    assert coathanger["designation"] == "Collinder 399"
    assert "Coathanger" in coathanger["aliases"] or "Coathanger" in coathanger["name"]
    assert targets.search("Abell 21")[0]["common_name"] == "Medusa Nebula"
    assert "Coma" in targets.search("ACO 1656")[0]["name"]
    assert "Quintet" in targets.search("HCG 92")[0]["name"]
    assert targets.search("Arp 220")[0]["designation"] == "Arp 220"
    assert targets.search("vdB 142")[0]["designation"] == "vdB 142"
    assert targets.search("LDN 1630")[0]["designation"] == "LDN 1630"
    ic = targets.resolve("IC 1396")
    assert ic["constellation"] and ic["major_arcmin"]
    assert targets.search("zzzz nothing") == []


def test_catalog_search_is_fast():
    targets.search("M31")
    queries = ["IC 1396", "Elephant's Trunk", "Sh2-131", "NGC 7000", "M42", "Heart", "ldn 1630", "abell 21"]
    started = time.perf_counter()
    for _ in range(40):
        for query in queries:
            targets.search(query)
    elapsed = time.perf_counter() - started
    assert elapsed < 2.0, elapsed


def test_angular_separation_and_match_radius():
    assert angular_separation_deg(10, 20, 10, 20) == pytest.approx(0.0, abs=1e-9)
    assert angular_separation_deg(0, 0, 0, 1) == pytest.approx(1.0, abs=1e-6)
    assert angular_separation_deg(0, 0, 90, 0) == pytest.approx(90.0, abs=1e-6)
    ic = targets.resolve("IC 1396")
    m42 = targets.resolve("M42")
    apart = angular_separation_deg(ic["ra"], ic["dec"], m42["ra"], m42["dec"])
    assert apart > 20
    # 2° × 1° field: half the diagonal is about 1.118°, plus the 0.25° margin.
    radius = match_radius_deg(2.0, 1.0, scale=0.5, margin_deg=0.25)
    assert radius == pytest.approx(0.5 * (2.0**2 + 1.0**2) ** 0.5 + 0.25, abs=1e-9)
    guard = {"name": "IC 1396", "ra": ic["ra"], "dec": ic["dec"], "radius_deg": 0.8}
    same = classify_frame(guard, ic["ra"], ic["dec"])
    assert same["action"] == "accept"
    other = classify_frame(guard, m42["ra"], m42["dec"])
    assert other["action"] == "reject" and other["reason"].startswith(DIFFERENT_TARGET)
    assert classify_frame(guard, None, None)["reason"] == MISSING_COORDINATES
    mosaic = classify_frame(guard, m42["ra"], m42["dec"], object_name="IC 1396 mosaic panel 2")
    assert mosaic["action"] == "flag" and mosaic["reason"] == MOSAIC_OUTSIDE


def test_ingest_rejects_a_wrong_target_and_flags_mosaic_and_missing_coordinates(tmp_path):
    ic = targets.resolve("IC 1396")
    m42 = targets.resolve("M42")
    stack = StackSession.create(tmp_path / "stack", name="IC 1396")
    stack.join("1", "Host", host=True)
    with stack._locked():
        stack.m["target_guard"] = {"name": "IC 1396", "ra": ic["ra"], "dec": ic["dec"], "radius_deg": 0.8}
    wrong = tmp_path / "wrong.fits"
    missing = tmp_path / "missing.fits"
    mosaic = tmp_path / "mosaic.fits"
    pointed = tmp_path / "pointed.fits"
    _light(wrong, m42["ra"], m42["dec"])
    _light(missing)
    _light(mosaic, m42["ra"], m42["dec"], object_name="Elephant Trunk mosaic panel 2")
    _light(pointed, ic["ra"], ic["dec"], sexagesimal=True)
    rejected = stack.add_sub("1", wrong, filename="m42_light.fits")
    assert rejected["status"] == "rejected"
    assert rejected["reason"].startswith(DIFFERENT_TARGET)
    assert "different target" in rejected["reason"]
    assert rejected["id"] not in stack.accepted_ids()
    flagged = stack.add_sub("1", missing, filename="no_coords.fits")
    assert flagged["status"] == "flagged"
    assert flagged["reason"] == MISSING_COORDINATES
    assert flagged["id"] not in stack.accepted_ids()
    panel = stack.add_sub("1", mosaic, filename="panel.fits")
    assert panel["status"] == "flagged" and panel["reason"] == MOSAIC_OUTSIDE
    assert panel["id"] not in stack.accepted_ids()
    same = stack.add_sub("1", pointed, filename="ic1396.fits")
    assert not (same.get("reason") or "").startswith(DIFFERENT_TARGET)
    assert same.get("reason") != MISSING_COORDINATES
    assert same["id"] not in {rejected["id"], flagged["id"], panel["id"]}


def test_plate_solved_sub_names_the_field_and_is_not_stored(tmp_path):
    from app import party_routes

    ic = targets.resolve("IC 1396")
    path = tmp_path / "solved.fits"
    _light(path, ic["ra"], ic["dec"])
    app = FastAPI()
    app.include_router(party_routes.router)
    client = TestClient(app)
    with path.open("rb") as handle:
        response = client.post("/api/targets/from-header", files={"file": ("solved.fits", handle, "application/octet-stream")})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ra"] == pytest.approx(ic["ra"], abs=1e-3)
    assert "IC 1396" in body["name"]
    assert "OpenNGC" in body["credit"] and "SIMBAD" in body["credit"]
    blank = tmp_path / "blank.fits"
    _light(blank)
    with blank.open("rb") as handle:
        missing = client.post("/api/targets/from-header", files={"file": ("blank.fits", handle, "application/octet-stream")})
    assert missing.status_code == 422
    assert "no plate-solve" in missing.json()["detail"]


def test_host_mode_keeps_catalog_search_and_hides_legacy_target_routes():
    from app.main import _host_disabled

    assert _host_disabled("/api/targets/search") is False
    assert _host_disabled("/api/targets/guess") is False
    assert _host_disabled("/api/targets/from-header") is False
    assert _host_disabled("/api/targets") is True
    assert _host_disabled("/api/targets/12") is True
    assert _host_disabled("/api/targets/12/preview.png") is True
