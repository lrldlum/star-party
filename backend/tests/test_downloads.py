"""Downloads: every member can get every master (Color, L, R, G, B, Ha, OIII, SII), the RGB and SHO composites
and saved products, as 32-bit FITS (headers kept), 16-bit TIFF, PNG or JPEG, one at a time or as a zip."""

from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pytest
import tifffile
from astropy.io import fits
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app import engine_routes
from app.engine import synth
from app.engine.session import StackSession
from engine_helpers import SKY, justin_rig, write_lights
from test_channels import _mono_rig, _write
from test_stack_api import H, _who


@pytest.fixture(scope="module")
def stacks(tmp_path_factory):
    """One stack with Color + R, G, B, Ha, OIII (no SII), for party 7; Justin hosts, Amy joined."""
    tmp = tmp_path_factory.mktemp("dl")
    root = tmp / "stacks"
    s = StackSession.create(root / "abc123def456", name="M42 party", session_id="abc123def456", party_id=7)
    s.join("justin", "Justin", host=True)
    s.join("amy", "Amy")
    for p in write_lights(tmp / "osc", justin_rig(), 2):
        s.add_sub("justin", p, rig="osc")
    for i, (filt, resp) in enumerate([("Red", (1.0, .1, .05)), ("Green", (.1, 1.0, .1)), ("Blue", (.05, .1, 1.0)),
                                      ("Ha 7nm", (1.0, .05, .02)), ("OIII", (.05, .6, .9))]):
        for p in _write(tmp / "mono", _mono_rig(f"m{i}", resp, seed=50 + i), 2, filt, exptime=120.0):
            r = s.add_sub("amy", p, rig="mono")
            assert r["status"] == "accepted", r
    s.blend("R", 0.5, None, source="Ha")
    return root


@pytest.fixture()
def client(stacks, monkeypatch):
    monkeypatch.setenv("STACKS_DIR", str(stacks))
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.include_router(engine_routes.party_router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


SID = "abc123def456"


def test_list_shows_every_master_composite_and_product(client):
    r = client.get(f"/api/stacks/{SID}/downloads", headers=H("amy"))
    assert r.status_code == 200
    d = r.json()
    ids = {i["id"]: i for i in d["items"]}
    assert d["default_format"] == "fits" and d["formats"] == ["fits", "tiff", "png", "jpeg"]
    for ch in ("color", "R", "G", "B", "Ha", "OIII"):
        assert ids[ch]["available"], ch
    for ch in ("L", "SII"):
        assert not ids[ch]["available"] and "No" in ids[ch]["reason"]
    assert ids["RGB"]["available"]
    assert not ids["SHO"]["available"] and ids["SHO"]["reason"] == "Needs SII master"
    assert ids["blend-Ha_R"]["label"] == "HaRGB" and ids["blend-Ha_R"]["kind"] == "product"


@pytest.mark.parametrize("item", ["color", "R", "G", "B", "Ha", "OIII", "RGB", "blend-Ha_R"])
def test_fits_is_32bit_float_with_headers(client, item):
    r = client.get(f"/api/stacks/{SID}/download/{item}", headers=H("amy"))  # FITS is the default
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/fits"
    assert r.headers["content-disposition"].endswith('_master.fits"')
    with fits.open(io.BytesIO(r.content)) as h:
        hdr, data = h[0].header, h[0].data
        assert hdr["BITPIX"] == -32 and data.dtype.kind == "f"
        assert hdr["TARGET"] and hdr["PARTY"] == "Star Party 7" and hdr["PARTYID"] == 7
        assert hdr["NCOMBINE"] >= 2 and hdr["EXPTIME"] > 0 and hdr["FILTER"]
        if item in ("color", "RGB", "blend-Ha_R"):
            assert data.ndim == 3 and data.shape[0] == 3
    if item != "blend-Ha_R":
        assert hdr["LINEAR"] is True


def test_master_headers_match_the_channel(client, stacks):
    s = StackSession(stacks / SID)
    with fits.open(io.BytesIO(client.get(f"/api/stacks/{SID}/download/Ha", headers=H("justin")).content)) as h:
        hdr, data = h[0].header, h[0].data
    assert hdr["FILTER"] == "Ha" and hdr["NCOMBINE"] == 2 and hdr["EXPTIME"] == pytest.approx(240.0)
    assert np.allclose(np.nan_to_num(data), np.nan_to_num(s.channel_master("Ha")))  # linear, unstretched
    with fits.open(io.BytesIO(client.get(f"/api/stacks/{SID}/download/RGB", headers=H("amy")).content)) as h:
        assert h[0].header["FILTER"] == "RGB" and h[0].header["NCOMBINE"] == 6
        assert h[0].header["EXPTIME"] == pytest.approx(720.0)


def test_tiff_png_jpeg(client):
    t = client.get(f"/api/stacks/{SID}/download/OIII?format=tiff", headers=H("amy"))
    assert t.status_code == 200 and t.headers["content-type"] == "image/tiff"
    with tifffile.TiffFile(io.BytesIO(t.content)) as tf:
        arr = tf.asarray()
        desc = json.loads(tf.pages[0].description)
    assert arr.dtype == np.uint16 and desc["linear"] and desc["scale"] > 0 and desc["filter"] == "OIII"
    assert arr.max() == 65535  # one scale factor: linear, nothing clipped
    assert client.get(f"/api/stacks/{SID}/download/color?format=tif", headers=H("amy")).status_code == 200
    p = client.get(f"/api/stacks/{SID}/download/color?format=png", headers=H("amy"))
    assert p.headers["content-type"] == "image/png" and Image.open(io.BytesIO(p.content)).mode == "RGB"
    j = client.get(f"/api/stacks/{SID}/download/RGB?format=jpg", headers=H("amy"))
    assert j.headers["content-type"] == "image/jpeg" and j.headers["content-disposition"].endswith('_RGB_master.jpg"')
    assert client.get(f"/api/stacks/{SID}/download/Ha?format=gif", headers=H("amy")).status_code == 400


def test_missing_channel_and_unknown(client):
    r = client.get(f"/api/stacks/{SID}/download/SHO", headers=H("amy"))
    assert r.status_code == 409 and "SII" in r.json()["detail"]
    assert client.get(f"/api/stacks/{SID}/download/SII", headers=H("amy")).status_code == 404
    assert client.get(f"/api/stacks/{SID}/download/palette-HOO", headers=H("amy")).status_code == 404  # not saved
    assert client.get(f"/api/stacks/{SID}/download/nope", headers=H("amy")).status_code == 404


def test_sho_composite_when_sii_exists(tmp_path, monkeypatch):
    root = tmp_path / "stacks"
    s = StackSession.create(root / "fedcba987654", name="NGC 7000", session_id="fedcba987654")
    s.join("ada", "Ada", host=True)
    for i, filt in enumerate(["SII", "Ha", "OIII"]):
        for p in _write(tmp_path / "nb", _mono_rig(f"n{i}", (1.0, .3, .2), seed=70 + i), 2, filt, exptime=300.0):
            s.add_sub("ada", p, rig="mono")
    monkeypatch.setenv("STACKS_DIR", str(root))
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    c = TestClient(app)
    r = c.get("/api/stacks/fedcba987654/download/SHO", headers=H("ada"))
    assert r.status_code == 200
    with fits.open(io.BytesIO(r.content)) as h:
        assert h[0].header["FILTER"] == "SHO" and h[0].data.shape[0] == 3
        assert any("R=SII, G=Ha, B=OIII" in str(x) for x in h[0].header["HISTORY"])
    items = {i["id"]: i for i in c.get("/api/stacks/fedcba987654/downloads", headers=H("ada")).json()["items"]}
    assert items["SHO"]["available"] and not items["RGB"]["available"] and items["RGB"]["reason"] == "Needs R, G, B masters"


def test_zip_has_everything_available_plus_readme(client):
    r = client.get(f"/api/stacks/{SID}/download-all", headers=H("amy"))
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert sum(n.endswith(".fits") for n in names) == 8  # color R G B Ha OIII + RGB + HaRGB
    readme = z.read("README.txt").decode()
    assert "SHO composite: not included (Needs SII master)" in readme
    png = zipfile.ZipFile(io.BytesIO(client.get(f"/api/stacks/{SID}/download-all?format=png", headers=H("justin")).content))
    assert all(n.endswith(".png") for n in png.namelist() if n != "README.txt")


def test_only_members_can_download(client, monkeypatch):
    for url in (f"/api/stacks/{SID}/downloads", f"/api/stacks/{SID}/download/Ha", f"/api/stacks/{SID}/download-all",
                "/api/parties/7/masters/downloads", "/api/parties/7/masters/Ha/download",
                "/api/parties/7/masters/download-all"):
        assert client.get(url, headers=H("mallory")).status_code == 403, url
        assert client.get(url).status_code == 401, url
    # a party member who never joined the stack can still download
    monkeypatch.setattr(engine_routes, "party_member", lambda pid, uid: pid == 7 and uid == "bea")
    assert client.get(f"/api/stacks/{SID}/download/Ha", headers=H("bea")).status_code == 200


def test_party_routes(client):
    d = client.get("/api/parties/7/masters/downloads", headers=H("amy"))
    assert d.status_code == 200 and d.json()["stack"] == SID
    r = client.get("/api/parties/7/masters/G/download?format=tiff", headers=H("justin"))
    assert r.status_code == 200 and r.headers["content-type"] == "image/tiff"
    assert client.get("/api/parties/7/masters/SHO/download", headers=H("amy")).status_code == 409
    assert client.get("/api/parties/7/masters/download-all?format=jpeg", headers=H("amy")).status_code == 200
    assert client.get("/api/parties/99/masters/downloads", headers=H("amy")).status_code == 404
