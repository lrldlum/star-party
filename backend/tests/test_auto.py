"""Auto blend: recipes, palettes, continuum subtraction, look statistics and reference matching."""
import json

import numpy as np
import pytest

from app.engine import auto
from app.engine.session import SessionError, StackSession
from engine_helpers import justin_rig
from test_channels import _mono_rig, _write


def _masters(seed=0, n=64):
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:n, 0:n] / n
    blob = lambda cx, cy, s: np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / (2 * s * s))  # noqa: E731
    stars = np.zeros((n, n))
    stars[rng.integers(0, n, 12), rng.integers(0, n, 12)] = 0.8
    cont = 0.02 + 0.2 * blob(.5, .5, .25) + stars + rng.normal(0, 0.003, (n, n))
    ha = 0.02 + blob(.5, .5, .2) + 0.05 * stars + rng.normal(0, 0.003, (n, n))
    o3 = 0.02 + 0.5 * blob(.55, .45, .1) + 0.05 * stars + rng.normal(0, 0.003, (n, n))
    s2 = 0.02 + 0.3 * blob(.35, .6, .12) + 0.05 * stars + rng.normal(0, 0.003, (n, n))
    color = np.stack([cont + 0.3 * ha, cont + 0.1 * o3, cont + 0.15 * o3], -1)
    f = lambda a: a.astype(np.float32)  # noqa: E731
    return {"color": f(color), "Ha": f(ha), "OIII": f(o3), "SII": f(s2), "R": f(color[..., 0]),
            "G": f(color[..., 1]), "B": f(color[..., 2]), "L": f(color.mean(-1))}, stars > 0


@pytest.mark.parametrize("have,filt,expected", [
    ({"color"}, None, "Color"),
    ({"color"}, "L-eXtreme", "HOO"),
    ({"color"}, "ZWO Duo-Band", "HOO"),
    ({"color", "Ha"}, None, "HaRGB"),
    ({"Ha", "OIII"}, None, "HOO"),
    ({"Ha", "OIII", "SII"}, None, "SHO"),
    ({"L", "R", "G", "B", "Ha"}, None, "HaLRGB"),
    ({"R", "G", "B", "OIII"}, None, "RGB+NB"),
    ({"color", "Ha", "OIII"}, None, "RGB+NB"),
])
def test_recipe_rules(have, filt, expected):
    assert auto.choose_recipe(have, filt) == expected


def test_continuum_subtraction_removes_stars_keeps_the_line():
    m, stars = _masters(1)
    c = auto.continuum_subtract(m["Ha"], m["R"], nb_bw=7, bb_bw=100)
    neb = auto.to_unit(m["Ha"]) > 0.6
    # star-to-nebula ratio drops after removing the broadband continuum
    before = np.median(m["Ha"][stars]) / np.median(m["Ha"][neb & ~stars])
    after = np.median(c[stars]) / np.median(c[neb & ~stars])
    assert after < before
    with pytest.raises(ValueError):
        auto.continuum_subtract(m["Ha"], m["R"], nb_bw=120, bb_bw=100)


def test_palettes_put_lines_where_they_belong():
    m, _ = _masters(2)
    h = auto.hoo(m["Ha"], m["OIII"])
    np.testing.assert_allclose(h[..., 1], h[..., 2])
    np.testing.assert_allclose(h[..., 0], auto.to_unit(m["Ha"]))
    s = auto.sho(m["SII"], m["Ha"], m["OIII"])
    np.testing.assert_allclose(s[..., 1], auto.to_unit(m["Ha"]))
    fx = auto.foraxx(m["Ha"], m["OIII"], m["SII"])
    assert fx.shape == s.shape and 0 <= fx.min() and fx.max() <= 1
    np.testing.assert_allclose(fx[..., 2], auto.to_unit(m["OIII"]))
    fo = auto.foraxx(m["Ha"], m["OIII"])  # no SII: red falls back to Ha
    np.testing.assert_allclose(fo[..., 0], auto.to_unit(m["Ha"]), atol=1e-6)


def test_dualband_extraction():
    c = np.zeros((4, 4, 3), np.float32)
    c[..., 0], c[..., 1], c[..., 2] = 1.0, 0.2, 0.4
    ha, o3 = auto.extract_dualband(c)
    assert ha.mean() == 1.0 and np.isclose(o3.mean(), 0.3)


def test_stats_and_scores():
    m, _ = _masters(3)
    red = auto.image_stats(auto.hoo(m["Ha"], m["Ha"] * 0 + 0.02))
    teal = auto.image_stats(auto.hoo(m["Ha"] * 0 + 0.02, m["OIII"]))
    assert len(red["hue_hist"]) == 18 and abs(sum(red["hue_hist"]) - 1) < 1e-6
    assert np.argmax(red["hue_hist"]) in (0, 17)  # red hue
    assert 8 <= np.argmax(teal["hue_hist"]) <= 11  # cyan
    assert auto.distance(red, red)["total"] < 1e-9 and auto.match_score(0) == 100
    assert auto.distance(red, teal)["total"] > 0.5 and auto.match_score(auto.distance(red, teal)["total"]) < 50
    json.dumps(red)  # derived numbers only


def test_target_names():
    assert auto.normalize_target("Messier 042") == "M42"
    assert auto.normalize_target("NGC 7000") == "NGC7000"
    assert auto.normalize_target("Orion Nebula") == "M42"
    assert auto.resolve_target(None, "", "M42 mixed filters") == "M42"
    assert auto.resolve_target("north america nebula tonight") == "NGC7000"
    assert auto.resolve_target("my backyard") is None


def test_auto_picks_the_candidate_closest_to_the_references():
    m, _ = _masters(4)
    have = {k: m[k] for k in ("Ha", "OIII")}
    hoo_ref = auto.image_stats(auto.hoo(m["Ha"], m["OIII"], 0.4))
    prov = auto.FixtureProvider(data={"M42": [{"title": "ref", "url": "https://example.test/1", "palette": "HOO",
                                               "stats": hoo_ref}] * 3})
    res, img = auto.auto_blend(have, "Messier 42", prov)
    assert res.recipe == "HOO" and res.params == {"palette": "HOO", "ha_in_green": 0.4} and res.score >= 95
    assert res.band == "Good" and 0 < res.best < len(res.candidates) - 1
    assert res.compared == 3 and res.target == "M42" and "3 reference images of M42" in res.reason
    assert img.shape == m["color"].shape and res.references[0]["url"] == "https://example.test/1"
    none, _ = auto.auto_blend(have, "M1", prov)
    assert none.compared == 0 and none.score == 0 and "no reference images" in none.reason


def test_auto_harbg_strengths_scale_with_snr():
    m, _ = _masters(5)
    fam, cands, reason = auto.build_candidates({"color": m["color"], "Ha": m["Ha"]}, {"color": 2700, "Ha": 3600})
    assert fam == "HaRGB" and len(cands) == len(auto.SCALE_STEPS) and "Ha SNR" in reason
    scales = [c.params["scale"] for c in cands]
    assert scales == sorted(scales) and scales[0] > 0
    reds = [c.image[..., 0].mean() for c in cands]
    assert reds == sorted(reds)  # more Ha -> redder


def test_mock_fixture_is_labelled_and_loads():
    p = auto.FixtureProvider()
    refs = p.references("M42", "HaRGB")
    assert refs and all(r.palette == "HaRGB" and r.url.startswith("mock://") for r in refs)
    assert "MOCK" in p.data["_note"]


def test_astrobin_provider_keeps_only_numbers(tmp_path):
    from io import BytesIO

    from PIL import Image

    buf = BytesIO()
    mm = _masters(6)[0]
    Image.fromarray((auto.hoo(mm["Ha"], mm["OIII"]) * 255).astype(np.uint8)).save(buf, "JPEG")
    calls = []

    class R:
        def __init__(self, data=None, content=b""):
            self._d, self.content = data, content

        def raise_for_status(self):
            pass

        def json(self):
            return self._d

    class Http:
        def get(self, url, params=None):
            calls.append((url, params))
            if "api/v1/image" in url:
                assert params["subjects"] == "M42" and params["api_key"] == "k" and params["api_secret"] == "s"
                return R({"objects": [{"title": "M42 in HOO", "hash": "abc", "likes": 9,
                                       "url_regular": "https://cdn.test/abc.jpg"}]})
            return R(content=buf.getvalue())

    prov = auto.AstroBinProvider("k", "s", cache_dir=tmp_path, http=Http())
    refs = prov.references("Messier 42", "HOO")
    assert len(refs) == 1 and refs[0].palette == "HOO" and refs[0].url == "https://www.astrobin.com/abc/"
    cached = json.loads((tmp_path / "astrobin_M42.json").read_text())
    assert set(cached[0]) == {"title", "url", "palette", "stats"}  # no pixels, no image URL
    assert not list(tmp_path.glob("*.jpg"))
    n = len(calls)
    prov.references("M42")  # served from the derived-number cache
    assert len(calls) == n


def test_session_auto_blend_saves_its_own_fits(tmp_path):
    s = StackSession.create(tmp_path / "stack", name="M42 auto")
    s.join("j", "J", host=True)
    with pytest.raises(SessionError):
        s.auto_blend()
    for p in _write(tmp_path / "in", justin_rig(), 2):
        s.add_sub("j", p, rig="osc")
    for p in _write(tmp_path / "in", _mono_rig("m_ha", (1.0, .05, .02), 31), 2, "Ha", exptime=180.0):
        s.add_sub("j", p, rig="mono")
    r = s.auto_blend(provider=auto.FixtureProvider())
    assert r["recipe"] == "HaRGB" and r["target"] == "M42" and r["compared"] > 0 and r["provider"] == "fixture"
    from astropy.io import fits
    with fits.open(r["outputs"]["fits"]) as h:
        assert h[0].header["FILTER"] == "HaRGB"
    assert s.status()["auto"]["recipe"] == "HaRGB"


def _ref_at(masters, fam, x):
    f = auto._Family(fam, masters, {}, None, {k: auto.snr_of(v) for k, v in masters.items()})
    return auto.image_stats(f.make(x).image)


@pytest.mark.parametrize("target_scale", [0.05, 0.12, 5.0])
def test_strength_search_extends_until_the_pick_is_inside(target_scale):
    m, _ = _masters(7)
    have = {"color": m["color"], "Ha": m["Ha"]}
    ref = _ref_at(have, "HaRGB", target_scale)
    prov = auto.FixtureProvider(data={"M42": [{"title": "r", "url": "https://example.test/r", "palette": "HaRGB", "stats": ref}]})
    res, _ = auto.auto_blend(have, "M42", prov)
    scales = [c["params"]["scale"] for c in res.candidates]
    assert scales == sorted(scales)
    if auto.SCALE_MIN < target_scale < auto.SCALE_MAX / 1.4:
        assert 0 < res.best < len(res.candidates) - 1, (scales, res.best)
    assert abs(np.log(res.params["scale"] / target_scale)) < np.log(1.5)


def test_recommended_is_the_best_scoring_family():
    m, _ = _masters(8)
    have = {k: m[k] for k in ("color", "L", "R", "G", "B", "Ha", "OIII")}
    assert auto.eligible_recipes(set(have)) == ["HaLRGB", "HaRGB", "RGB+NB"]
    ref = _ref_at(have, "HaRGB", 1.0)
    prov = auto.FixtureProvider(data={"M42": [{"title": "r", "url": "https://example.test/r", "palette": "HaRGB", "stats": ref}]})
    res, _ = auto.auto_blend(have, "M42", prov)
    assert res.score == max(f["score"] for f in res.families)
    assert res.score == max(c["score"] for c in res.candidates)
    assert res.recipe == "HaRGB" and "also tried" in res.reason


def test_score_bands():
    assert [auto.score_band(s) for s in (90, 60, 59, 40, 39, None)] == ["Good", "Good", "Close", "Close", "Weak", "None"]


def test_palette_editor_renders():
    m, _ = _masters(9)
    have = {"Ha": m["Ha"], "OIII": m["OIII"]}
    a, b = auto.palette_image(have, "HOO", 0.0), auto.palette_image(have, "HOO", 0.5)
    assert b[..., 1].mean() > a[..., 1].mean()  # more Ha in green
    assert auto.palette_image(have, "Foraxx").shape == a.shape
    with pytest.raises(ValueError):
        auto.palette_image(have, "SHO")
    with pytest.raises(ValueError):
        auto.palette_image(have, "HOO", 0.9)
    with pytest.raises(ValueError):
        auto.palette_image({"Ha": m["Ha"]}, "HOO")


# ------------------------------------------------ where Auto's "darker" pixels come from (round 5)
@pytest.mark.parametrize("fam,have", [("HaRGB", {"color", "Ha"}), ("HaRGB", {"R", "G", "B", "Ha"}),
                                      ("RGB+NB", {"color", "Ha", "OIII"}), ("RGB+NB", {"R", "G", "B", "OIII", "SII"})])
def test_auto_line_blends_never_darken_the_base(fam, have):
    """Adding a continuum-subtracted line only adds signal (linear), and Auto shows the result with the base's
    own stretch plus a roll-off, so every pixel of After is >= Before (the base with the same display curve).
    Any 'darker' pixels against a differently stretched Color preview are display differences, not the blend."""
    m, _ = _masters(3)
    m = {k: v for k, v in m.items() if k in have}
    snr = {k: auto.snr_of(v) for k, v in m.items()}
    f = auto._Family(fam, m, {}, None, snr)
    for s in (0.3, 1.0, 3.0, 6.0):
        img = np.array(f.base, np.float32, copy=True)
        for nb in f.lines:
            for plane in ({"Ha": (0,), "SII": (0,), "OIII": (1, 2)}[nb]):
                line = auto.continuum_subtract(m[nb], img[..., plane], auto.BANDWIDTH_NM[nb])
                added = auto.add_line(img[..., plane], line, s) - img[..., plane]
                assert added.min() >= 0  # continuum subtraction never takes signal away from the channel
                img[..., plane] += added
        c = f.make(s)
        assert (c.image >= f.base_unit - 1e-6).all(), (fam, s, float((f.base_unit - c.image).max()))
        assert c.image.max() < 0.94  # highlight shoulder: no clipped (blown) core


def test_auto_soft_add_and_shoulder_are_monotonic():
    b = np.linspace(0, 1, 101)
    new = b + np.linspace(0, 5, 101)
    out = auto.soft_add(b, new)
    assert (out >= b - 1e-12).all() and (out <= 1).all() and (out[:-1] < 1).all() and (np.diff(auto.shoulder(np.linspace(0, 2, 201))) >= 0).all()
    assert np.allclose(auto.shoulder(np.array([0.1, 0.5])), [0.1, 0.5])


def test_palettes_are_pure_channel_remaps():
    """HOO / Foraxx put the stretched Ha and OIII masters into R/G/B; their difference from the Color master
    is remapping, nothing is darkened by a blend."""
    m, _ = _masters(4)
    h, o = auto.to_unit(m["Ha"]), auto.to_unit(m["OIII"])
    img = auto.hoo(m["Ha"], m["OIII"], 0.2)
    assert np.allclose(img[..., 0], h) and np.allclose(img[..., 2], o) and np.allclose(img[..., 1], 0.2 * h + 0.8 * o)
    fx = auto.foraxx(m["Ha"], m["OIII"])
    assert np.allclose(fx[..., 2], o) and np.allclose(fx[..., 0], h)  # no SII: red is Ha
    assert (fx[..., 1] >= np.minimum(h, o) - 1e-6).all() and (fx[..., 1] <= np.maximum(h, o) + 1e-6).all()


def test_auto_halrgb_darkening_is_the_l_swap_not_the_ha():
    """HaLRGB swaps in the L master's luminance (LRGB). The few pixels darker than the Color base are already
    darker at Ha scale 0, so they come from the L swap. Adding Ha never lowers luminance or red; G and B can dip
    by a hair (< 3/255) because LRGB keeps luminance = L while red rises: a hue shift toward red, not darkening."""
    m, _ = _masters(3)
    m = {k: v for k, v in m.items() if k in {"R", "G", "B", "L", "Ha"}}
    f = auto._Family("HaLRGB", m, {}, None, {k: auto.snr_of(v) for k, v in m.items()})
    lrgb0 = f.make(0.0).image
    swap = (f.base_unit - lrgb0) > 2 / 255
    for s in (0.5, 1.0, 2.0, 4.0):
        img = f.make(s).image
        assert (img.mean(-1) >= lrgb0.mean(-1) - 1e-6).all() and (img[..., 0] >= lrgb0[..., 0] - 1e-6).all()
        assert (img >= lrgb0 - 3 / 255).all()
        assert ((f.base_unit - img) > 2 / 255).sum() <= swap.sum()
