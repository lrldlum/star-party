"""The Live view is always auto-stretched (flatten + unlinked STF, sky at 0.25), whatever the calibration."""
import numpy as np
import pytest
from PIL import Image

from app.engine.session import StackSession
from app.engine.stretch import live_autostretch

H, W = 600, 900


def _scene(seed=0):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    sky = np.zeros((H, W, 3), np.float32)
    for _ in range(400):  # stars
        y, x, f = rng.uniform(0, H), rng.uniform(0, W), rng.uniform(0.02, 0.6)
        sky += (f * np.exp(-((yy - y) ** 2 + (xx - x) ** 2) / 2.0))[..., None]
    gal = 0.02 * np.exp(-((yy - 260) ** 2 + (xx - 420) ** 2) / (2 * 35.0 ** 2))  # faint galaxy
    sky += np.stack([gal * 1.2, gal, gal * 0.8], axis=-1)
    return sky, rng


def _path(kind, seed=0):
    sky, rng = _scene(seed)
    level = np.array([0.04, 0.045, 0.05], np.float32)  # sky glow, a bit blue
    img = sky + level
    if kind in ("uncalibrated", "darks_only"):  # no flats: vignetting + an off-centre glow
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        r2 = ((xx - W * 0.55) ** 2 + (yy - H * 0.45) ** 2) / (W / 2) ** 2
        img = img * (1 - 0.45 * r2)[..., None]
        img = img + (0.01 * np.exp(-((xx - 80) ** 2 + (yy - 560) ** 2) / (2 * 150.0 ** 2)))[..., None]
    if kind in ("uncalibrated", "flats_only"):  # no darks/bias: pedestal + hot pixels
        img = img + np.array([0.1, 0.12, 0.09], np.float32)
        hot = rng.integers(0, H * W, 300)
        img.reshape(-1, 3)[hot] += 0.8
    img = img + rng.normal(0, 0.002, img.shape).astype(np.float32)
    img[:4] = np.nan  # registration edge
    return img


def _tile(d, y, x, s=60):
    t = d[y:y + s, x:x + s]
    return np.median(t, axis=(0, 1))


@pytest.mark.parametrize("kind", ["uncalibrated", "darks_only", "flats_only", "full"])
def test_live_view_is_stretched_flat_and_neutral_on_every_calibration_path(kind):
    d, rep = live_autostretch(_path(kind))
    assert d.shape == (H, W, 3) and d.min() >= 0 and d.max() <= 1
    sky = np.median(d[10:], axis=(0, 1))
    assert np.allclose(sky, 0.25, atol=0.03), sky  # STF: sky at 0.25 in every channel
    assert np.ptp(sky) < 0.02, sky  # neutral background, no colour cast
    corners = [_tile(d, 20, 20), _tile(d, 20, W - 80), _tile(d, H - 80, 20), _tile(d, H - 80, W - 80)]
    centre = _tile(d, H // 2 - 30, W // 2 + 120)
    for c in corners:
        assert np.abs(c.mean() - centre.mean()) < 0.06, (kind, c, centre)  # no dark corners / vignetting
    galaxy = d[250:270, 410:430].mean()
    assert galaxy > sky.mean() + 0.08, (galaxy, sky)  # the object survives the flattening
    assert rep["mode"] == "live_stf"


def test_session_preview_ignores_stored_manual_stretch(tmp_path):
    s = StackSession.create(tmp_path / "st")
    with s._locked():
        s.m["stretch"].update(mode="linear", black_point=0.0, midtones=0.5, background_neutralization=False)
    s.write_preview(_path("uncalibrated", seed=3))
    a = np.asarray(Image.open(tmp_path / "st" / "outputs" / "preview.png").convert("RGB")).astype(float) / 255
    sky = np.median(a[10:], axis=(0, 1))
    assert np.allclose(sky, 0.25, atol=0.04), sky
    assert s.m["last_render"]["report"]["live"]["mode"] == "live_stf"


@pytest.mark.parametrize("kind", ["uncalibrated", "full"])
def test_full_resolution_live_matches_preview_look(kind):
    """Fullscreen zoom to 1:1: the full-size render has the preview's sky (0.25, neutral) and no dark corners."""
    from app.engine.stretch import live_autostretch_full

    img = _path(kind)
    full, rep = live_autostretch_full(img, 3)
    assert full.shape == img.shape and rep["factor"] == 3
    small, _ = live_autostretch(img.reshape(H // 3, 3, W // 3, 3, 3).mean(axis=(1, 3)))
    sky_full = np.median(full[20:].reshape(-1, 3), axis=0)
    sky_small = np.median(small[10:].reshape(-1, 3), axis=0)
    assert np.allclose(sky_full, 0.25, atol=0.04), sky_full
    assert np.allclose(sky_full, sky_small, atol=0.03), (sky_full, sky_small)
    corners = [full[10:60, :50], full[10:60, -50:], full[-50:, :50], full[-50:, -50:]]
    assert all(abs(float(np.median(c)) - 0.25) < 0.06 for c in corners)
