"""Applied stretch: STF/MTF auto stretch, arcsinh, GHS, background neutralization,
color calibration, linked/unlinked, stored per-stack parameters, 16-bit outputs."""

from __future__ import annotations

import hashlib
import struct
import zlib

import numpy as np
import pytest
import tifffile
from astropy.io import fits
from PIL import Image

from app.engine.outputs import to_uint16, write_png16
from app.engine.session import StackSession
from app.engine.stretch import StretchParams, apply_stretch, channel_balance, ghs_transform, mtf

from engine_helpers import justin_rig, write_lights

RESPONSE = justin_rig().response  # green-heavy OSC response used by the synthetic camera


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    root = tmp_path_factory.mktemp("stretch")
    lights = write_lights(root / "l", justin_rig(), 4)
    s = StackSession.create(root / "s", name="stretch test")
    s.join("justin", "Justin", host=True)
    for p in lights:
        s.add_sub("justin", p)
    return s


@pytest.fixture(scope="module")
def linear(stack):
    return np.load(stack.root / "outputs" / "master_linear.npy")


def _bg(display):
    return channel_balance(display)


# ------------------------------------------------------------------ math
def test_mtf_properties():
    x = np.linspace(0, 1, 101)
    assert mtf(0.5, x) == pytest.approx(x)
    for m in (0.05, 0.2, 0.8):
        assert mtf(m, m) == pytest.approx(0.5)
        y = mtf(m, x)
        assert y[0] == 0 and y[-1] == 1 and np.all(np.diff(y) >= 0)


@pytest.mark.parametrize("b", [-1.0, -0.5, 0.0, 2.0, 6.0])
def test_ghs_is_monotone_and_normalized(b):
    x = np.linspace(0, 1, 2001)
    for lp, hp in ((0.0, 1.0), (0.02, 0.9)):
        y = ghs_transform(x, D=4.0, b=b, SP=0.05, LP=lp, HP=hp)
        assert y[0] == pytest.approx(0, abs=1e-9) and y[-1] == pytest.approx(1, abs=1e-9)
        assert np.all(np.diff(y) >= -1e-12)
        assert y[100] > x[100]  # it is a stretch (faint end lifted)


def test_bad_parameters_rejected():
    for bad in ({"mode": "curves"}, {"target_background": 0.9}, {"shadows_clip": 1}, {"saturation": 9},
                {"black_point": 2}, {"ghs_LP": 0.5, "ghs_HP": 0.2}, {"nope": 1}):
        with pytest.raises(ValueError):
            StretchParams.from_dict(bad)


# ------------------------------------------------------------------ STF auto stretch & color
def test_raw_osc_stack_is_green_without_color_steps(linear):
    p = StretchParams(background_neutralization=False, color_calibration="none", linked=True)
    display, _ = apply_stretch(linear, p)
    assert _bg(display)["green_excess"] > 0.03  # the problem Justin sees on OSC data


def test_default_auto_stretch_is_neutral_and_on_target(linear):
    before = linear.copy()
    display, report = apply_stretch(linear)
    np.testing.assert_array_equal(linear, before)  # linear data untouched
    bal = _bg(display)
    assert abs(bal["green_excess"]) < 0.01, bal
    assert max(bal["sky_rgb"]) - min(bal["sky_rgb"]) < 0.01, bal
    med = float(np.median(display.mean(axis=2)))
    assert med == pytest.approx(0.25, abs=0.04)
    assert report.color_source == "stars"
    # Star white reference recovers the camera's colour response (R and B boosted vs G).
    r_gain, g_gain, b_gain = report.color_gains
    assert g_gain == 1.0
    assert r_gain == pytest.approx(1 / RESPONSE[0], rel=0.12)
    assert b_gain == pytest.approx(1 / RESPONSE[2], rel=0.15)
    assert report.black[0] == report.black[1] == report.black[2]  # linked


def test_unlinked_neutralizes_even_without_color_steps(linear):
    p = StretchParams(linked=False, background_neutralization=False, color_calibration="none")
    display, report = apply_stretch(linear, p)
    assert abs(_bg(display)["green_excess"]) < 0.01
    assert len(set(round(m, 6) for m in report.midtones)) == 3  # each channel its own MTF
    linked, rep_l = apply_stretch(linear, StretchParams(linked=True, background_neutralization=False,
                                                        color_calibration="none"))
    assert len(set(round(m, 6) for m in rep_l.midtones)) == 1


@pytest.mark.parametrize("target", [0.12, 0.25, 0.35])
def test_target_background_controls_brightness(linear, target):
    display, _ = apply_stretch(linear, StretchParams(target_background=target))
    assert float(np.median(display.mean(axis=2))) == pytest.approx(target, abs=0.04)


@pytest.mark.parametrize("mode", ["arcsinh", "ghs"])
def test_arcsinh_and_ghs_auto(linear, mode):
    display, report = apply_stretch(linear, StretchParams(mode=mode))
    assert float(np.median(display.mean(axis=2))) == pytest.approx(0.25, abs=0.05)
    assert abs(_bg(display)["green_excess"]) < 0.015
    assert display.min() >= 0 and display.max() <= 1
    assert np.percentile(display, 99.99) > 0.8  # stars still reach near white


def test_manual_overrides_and_mono(linear):
    d1, r1 = apply_stretch(linear, StretchParams(black_point=0.0, midtones=0.5, mode="stf",
                                                 background_neutralization=False, color_calibration="none"))
    assert r1.midtones == [0.5, 0.5, 0.5] and r1.black == [0.0, 0.0, 0.0]
    mono = linear.mean(axis=2)
    d2, _ = apply_stretch(mono)
    assert d2.shape == mono.shape + (3,)
    assert np.allclose(d2[..., 0], d2[..., 1])


# ------------------------------------------------------------------ files
def _read_png16(path):
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, ihdr = 8, b"", None
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        tag = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        crc = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])[0]
        assert crc == zlib.crc32(tag + body) & 0xFFFFFFFF
        if tag == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", body)
        elif tag == b"IDAT":
            idat += body
        pos += 12 + length
    w, h, depth, ctype = ihdr[:4]
    assert depth == 16 and ctype == 2
    raw = zlib.decompress(idat)
    rows = np.frombuffer(raw, np.uint8).reshape(h, 1 + w * 6)
    assert (rows[:, 0] == 0).all()
    return rows[:, 1:].copy().view(">u2").reshape(h, w, 3).astype(np.uint16)


def test_output_files_are_16_bit_and_fits_stays_linear(stack, linear, tmp_path):
    out = stack.root / "outputs"
    tif = tifffile.imread(out / "master_stretched.tif")
    assert tif.dtype == np.uint16 and tif.shape == linear.shape
    assert len(np.unique(tif)) > 2000  # real 16-bit tonal depth, not 8-bit scaled up
    png = _read_png16(out / "master_stretched_16bit.png")
    np.testing.assert_array_equal(png, tif)
    jpg = Image.open(out / "master_share.jpg")
    assert jpg.format == "JPEG" and jpg.size == (linear.shape[1], linear.shape[0])
    master = fits.getdata(out / "master.fits")
    assert master.dtype.kind == "f" and master.dtype.itemsize == 4
    np.testing.assert_array_equal(np.moveaxis(master, 0, -1), linear)  # FITS = unstretched integration
    assert float(np.nanmax(master)) > 1000  # still ADU, not 0..1 display values
    roundtrip = tmp_path / "x.png"
    disp = np.random.default_rng(1).random((5, 7, 3))
    write_png16(roundtrip, disp)
    np.testing.assert_array_equal(_read_png16(roundtrip), to_uint16(disp))


def test_stretch_params_are_stored_per_stack_and_reapplied_on_live_update(tmp_path):
    lights = write_lights(tmp_path / "l", justin_rig(), 4)
    s = StackSession.create(tmp_path / "s", stretch={"target_background": 0.18})
    s.join("justin", "Justin", host=True)
    for p in lights[:2]:
        s.add_sub("justin", p)
    fits_path = s.root / "outputs" / "master.fits"
    digest = hashlib.sha256(fits_path.read_bytes()).hexdigest()
    result = s.set_stretch(mode="ghs", linked=False, target_background=0.3)
    assert result["stretch"]["mode"] == "ghs"
    assert hashlib.sha256(fits_path.read_bytes()).hexdigest() == digest  # re-stretch never rewrites the FITS
    reopened = StackSession(s.root)
    assert reopened.m["stretch"]["mode"] == "ghs" and reopened.m["stretch"]["target_background"] == 0.3
    reopened.add_sub("justin", lights[2])  # live update re-applies the stored stretch
    render = reopened.m["last_render"]
    assert render["version"] == reopened.m["version"]
    assert render["report"]["params"]["mode"] == "ghs" and render["report"]["params"]["linked"] is False
    tif = tifffile.imread(s.root / "outputs" / "master_stretched.tif") / 65535.0
    assert float(np.median(tif.mean(axis=2))) == pytest.approx(0.3, abs=0.05)
    with pytest.raises(ValueError):
        reopened.set_stretch(target_background=5)
    assert StackSession(s.root).m["stretch"]["target_background"] == 0.3  # bad change not stored
