"""Round 3: narrowband into any channel, RGB combine, and combine -> color."""
import numpy as np
import pytest
from astropy.io import fits

from app.engine.channels import (BLEND_MODES, COMBINE_MODES, blend_narrowband, blend_rgb_into_color,
                                 combine_rgb, product_label, product_name)
from app.engine.session import SessionError, StackSession
from engine_helpers import justin_rig
from test_channels import _mono_rig, _write


def _scene(seed=0, n=48):
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:n, 0:n] / n
    blob = np.exp(-((x - .5) ** 2 + (y - .5) ** 2) / 0.02)
    base = 0.1 + rng.normal(0, 0.002, (n, n))
    rgb = np.stack([base + 0.2 * blob, base + 0.15 * blob, base + 0.1 * blob], -1).astype(np.float32)
    nb = (0.05 + 0.6 * blob + rng.normal(0, 0.002, (n, n))).astype(np.float32)
    return rgb, nb, blob > 0.5


@pytest.mark.parametrize("source", ["Ha", "OIII", "SII"])
@pytest.mark.parametrize("target", ["R", "G", "B"])
def test_narrowband_goes_into_only_the_target_plane(source, target):
    rgb, nb, neb = _scene()
    out = blend_narrowband(rgb, nb, target, 0.8, source=source)
    k = "RGB".index(target)
    for p in range(3):
        if p == k:
            assert out[..., p][neb].mean() > rgb[..., p][neb].mean() + 0.01
        else:
            np.testing.assert_array_equal(out[..., p], rgb[..., p])


def test_oiii_into_green_modes_and_zero_strength():
    rgb, nb, _ = _scene(1)
    for mode in BLEND_MODES["G"]:
        np.testing.assert_array_equal(blend_narrowband(rgb, nb, "G", 0.0, mode, source="OIII"), rgb)
    with pytest.raises(ValueError):
        blend_narrowband(rgb, nb, "G", 0.5, source="Hb")
    with pytest.raises(ValueError):
        blend_narrowband(rgb, nb, "green", 0.5, "lighten", source="OIII")  # lighten is lum-only


def test_product_names_use_astro_naming():
    assert product_name("Ha", "R") == "HaRGB"
    assert product_name("Ha", "L") == "HaLRGB"
    assert product_name("OIII", "L") == "OIIILRGB"
    assert product_name("OIII", "G") == "RGB+OIII>G"
    assert product_name("SII", "R") == "RGB+SII>R"


def test_combine_rgb_normalizes_background_and_scale():
    rgb, _, neb = _scene(2)
    r = rgb[..., 0] * 3 + 0.5  # very different level and scale per filter
    g = rgb[..., 1] * 0.5 + 0.02
    b = rgb[..., 2]
    out = combine_rgb(r, g, b)
    assert out.shape == rgb.shape
    sky = ~neb
    meds = [float(np.median(out[..., c][sky])) for c in range(3)]
    assert max(meds) - min(meds) < 0.01
    tops = [float(np.percentile(out[..., c], 99.5) - np.median(out[..., c])) for c in range(3)]
    assert max(tops) / min(tops) < 1.05
    w = combine_rgb(r, g, b, weights=(2.0, 1.0, 1.0))
    assert w[..., 0][neb].mean() > out[..., 0][neb].mean() * 1.5
    with pytest.raises(ValueError):
        combine_rgb(r, g[:10], b)
    with pytest.raises(ValueError):
        combine_rgb(r, g, b, weights=(1, 1, -1))
    g2 = g.copy()
    g2[0, 0] = np.nan
    assert np.isnan(combine_rgb(r, g2, b)[0, 0]).all()


def test_rgb_into_color_strength_and_modes():
    rgb, _, neb = _scene(3)
    color = rgb.copy()
    color[..., 2] *= 0.3  # weak blue in the OSC master
    comp = combine_rgb(*(rgb[..., c] for c in range(3)))
    assert COMBINE_MODES == ("average", "lighten")
    np.testing.assert_allclose(blend_rgb_into_color(color, comp, 0.0), color, atol=1e-6)
    half = blend_rgb_into_color(color, comp, 0.5, "average")
    full = blend_rgb_into_color(color, comp, 1.0, "average")
    assert color[..., 2][neb].mean() < half[..., 2][neb].mean() < full[..., 2][neb].mean() + 1e-6
    light = blend_rgb_into_color(color, comp, 1.0, "lighten")
    ok = np.isfinite(light) & np.isfinite(color)
    assert (light[ok] >= color[ok] - 1e-5).all()
    with pytest.raises(ValueError):
        blend_rgb_into_color(color, comp, 0.5, "screen")
    with pytest.raises(ValueError):
        blend_rgb_into_color(color, comp, 1.5)


@pytest.fixture(scope="module")
def lrgb(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("lrgb")
    s = StackSession.create(tmp / "stack", name="M42 LRGB")
    s.join("j", "J", host=True)
    for p in _write(tmp / "in", justin_rig(), 2):
        s.add_sub("j", p, rig="osc")
    for ch, filt, resp, seed in (("R", "Red", (1, .05, .02), 51), ("G", "Green", (.05, 1, .05), 52),
                                 ("OIII", "OIII 7nm", (.02, .6, 1), 53)):
        for p in _write(tmp / "in", _mono_rig(f"m_{ch}", resp, seed), 2, filt, exptime=120.0):
            assert s.add_sub("j", p, rig="mono")["channel"] == ch
    return s, tmp


def test_combine_names_the_missing_channel_then_works(lrgb):
    s, tmp = lrgb
    with pytest.raises(SessionError) as e:
        s.combine()
    assert e.value.code == 409 and "missing B" in str(e.value) and "R" not in str(e.value).split("missing")[1]
    for p in _write(tmp / "in", _mono_rig("m_B", (.02, .05, 1), 54), 2, "Blue", exptime=120.0):
        assert s.add_sub("j", p, rig="mono")["channel"] == "B"
    before = s.channel_master("R").copy()
    r = s.combine(weights=(1.0, 1.0, 1.2), strength=0.6, mode="lighten")
    assert r["base"] == "color" and r["mode"] == "lighten" and r["weights"] == [1.0, 1.0, 1.2]
    with fits.open(r["outputs"]["rgb"]["fits"]) as h:
        assert h[0].header["FILTER"] == "RGB" and h[0].header["NCOMBINE"] == 6
    with fits.open(r["outputs"]["color"]["fits"]) as h:
        assert h[0].header["FILTER"] == "OSC+RGB" and h[0].header["NCOMBINE"] == 8
    np.testing.assert_array_equal(s.channel_master("R"), before)  # filter masters untouched
    assert s.status()["combine"]["strength"] == 0.6


def test_session_oiii_into_green_saves_its_own_fits(lrgb):
    s, _ = lrgb
    r = s.blend("G", 0.7, "screen", source="OIII")
    assert r["key"] == "OIII_G" and r["name"] == "RGB+OIII>G"
    with fits.open(r["outputs"]["fits"]) as h:
        assert h[0].header["FILTER"] == "RGB+OIII>G"
    assert "OIII_G" in s.status()["blends"]
    with pytest.raises(SessionError) as e:
        s.blend("R", 0.5, source="SII")
    assert e.value.code == 409 and "SII" in str(e.value)


def _stars_scene(seed=11, n=64):
    rgb, nb, _ = _scene(seed, n)
    rng = np.random.default_rng(seed)
    ys, xs = rng.integers(0, n, 20), rng.integers(0, n, 20)
    rgb = rgb.copy()
    rgb[ys, xs] = 3.0  # star cores far above the white point
    nb = nb.copy()
    nb[ys[:5], xs[:5]] = 4.0
    return rgb, nb


@pytest.mark.parametrize("target", ["R", "G", "B", "L"])
@pytest.mark.parametrize("strength", [0.3, 1.0])
def test_lighten_screen_max_never_darken(target, strength):
    rgb, nb = _stars_scene()
    for mode in BLEND_MODES[target]:
        out = blend_narrowband(rgb, nb, target, strength, mode, source="Ha")
        assert (out >= rgb - 1e-5).all(), (target, mode, float((rgb - out).max()))
        mono = blend_narrowband(rgb[..., 0], nb, target, strength, mode, source="Ha")
        assert (mono >= rgb[..., 0] - 1e-5).all(), (target, mode)


def test_lum_lighten_adds_detail():
    rgb, nb, neb = _scene(12)
    out = blend_narrowband(rgb, nb, "L", 1.0, "lighten")
    assert out.mean(-1)[neb].mean() > rgb.mean(-1)[neb].mean() * 1.2


def test_save_labels():
    assert [product_label("Ha", "R"), product_label("Ha", "L"), product_label("OIII", "G"), product_label("SII", "R")] == \
        ["HaRGB", "HaLRGB", "RGB + OIII", "RGB + SII"]
