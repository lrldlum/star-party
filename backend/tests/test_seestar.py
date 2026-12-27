"""Seestar S50 / S30 header parsing, camera recognition, and optics fill-in."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from astropy.io import fits

from app.engine.fitsio import describe, load_fits, read_header
from app.engine.seestar import (
    camera_from_header,
    fill_header,
    is_light_name,
    is_stacked_name,
    model_from_text,
    optics_for,
    parse_light_name,
)
from app.party_calibration import camera_key, camera_policy, _display_camera
from app.rigs import computed, search_presets, validate


def _header(**cards) -> fits.Header:
    header = fits.Header()
    header["SIMPLE"] = True
    header["BITPIX"] = 16
    header["NAXIS"] = 2
    header["NAXIS1"] = 8
    header["NAXIS2"] = 8
    for key, value in cards.items():
        header[key] = value
    return header


def test_direct_upload_rejects_seestar_stacked_lights():
    from fastapi import HTTPException
    from app.engine_routes import _reject_not_light

    head = b"SIMPLE  =" + b" " * 80
    try:
        _reject_not_light(head, "Stacked_60_M 42_10.0s_IRCUT_20260304-213512.fit")
        raise AssertionError("stacked Seestar file was accepted")
    except HTTPException as exc:
        assert exc.status_code == 422
        assert "Stacked_" in str(exc.detail)
    _reject_not_light(head, "Light_M 42_10.0s_IRCUT_20260304-213512.fit")


def test_legacy_upload_file_rejects_seestar_stacked_lights():
    from fastapi import HTTPException
    from app.main import _register_bytes

    try:
        _register_bytes(None, None, "Stacked_60_M 42_10.0s_IRCUT_20260304-213512.fit", b"SIMPLE  =")
        raise AssertionError("legacy upload accepted a stacked Seestar file")
    except HTTPException as exc:
        assert exc.status_code == 422
        assert "Stacked_" in str(exc.detail)


def test_model_aliases_and_filename_meta():
    assert model_from_text("ZWO Seestar S50") == "Seestar S50"
    assert model_from_text("Seestar S30") == "Seestar S30"
    assert model_from_text("INSTRUME Seestar S50") == "Seestar S50"
    assert optics_for("Seestar S50")["focal_mm"] == 250
    assert optics_for("Seestar S30")["aperture_mm"] == 30
    assert is_stacked_name("Stacked_60_M 42_10.0s_IRCUT_20260304-213512.fit")
    assert is_stacked_name("DSO_Stacked_M81_10.0s_LP_20240101-220000.fit")
    assert not is_stacked_name("Light_M 42_10.0s_IRCUT_20260304-213512.fit")
    assert is_light_name("Light_M 42_10.0s_IRCUT_20260304-213512.fit")
    named = parse_light_name("Light_M 42_10.0s_IRCUT_20260304-213512.fit")
    assert named["object"] == "M 42"
    assert named["exptime"] == 10.0
    assert named["filter"] == "IRCUT"


def test_describe_reads_seestar_cards_and_fills_missing_optics():
    header = _header(
        IMAGETYP="Light",
        INSTRUME="Seestar S50",
        TELESCOP="Seestar S50",
        EXPTIME=10.0,
        GAIN=80,
        FILTER="IRCUT",
        **{"CCD-TEMP": 9.5},
    )
    info = describe(header, (8, 8))
    assert info.instrument == "Seestar S50"
    assert info.telescope == "Seestar S50"
    assert info.exptime == 10.0
    assert info.gain == 80
    assert info.filter_name == "IRCUT"
    assert info.ccd_temp == 9.5
    assert info.focallen == 250
    assert info.xpixsz == 2.9
    assert info.pixscale == 206.265 * 2.9 / 250

    creator_only = _header(CREATOR="ZWO Seestar S30", EXPOSURE=20.0, FILTER="LP")
    filled = describe(creator_only, (8, 8))
    assert filled.instrument == "Seestar S30"
    assert filled.focallen == 150
    assert filled.exptime == 20.0
    assert filled.filter_name == "LP"


def test_existing_header_optics_are_kept():
    header = _header(INSTRUME="Seestar S50", FOCALLEN=250.0, XPIXSZ=2.9)
    info = describe(header, (8, 8))
    info.focallen = 251.0
    fill_header(info, header)
    assert info.focallen == 251.0


def test_read_and_load_fits_recognize_seestar(tmp_path: Path):
    path = tmp_path / "Light_M 42_10.0s_IRCUT_20260304-213512.fits"
    hdu = fits.PrimaryHDU(data=np.ones((8, 8), dtype=np.uint16))
    hdu.header["IMAGETYP"] = "Light"
    hdu.header["TELESCOP"] = "Seestar S50"
    hdu.header["FILTER"] = "IRCUT"
    hdu.header["GAIN"] = 80
    hdu.writeto(path)
    info = read_header(path)
    assert info.instrument == "Seestar S50"
    assert info.focallen == 250
    image, header, loaded = load_fits(path)
    assert image.shape == (8, 8)
    assert loaded.instrument == "Seestar S50"
    assert camera_from_header(header) == "Seestar S50"


def test_calibration_treats_seestar_as_a_known_camera():
    assert camera_key("ZWO Seestar S50") == "SEESTARS50"
    assert camera_key("Seestar S30") == "SEESTARS30"
    assert _display_camera(["Seestar S50"]) == "Seestar S50"
    policy = camera_policy("Seestar S50")
    assert policy["needs_darks"] is True
    assert "Unknown camera" not in policy["reason"]
    assert "Seestar" in policy["reason"]


def test_rig_presets_include_s50_and_s30():
    cameras = {row["model"]: row for row in search_presets("seestar", "camera")["camera"]}
    scopes = {row["model"]: row for row in search_presets("seestar", "telescope")["telescope"]}
    assert cameras["Seestar S50"]["pixel_um"] == 2.9
    assert cameras["Seestar S30"]["width_px"] == 1920
    assert scopes["Seestar S50"]["focal_mm"] == 250
    assert scopes["Seestar S30"]["aperture_mm"] == 30
    spec = validate({
        "name": "Seestar S50",
        "camera": cameras["Seestar S50"],
        "telescope": scopes["Seestar S50"],
        "mount": {"model": "Seestar alt-azimuth"},
        "reducer": {"model": "None", "factor": 1.0},
        "binning": 1,
    })
    optics = computed(spec)
    assert optics["image_scale_arcsec_px"] == round(206.265 * 2.9 / 250, 3)
