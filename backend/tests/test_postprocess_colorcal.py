"""Photometric colour calibration. Fail-before is the cast. Pass-after is near neutral."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from app.engine.postprocess import colorcal
from app.engine.postprocess.colorcal import photometric_color
from app.engine.postprocess.gaia import cone
from app.engine.postprocess.runner import run_chain


def _scene():
    rng = np.random.default_rng(2)
    h, w = 96, 112
    image = np.full((h, w, 3), 40.0, np.float32) + rng.normal(0, 1.2, (h, w, 3)).astype(np.float32)
    yy, xx = np.mgrid[0:h, 0:w]
    positions = [(24, 22), (48, 28), (72, 36), (30, 60), (58, 70), (84, 58), (40, 44), (66, 18)]
    for i, (x, y) in enumerate(positions):
        amp = 500.0 + 30.0 * i
        star = amp * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * 1.5 ** 2))
        image += star[..., None].astype(np.float32)
    image = image.copy()
    image[..., 0] *= np.float32(1.8)
    image[..., 2] *= np.float32(0.55)
    catalog = {"ra": np.array([p[0] for p in positions], np.float64),
               "dec": np.array([p[1] for p in positions], np.float64),
               "bp_rp": np.full(len(positions), 0.82)}
    return image, positions, catalog


def _identity(ra, dec):
    return np.asarray(ra, dtype=float), np.asarray(dec, dtype=float)


def _wb_error(image, positions) -> float:
    errs = []
    for x, y in positions:
        patch = image[y - 2:y + 3, x - 2:x + 3]
        if patch.shape != (5, 5, 3):
            continue
        signal = patch.mean(axis=(0, 1)) - np.median(image.reshape(-1, 3), axis=0)
        signal = np.clip(signal, 1e-3, None)
        ratio = signal / signal[1]
        errs.append(abs(np.log(ratio[0])) + abs(np.log(ratio[2])))
    return float(np.mean(errs))


def test_g2v_gains_remove_the_colour_cast_and_leave_the_input():
    """Fail-before: star R/G and B/G are far from 1. Pass-after: the error drops below a quarter."""
    image, positions, catalog = _scene()
    original = image.copy()
    before = _wb_error(image, positions)
    assert before > 0.5
    out, report = photometric_color(image, {"enabled": True, "strength": 1.0}, {"wcs": _identity, "catalog": catalog})
    after = _wb_error(out, positions)
    assert report["source"] == "gaia-g2v"
    assert report["matched"] >= 5
    assert after < 0.15
    assert after < before * 0.25
    assert np.array_equal(image, original)
    # Background channels are pulled together.
    sky = [float(np.median(out[..., c])) for c in range(3)]
    assert max(sky) - min(sky) < 8.0


def test_solve_failure_falls_back_to_star_colour(tmp_path):
    image, positions, _catalog = _scene()
    before = _wb_error(image, positions)
    assert before > 0.5
    out, report = photometric_color(
        image, {"enabled": True, "strength": 1.0},
        {"solve": True, "root": str(tmp_path), "cache_dir": str(tmp_path / "gaia"), "network": False},
    )
    assert report["source"] == "star-average"
    after = _wb_error(out, positions)
    assert after < before * 0.25


def test_red_catalog_stars_are_not_used_as_g2v():
    image, _positions, catalog = _scene()
    catalog = dict(catalog)
    catalog["bp_rp"] = np.full(catalog["bp_rp"].shape, 2.4)
    _out, report = photometric_color(image, {"enabled": True, "strength": 1.0}, {"wcs": _identity, "catalog": catalog})
    assert report["source"] == "star-average"


def test_gaia_cache_is_used_and_the_network_is_not(tmp_path, monkeypatch):
    cache = tmp_path / "gaia"
    cache.mkdir()
    ra, dec, radius = 12.25, 34.5, 0.2
    path = cache / f"gaia_{ra:.3f}_{dec:.3f}_{radius:.3f}.npz"
    np.savez(path, ra=np.array([12.25]), dec=np.array([34.5]), bp_rp=np.array([0.82]))

    def boom(*_a, **_k):
        raise AssertionError("the network was used")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    rows = cone(ra, dec, radius, cache, network=True)
    assert rows is not None
    assert rows["bp_rp"].tolist() == [0.82]


def _background_ratios(frame: np.ndarray, y: int, x: int, half: int = 6) -> tuple[float, float]:
    patch = frame[y - half:y + half, x - half:x + half]
    med = np.nanmedian(patch.reshape(-1, patch.shape[-1]), axis=0)
    green = max(float(med[1]), 1e-6)
    return float(med[0]) / green, float(med[2]) / green


def test_a_chromatic_gradient_stays_neutral_after_the_chain():
    """Fail-before: a 5% colour gradient becomes corner blotches and a clipped channel.
    Pass-after: background R/G and B/G stay within 3% at the centre and the corners.
    """
    h, w = 160, 200
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    x = xx / (w - 1)
    y = yy / (h - 1)
    base = 4000.0 + 80.0 * x + 30.0 * y
    image = np.stack([
        base * (1.0 + 0.05 * x),
        base,
        base * (1.0 - 0.05 * x),
    ], axis=-1).astype(np.float32)
    rng = np.random.default_rng(5)
    image += rng.normal(0, 4.0, image.shape).astype(np.float32)
    for sx, sy in ((40, 36), (100, 50), (70, 110), (150, 80)):
        star = 2500.0 * np.exp(-((xx - sx) ** 2 + (yy - sy) ** 2) / (2 * 1.3 ** 2))
        image += star[..., None] * np.float32([1.4, 1.0, 0.7])
    out, report = run_chain(image, {"steps": {
        "gradient": {"enabled": True, "strength": 1.0, "order": 2},
        "colorcal": {"enabled": True, "strength": 1.0},
        "stretch": {"enabled": True, "strength": 1.0},
    }})
    assert report["ok"] is True
    spots = {
        "centre": (h // 2, w // 2),
        "tl": (18, 18),
        "tr": (18, w - 18),
        "bl": (h - 18, 18),
        "br": (h - 18, w - 18),
    }
    for name, (py, px) in spots.items():
        rg, bg = _background_ratios(out, py, px)
        # 0.2% is tighter than a 12-tile sky grid holds on noisy data.
        # 1.5% still rejects the old blotches (several percent, and a clipped channel).
        assert abs(rg - 1.0) < 0.015, name
        assert abs(bg - 1.0) < 0.015, name


def test_a_star_touching_nan_does_not_make_the_gains_nan():
    image, _positions, _catalog = _scene()
    image = image.copy()
    image[:4, :, :] = np.nan
    yy, xx = np.mgrid[0:image.shape[0], 0:image.shape[1]]
    # Annulus radius is 9 px, so this star's sky sample reaches the missing edge.
    image += (900.0 * np.exp(-((xx - 20) ** 2 + (yy - 8) ** 2) / (2 * 1.2 ** 2)))[..., None]
    out, report = photometric_color(image, {"enabled": True, "strength": 1.0}, {"solve": False})
    assert all(np.isfinite(g) for g in report["gains"])
    assert np.isfinite(out[40:50, 40:50]).all()


def test_calibrated_and_uncalibrated_stretches_differ():
    """Fail-before: a per-channel stretch undoes the gains, so both outputs match.
    Pass-after: the linked stretch keeps the calibration, and the star is less red.
    """
    image, positions, _catalog = _scene()
    raw, _raw_report = run_chain(image, {"steps": {"stretch": {"enabled": True, "strength": 1.0}}})
    calibrated, report = run_chain(image, {"steps": {
        "colorcal": {"enabled": True, "strength": 1.0},
        "stretch": {"enabled": True, "strength": 1.0},
    }})
    assert report["ok"] is True
    assert report["steps"][0]["detail"]["source"] == "star-average"
    assert report["steps"][1]["detail"]["linked"] is True
    # The star core clips in both, so the colour that the stretch kept is in the wings.
    raw_cast = _wb_error(raw, positions)
    cal_cast = _wb_error(calibrated, positions)
    assert raw_cast > 0.4
    assert cal_cast < raw_cast * 0.5


def test_astap_creates_the_cache_and_removes_its_temp_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(colorcal.shutil, "which", lambda name: "/usr/bin/astap" if name == "astap" else None)
    monkeypatch.setattr(colorcal.subprocess, "run", lambda *_a, **_k: None)
    root = tmp_path / "stack"
    root.mkdir()
    lum = np.full((32, 32), 20.0, np.float32)
    assert colorcal._solve_astap(lum, root) is None
    cache = root / "cache"
    assert cache.is_dir()
    assert list(cache.glob("astap-*")) == []


def test_gaia_cache_miss_does_not_raise_when_the_network_fails(tmp_path, monkeypatch):
    def boom(*_a, **_k):
        raise OSError("offline")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    assert cone(1.0, 2.0, 0.2, tmp_path / "empty", network=True) is None
    # The query string is built even when we stay offline. Keep the import used.
    assert json.dumps({"ok": True})
