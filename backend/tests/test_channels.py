"""Per-filter masters (FITS FILTER grouping) and Ha-to-R / Ha-to-L blending."""

from __future__ import annotations

import numpy as np
import pytest
from astropy.io import fits

from app.engine import synth
from app.engine.channels import BLEND_MODES, CHANNELS, blend_ha, classify_sub, normalize_filter
from app.engine.fitsio import read_header
from app.engine.session import SessionError, StackSession

from engine_helpers import SKY, justin_rig


# ------------------------------------------------------------------ filter names
@pytest.mark.parametrize("raw, expected", [
    ("L", "L"), ("Lum", "L"), ("Luminance", "L"), ("Clear", "L"), ("UV/IR Cut", "L"),
    ("R", "R"), ("Red", "R"), ("G", "G"), ("Green", "G"), ("B", "B"), ("Blue", "B"),
    ("Ha", "Ha"), ("H-alpha", "Ha"), ("Halpha", "Ha"), ("Ha 7nm", "Ha"), ("HA_3nm", "Ha"), ("H", "Ha"),
    ("OIII", "OIII"), ("O3", "OIII"), ("O-III 6.5nm", "OIII"), ("Oiii", "OIII"),
    ("SII", "SII"), ("S2", "SII"), ("S-II (6nm)", "SII"), ("Sulfur", "SII"),
    ("Ha Antlia", "Ha"), ("OIII Baader", "OIII"),
    ("Dark", None), ("", None), (None, None), ("CH4", None),
])
def test_normalize_filter_names(raw, expected):
    assert normalize_filter(raw) == expected


def test_classify_osc_goes_to_color_even_with_a_filter_card():
    assert classify_sub("L-eXtreme", is_cfa=True) == "color"
    assert classify_sub("Ha", is_cfa=True) == "color"
    assert classify_sub(None, is_cfa=False, is_rgb=True) == "color"


def test_classify_mono_by_filter_card():
    assert classify_sub(None, is_cfa=False) == "L"  # no filter wheel
    assert classify_sub("  ", is_cfa=False) == "L"
    assert classify_sub("Ha", is_cfa=False) == "Ha"
    assert classify_sub("O3", is_cfa=False) == "OIII"
    assert classify_sub("S2", is_cfa=False) == "SII"
    assert classify_sub("R", is_cfa=False) == "R"
    assert classify_sub("Methane", is_cfa=False) == "other"
    assert CHANNELS == ("color", "L", "R", "G", "B", "Ha", "OIII", "SII")


def test_fits_filter_card_is_read(tmp_path):
    rig = justin_rig(bayer=None, name="mono", instrument="ZWO ASI2600MM Pro")
    data = synth.make_light(SKY, rig, 60.0)
    path = synth.write_asiair_fits(tmp_path / "ha.fits", data, rig, exptime=300.0, sky=SKY, filter_name="Ha")
    info = read_header(path)
    assert info.filter_name == "Ha"
    assert info.bayerpat is None


# ------------------------------------------------------------------ blend math
def _planes(seed=0, shape=(40, 50)):
    rng = np.random.default_rng(seed)
    rgb = (100 + rng.uniform(0, 50, shape + (3,))).astype(np.float32)
    ha = (80 + rng.uniform(0, 400, shape)).astype(np.float32)
    return rgb, ha


def test_strength_zero_is_identity():
    rgb, ha = _planes()
    for target in ("R", "L"):
        for mode in BLEND_MODES[target]:
            np.testing.assert_array_equal(blend_ha(rgb, ha, target, 0.0, mode), rgb)


def test_ha_to_red_only_touches_red_and_lifts_emission():
    rgb, ha = _planes()
    for mode in BLEND_MODES["R"]:
        out = blend_ha(rgb, ha, "R", 0.8, mode)
        np.testing.assert_array_equal(out[..., 1], rgb[..., 1])
        np.testing.assert_array_equal(out[..., 2], rgb[..., 2])
        bright = ha > np.percentile(ha, 90)
        assert out[..., 0][bright].mean() > rgb[..., 0][bright].mean(), mode


def test_ha_to_red_max_full_strength_matches_definition():
    rgb, ha = _planes(1)
    out = blend_ha(rgb, ha, "R", 1.0, "max")
    ha_adj = ha - np.median(ha) + np.median(rgb[..., 0])
    np.testing.assert_allclose(out[..., 0], np.maximum(rgb[..., 0], ha_adj), rtol=1e-5)


def test_ha_to_red_add_is_linear_in_strength():
    rgb, ha = _planes(2)
    a = blend_ha(rgb, ha, "R", 0.25, "add")[..., 0] - rgb[..., 0]
    b = blend_ha(rgb, ha, "R", 0.5, "add")[..., 0] - rgb[..., 0]
    np.testing.assert_allclose(b, 2 * a, rtol=1e-4, atol=1e-4)
    assert (a >= 0).all()


def test_strength_is_monotonic():
    rgb, ha = _planes(3)
    bright = ha > np.percentile(ha, 90)
    prev = -np.inf
    for s in (0.0, 0.25, 0.5, 0.75, 1.0):
        v = blend_ha(rgb, ha, "R", s, "screen")[..., 0][bright].mean()
        assert v >= prev - 1e-6
        prev = v


def test_ha_to_lum_keeps_color_ratios():
    rgb, ha = _planes(4)
    for mode in BLEND_MODES["L"]:
        out = blend_ha(rgb, ha, "L", 0.7, mode)
        np.testing.assert_allclose(out[..., 0] / out[..., 1], rgb[..., 0] / rgb[..., 1], rtol=1e-4)
        np.testing.assert_allclose(out[..., 2] / out[..., 1], rgb[..., 2] / rgb[..., 1], rtol=1e-4)
        bright = ha > np.percentile(ha, 90)
        assert out.mean(axis=2)[bright].mean() > rgb.mean(axis=2)[bright].mean(), mode


def test_ha_into_mono_lum_master():
    _, ha = _planes(5)
    lum = np.full(ha.shape, 120.0, np.float32)
    out = blend_ha(lum, ha, "L", 1.0, "lighten")
    assert out.shape == lum.shape
    assert (out >= lum - 1e-4).all()
    assert out.max() > lum.max()


def test_blend_validates_inputs_and_keeps_nan():
    rgb, ha = _planes(6)
    with pytest.raises(ValueError):
        blend_ha(rgb, ha, "X", 0.5)
    with pytest.raises(ValueError):
        blend_ha(rgb, ha, "R", 1.5)
    with pytest.raises(ValueError):
        blend_ha(rgb, ha, "R", 0.5, "lighten")  # lighten is a lum mode
    with pytest.raises(ValueError):
        blend_ha(rgb, ha[:10], "R", 0.5)
    ha2 = ha.copy()
    ha2[0, 0] = np.nan
    out = blend_ha(rgb, ha2, "R", 0.5)
    assert np.isnan(out[0, 0]).all()
    assert np.isfinite(out[1:, 1:]).all()


# ------------------------------------------------------------------ session
def _mono_rig(name, response, seed):
    return justin_rig(name=name, bayer=None, instrument="ZWO ASI2600MM Pro", response=response, seed=seed)


def _write(folder, rig, n, filt=None, exptime=60.0):
    rng = np.random.default_rng(rig.seed)
    out = []
    for i in range(n):
        dither = tuple(rng.uniform(-10, 10, 2))
        data = synth.make_light(SKY, rig, exptime, dither, index=i)
        out.append(synth.write_asiair_fits(folder / f"{rig.name}_{filt or 'OSC'}_{i:03d}.fits", data, rig,
                                           exptime=exptime, sky=SKY, index=i, filter_name=filt))
    return out


@pytest.fixture(scope="module")
def mixed(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("mixed")
    s = StackSession.create(tmp / "stack", name="M42 mixed filters")
    s.join("justin", "Justin", host=True)
    s.join("ada", "Ada")
    osc = justin_rig()
    for p in _write(tmp / "in", osc, 3):
        assert s.add_sub("justin", p, rig="osc")["channel"] == "color"
    ha_rig = _mono_rig("mono_ha", (1.0, 0.05, 0.02), seed=31)
    for p in _write(tmp / "in", ha_rig, 3, "Ha 7nm", exptime=180.0):
        r = s.add_sub("ada", p, rig="mono")
        assert r["status"] == "accepted", r["reason"]
        assert r["channel"] == "Ha"
    l_rig = _mono_rig("mono_l", (0.9, 1.0, 0.8), seed=41)
    for p in _write(tmp / "in", l_rig, 2, "Lum", exptime=120.0):
        r = s.add_sub("ada", p, rig="mono")
        assert r["status"] == "accepted", r["reason"]
        assert r["channel"] == "L"
    return s


def test_session_groups_subs_into_per_filter_masters(mixed):
    s = mixed
    rows = {r["channel"]: r for r in s.masters()}
    assert list(rows) == list(CHANNELS)
    assert (rows["color"]["subs"], rows["Ha"]["subs"], rows["L"]["subs"]) == (3, 3, 2)
    assert rows["Ha"]["exposure_s"] == 540.0 and rows["L"]["exposure_s"] == 240.0
    for empty in ("R", "G", "B", "OIII", "SII"):
        assert rows[empty]["empty"] and rows[empty]["subs"] == 0 and not rows[empty]["has_master"]
    assert rows["color"]["primary"] and s.primary_channel() == "color"
    assert rows["Ha"]["members"] == ["Ada"]
    # the shared master stays the color master: Ha/L subs are not averaged into it
    with fits.open(s.root / "outputs" / "master.fits") as h:
        assert h[0].header["NCOMBINE"] == 3
        assert h[0].header["FILTER"] == "OSC"
    with fits.open(s.root / "outputs" / "channels" / "Ha" / "master.fits") as h:
        assert h[0].header["NCOMBINE"] == 3
        assert h[0].header["FILTER"] == "Ha"
        assert h[0].data.ndim == 2  # mono master is one plane
    color = s.channel_master("color")
    ha = s.channel_master("Ha")
    assert color.shape[:2] == ha.shape == s.channel_master("L").shape  # same reference grid
    assert (s.root / "outputs" / "channels" / "Ha" / "preview.jpg").exists()
    st = s.status()
    assert st["primary_channel"] == "color" and len(st["masters"]) == 8


def test_session_blend_ha_into_red_and_lum(mixed):
    s = mixed
    color = s.channel_master("color")
    r = s.blend("R", 0.6, "max")
    assert r["base"] == "color" and r["mode"] == "max"
    with fits.open(r["outputs"]["fits"]) as h:
        out = np.moveaxis(h[0].data, 0, -1)
    ok = np.isfinite(out[..., 0]) & np.isfinite(color[..., 0])
    assert (out[..., 0][ok] >= color[..., 0][ok] - 1e-3).all()
    np.testing.assert_array_equal(out[..., 1][ok], color[..., 1][ok])
    lum = s.blend("L", 0.5)  # default mode for lum
    assert lum["base"] == "L" and lum["mode"] == "lighten"
    assert (s.root / "outputs" / "blend" / "Ha_L" / "preview.jpg").exists()
    assert set(s.status()["blends"]) == {"Ha_R", "Ha_L"}
    with pytest.raises(SessionError):
        s.blend("R", 2.0)


def test_blend_needs_an_ha_master(tmp_path):
    s = StackSession.create(tmp_path / "stack")
    s.join("j", "J")
    for p in _write(tmp_path / "in", justin_rig(), 2):
        s.add_sub("j", p)
    with pytest.raises(SessionError) as e:
        s.blend("R", 0.5)
    assert e.value.code == 409


def test_pulling_out_the_only_ha_subs_removes_the_ha_master(tmp_path):
    s = StackSession.create(tmp_path / "stack")
    s.join("j", "J", host=True)
    s.join("a", "A")
    for p in _write(tmp_path / "in", justin_rig(), 2):
        s.add_sub("j", p)
    for p in _write(tmp_path / "in", _mono_rig("mono_ha", (1.0, 0.05, 0.02), seed=31), 2, "Ha"):
        s.add_sub("a", p)
    assert (s.root / "outputs" / "channels" / "Ha" / "master.fits").exists()
    s.leave("a", remove_subs=True)
    rows = {r["channel"]: r for r in s.masters()}
    assert rows["Ha"]["empty"] and not rows["Ha"]["has_master"]
    assert not (s.root / "outputs" / "channels" / "Ha").exists()
    assert rows["color"]["subs"] == 2


def test_mono_only_session_uses_lum_as_primary(tmp_path):
    s = StackSession.create(tmp_path / "stack")
    s.join("a", "A")
    for p in _write(tmp_path / "in", _mono_rig("mono_l", (0.9, 1.0, 0.8), seed=41), 2, None):
        assert s.add_sub("a", p)["channel"] == "L"  # mono, no FILTER card -> L
    assert s.primary_channel() == "L"
    assert (s.root / "outputs" / "master.fits").exists()
