"""XISF and 16-bit TIFF lights: upload acceptance, metadata, stacking."""

from __future__ import annotations

import json

import numpy as np
import pytest
from astropy.io import fits

from app.engine import synth
from app.engine.fitsio import load_fits, read_header
from app.engine.frameio import frame_kind, load_frame
from app.engine.session import StackSession
from engine_helpers import SKY, justin_rig, write_lights
from test_stack_api import H, _upload, client  # noqa: F401


META = {
    "EXPTIME": 90.0,
    "EXPOSURE": 90.0,
    "FILTER": "Ha",
    "BAYERPAT": "RGGB",
    "INSTRUME": "ZWO ASI2600MC Pro",
    "DATE-OBS": "2026-11-14T02:03:04",
    "RA": SKY.ra,
    "DEC": SKY.dec,
    "IMAGETYP": "Light",
    "GAIN": 100,
    "OFFSET": 50,
    "CCD-TEMP": -10.0,
    "OBJECT": "M42",
    "XBINNING": 1,
    "YBINNING": 1,
}


def _synth_u16(index: int = 0, exptime: float = 90.0):
    rig = justin_rig()
    data = synth.make_light(SKY, rig, exptime, index=index)
    return np.clip(np.round(data), 0, 65535).astype(np.uint16), rig


def write_xisf(path, image, cards=None):
    from xisf import XISF

    path.parent.mkdir(parents=True, exist_ok=True)
    cards = {**META, **(cards or {})}
    keywords = {}
    for key, value in cards.items():
        if value is None:
            continue
        text = f"'{value}'" if isinstance(value, str) else str(value)
        keywords[key] = [{"value": text, "comment": ""}]
    XISF.write(str(path), np.asarray(image)[..., None], image_metadata={"FITSKeywords": keywords})
    return path


def write_tiff16(path, image, cards=None):
    import tifffile

    path.parent.mkdir(parents=True, exist_ok=True)
    cards = {key: value for key, value in {**META, **(cards or {})}.items() if value is not None}
    tifffile.imwrite(path, np.asarray(image, dtype=np.uint16), description=json.dumps(cards))
    return path


def test_detects_xisf_and_tiff_magic(tmp_path):
    image, _rig = _synth_u16()
    xisf = write_xisf(tmp_path / "light.xisf", image)
    tiff = write_tiff16(tmp_path / "light.tif", image)
    assert frame_kind(xisf.read_bytes()[:16]) == "xisf"
    assert frame_kind(tiff.read_bytes()[:16]) == "tiff"


@pytest.mark.parametrize("writer,suffix", [(write_xisf, ".xisf"), (write_tiff16, ".tif"), (write_tiff16, ".tiff")])
def test_metadata_and_linear_16bit_pixels(tmp_path, writer, suffix):
    image, _rig = _synth_u16()
    path = writer(tmp_path / f"Light_M42{suffix}", image)
    data, header, info = load_frame(path)
    assert data.dtype == np.float32
    assert data.shape == image.shape
    np.testing.assert_array_equal(data, image.astype(np.float32))
    assert float(data.max()) > 255  # not down-converted to 8-bit
    assert info.exptime == 90.0
    assert info.filter_name == "Ha"
    assert info.bayerpat == "RGGB"
    assert info.instrument == "ZWO ASI2600MC Pro"
    assert info.date_obs == "2026-11-14T02:03:04"
    assert info.ra == pytest.approx(SKY.ra)
    assert info.dec == pytest.approx(SKY.dec)
    assert info.imagetyp == "light"
    # Renamed spool copies still decode by magic.
    renamed = tmp_path / "spool.fits"
    renamed.write_bytes(path.read_bytes())
    again, _, parsed = load_fits(renamed)
    np.testing.assert_array_equal(again, data)
    assert parsed.exptime == 90.0
    assert read_header(renamed).filter_name == "Ha"
    assert header["GAIN"] == 100


def test_eight_bit_tiff_is_refused(tmp_path):
    path = tmp_path / "preview.tif"
    import tifffile
    tifffile.imwrite(path, np.arange(64, dtype=np.uint8).reshape(8, 8))
    with pytest.raises(ValueError, match="16-bit"):
        load_frame(path)


def test_upload_accepts_xisf_and_16bit_tiff(client, tmp_path):  # noqa: F811
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    image, _rig = _synth_u16()
    xisf = write_xisf(tmp_path / "Light_001.xisf", image)
    tiff = write_tiff16(tmp_path / "Light_002.tiff", image)
    for path in (xisf, tiff):
        response = _upload(client, sid, "justin", path)
        assert response.status_code in (200, 202), response.text
        body = response.json()["sub"]
        assert body["status"] == "accepted", body
        header = body["header"]
        assert header["exptime"] == 90.0
        assert header["filter_name"] == "Ha"
        assert header["bayerpat"] == "RGGB"
        assert header["instrument"] == "ZWO ASI2600MC Pro"
        assert header["date_obs"] == "2026-11-14T02:03:04"
        assert header["ra"] == pytest.approx(SKY.ra)
        assert header["dec"] == pytest.approx(SKY.dec)


def test_stack_session_accepts_xisf_and_tiff_lights(tmp_path):
    rig = justin_rig()
    fits_lights = write_lights(tmp_path / "fits", rig, 2, exptime=60.0)
    image, _ = _synth_u16(index=3, exptime=60.0)
    cards = {
        "EXPTIME": 60.0, "FILTER": None, "BAYERPAT": "RGGB", "INSTRUME": rig.instrument,
        "DATE-OBS": "2026-11-14T02:03:04", "RA": SKY.ra, "DEC": SKY.dec, "IMAGETYP": "Light",
        "OBJECT": "M42",
    }
    xisf = write_xisf(tmp_path / "xisf" / "Light_x.xisf", image, cards)
    tiff = write_tiff16(tmp_path / "tiff" / "Light_t.tif", image, cards)
    session = StackSession.create(tmp_path / "stack", name="format mix")
    session.join("1", "Justin", host=True)
    first = session.add_sub("1", fits_lights[0], filename=fits_lights[0].name)
    assert first["status"] == "accepted", first
    for path in (xisf, tiff, fits_lights[1]):
        rec = session.add_sub("1", path, filename=path.name)
        assert rec["status"] == "accepted", rec
        assert rec["header"]["bayerpat"] == "RGGB"
    accepted = [row for row in session.m["subs"].values() if row["status"] == "accepted"]
    assert len(accepted) == 4
    master = fits.getdata(session.root / "outputs" / "master.fits")
    assert master.ndim == 3 and np.isfinite(master).all()


def test_png_named_fit_is_still_refused(client, tmp_path):  # noqa: F811
    sid = client.post("/api/stacks", json={}, headers=H("justin")).json()["id"]
    junk = tmp_path / "Light_001.fit"
    junk.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 1000)
    response = _upload(client, sid, "justin", junk)
    assert response.status_code == 415
    assert "light frame" in response.json()["detail"]
