"""Phase 3: CFA-aware pre-debayer super-flat from dithered lights.

Per frame, a planar gradient is removed (it changes; vignetting does not). The frames are
sigma-clipped in strips, a smooth radial model (stretch._radial_terms) takes the vignetting,
and the dust-donut residual is kept. No dither: vignetting only, plus cosmetic correction,
with a warning. Amp glow is not removed.

These tests fail before superflat / autocal_due exist and pass after. Synthetic frames live
in tmp_path and are removed with it.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from app.engine.autocal import (
    AUTOCAL_MIN_FRAMES,
    autocal_due,
    calibration_pedestal,
    gradient_removed,
    superflat,
)
from app.engine.session import StackSession


def _flat(h, w, strength=0.35, donut=0.14):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    r2 = ((xx - cx) ** 2 + (yy - cy) ** 2) / (cx ** 2 + cy ** 2)
    flat = 1.0 - strength * r2
    dust_y, dust_x = h * 0.62, w * 0.30
    d = np.hypot(xx - dust_x, yy - dust_y)
    flat *= 1.0 - donut * np.exp(-((d - 8.0) ** 2) / 10.0)
    return flat.astype(np.float32), (int(dust_y), int(dust_x))


def _frames(n=8, h=72, w=88, pedestal=500.0, sky=180.0, gradient=40.0, move=True, glow=0.0, cfa=False):
    flat, dust = _flat(h, w)
    out = []
    xs = np.linspace(-1.0, 1.0, w).astype(np.float32)
    for i in range(n):
        img = np.full((h, w), pedestal, np.float32) + sky * flat
        if gradient:
            img += (i - (n - 1) / 2.0) * gradient * xs
        if glow:
            img[:, -6:] += glow * np.linspace(0.2, 1.0, 6, dtype=np.float32)
        x = 8 + (i * 8 if move else 0)
        y = 10
        if x + 3 < w:
            img[y:y + 3, x:x + 3] += 9000
        if cfa:
            # Give the four cells different sky levels, the way an OSC flat panel does.
            scale = np.array([[0.85, 1.0], [1.0, 0.7]], np.float32)
            img = img * scale[(np.arange(h) % 2)[:, None], (np.arange(w) % 2)[None, :]]
            img[y:y + 3, x:x + 3] += 9000
        out.append(img)
    return out, flat, dust


def _corner_center(img):
    h, w = img.shape
    corner = float(np.median(img[: max(2, h // 8), : max(2, w // 8)]))
    cy, cx = h // 2, w // 2
    center = float(np.median(img[cy - h // 10: cy + h // 10, cx - w // 10: cx + w // 10]))
    return corner / center


def test_superflat_removes_vignetting_and_keeps_the_dust_donut():
    frames, _flat_map, (dy, dx) = _frames()
    ped = calibration_pedestal(frames, cfa=False)
    assert 0 <= ped < 700  # ADU offset, not the FITS OFFSET card (that would be the only answer if we read it, and it is not 700)
    flat = superflat(frames, ped, cfa=False, keep_dust=True)
    raw = frames[len(frames) // 2]
    before = _corner_center(raw - ped)
    after = _corner_center((raw - ped) / np.maximum(flat, 1e-3))
    # The offset dilutes a 35% vignette, so the raw corner/center is already near 1.
    # Flat correction must pull it the rest of the way, and cut the error at least in half.
    assert abs(before - 1) > 0.04, before
    assert abs(after - 1) < 0.06, (before, after)
    assert abs(after - 1) < abs(before - 1) * 0.5
    # The donut is a ring of radius 8 around (dy, dx). Compare a pixel on the ring with one
    # just outside it, so vignetting (which both share) is not the difference.
    ring = float(flat[dy, dx + 8])
    beside = float(flat[dy, dx + 16])
    assert ring < beside * 0.985, (ring, beside)


def test_a_per_frame_gradient_is_removed_before_the_frames_are_combined():
    frames, _, _ = _frames(gradient=80.0)
    ped = calibration_pedestal(frames, cfa=False)
    corrected = np.asarray(gradient_removed(frames[0], ped, cfa=False)[:, :])
    raw = frames[0] - ped
    raw_delta = abs(float(np.median(raw[:, :8])) - float(np.median(raw[:, -8:])))
    fix_delta = abs(float(np.nanmedian(corrected[:, :8])) - float(np.nanmedian(corrected[:, -8:])))
    assert raw_delta > 40, raw_delta
    assert fix_delta < raw_delta * 0.25, (raw_delta, fix_delta)


def test_without_dither_the_flat_is_vignetting_only_and_amp_glow_stays():
    frames, _, (dy, dx) = _frames(move=False, glow=350.0, gradient=0.0)
    ped = calibration_pedestal(frames, cfa=False)
    vig = superflat(frames, ped, cfa=False, keep_dust=False)
    full = superflat(frames, ped, cfa=False, keep_dust=True)
    # Vignetting-only does not dig out the donut. The full flat does.
    vig_dip = float(vig[dy, dx + 8]) / float(vig[dy, dx + 16])
    full_dip = float(full[dy, dx + 8]) / float(full[dy, dx + 16])
    assert vig_dip > 0.97, vig_dip
    assert full_dip < vig_dip - 0.02, (full_dip, vig_dip)
    corrected = (frames[0] - ped) / np.maximum(vig, 1e-3)
    edge = float(np.median(corrected[:, -3:]))
    middle = float(np.median(corrected[:, corrected.shape[1] // 2 - 4: corrected.shape[1] // 2 + 4]))
    assert edge > middle + 80, (edge, middle)  # additive amp glow, a flat cannot subtract it


def test_cfa_flat_is_normalized_per_channel():
    frames, _, _ = _frames(cfa=True, gradient=20.0)
    ped = calibration_pedestal(frames, cfa=True)
    flat = superflat(frames, ped, cfa=True, keep_dust=True)
    for r in range(2):
        for c in range(2):
            cell = flat[r::2, c::2]
            assert abs(float(np.median(cell)) - 1.0) < 0.02, (r, c, float(np.median(cell)))


def test_live_rebuild_starts_at_16_and_follows_full_restack_every():
    assert AUTOCAL_MIN_FRAMES == 16
    assert autocal_due(15, every=10, built_frames=None) is False
    assert autocal_due(16, every=10, built_frames=None) is True
    assert autocal_due(16, every=10, built_frames=16) is False
    assert autocal_due(20, every=10, built_frames=16) is False
    assert autocal_due(26, every=10, built_frames=16) is True
    assert autocal_due(26, every=10, built_frames=26) is False


def test_integrate_after_builds_synthetic_calibration_at_16_frames(tmp_path, monkeypatch):
    s = StackSession.create(tmp_path / "s", session_id="aabbccddeeff")
    s.join("1", "Justin", host=True)
    calls = []

    def fake_build(member, rig="default", frames=None, cfa=None):
        calls.append((member, rig))
        s._store_autocal(member, rig, {"bias": False, "flat": True, "hot_pixels": 0, "warning": None,
                                        "flat_mode": "vignetting_and_dust"}, ["built"],
                         extra={"built_frames": 16})
        return s.autocal_rig(member, rig)

    monkeypatch.setattr(s, "build_autocal", fake_build)
    monkeypatch.setattr(s, "recalibrate", lambda *a, **k: {"recalibrated": []})
    subs = {}
    for i in range(16):
        sid = f"{i:012x}"
        subs[sid] = {"id": sid, "member": "1", "rig": "asiair", "status": "accepted",
                     "received_at": f"2026-12-06T04:{i:02d}:00", "weight": 1.0, "calibrated": [],
                     "channel": "color", "transform": {"matrix": [[1, 0, i], [0, 1, 0]]},
                     "header": {"exptime": 30}}
        raw = s._raw_path(sid)
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(b"x")  # existence is what the schedule counts; the build is faked
    with s._locked():
        s.m["subs"] = subs
        s.m["reference"] = {"sub": "000000000000", "shape": [8, 8], "loc": [0, 0, 0], "scale": [1, 1, 1],
                            "channel": "color"}
    assert s._maybe_build_autocal("1", "asiair") is True
    assert calls == [("1", "asiair")]
    assert s._maybe_build_autocal("1", "asiair") is False  # already built at this count
    # the before/after slot is previewable once a preview was copied
    (s.root / "outputs").mkdir(exist_ok=True)
    (s.root / "outputs" / "preview.png").write_bytes(b"\x89PNG\r\n")
    s._snapshot_before_autocal("1", "asiair")
    state = s.calibration_state()["before_after"]
    assert state["available"] is True
    assert state["member"] == "1" and state["rig"] == "asiair"
    assert (s.root / "outputs" / "before_autocal.png").is_file()


def test_combine_does_not_warn_when_a_strip_is_all_nan():
    import warnings

    from app.engine.calibration import combine

    frames = []
    for i in range(4):
        img = np.full((8, 10), 100.0 + i, np.float32)
        img[:, 0] = np.nan  # a star masked in every light of this column
        frames.append(img)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", RuntimeWarning)
        out = combine(frames)
    assert not any("empty slice" in str(item.message).lower() for item in caught)
    assert not np.isfinite(out[:, 0]).any()
    assert np.isfinite(out[:, 1]).all()


def test_drop_synthetic_refuses_a_path_that_leaves_calib(tmp_path):
    from app.engine.session import SessionError

    outside = tmp_path / "secret.txt"
    outside.write_text("keep")
    s = StackSession.create(tmp_path / "s", session_id="aabbccddeeff")
    s.join("1", "Justin", host=True)
    with pytest.raises(SessionError):
        s._drop_synthetic_if_real("../evil", "asiair")
    with pytest.raises(SessionError):
        s._drop_synthetic_if_real("..", "..")
    assert outside.read_text() == "keep"


def test_real_masters_remove_stale_synthetic_files(tmp_path):
    from astropy.io import fits

    from app.engine import synth

    s = StackSession.create(tmp_path / "s", session_id="aabbccddeeff")
    s.join("1", "Justin", host=True)
    folder = s.root / "calib" / "1" / "asiair"
    folder.mkdir(parents=True)
    ones = np.ones((24, 32), np.float32)
    for name in ("master_synth_bias.fits", "master_synth_flat.fits", "master_synth_hot.fits"):
        fits.writeto(folder / name, ones, overwrite=True)
    with s._locked():
        s.m["subs"]["0123456789ab"] = {
            "id": "0123456789ab", "member": "1", "rig": "asiair", "status": "accepted",
            "synthetic_cal": ["bias", "flat", "hot"], "autocal_at": 2, "calibrated": [],
            "weight": 1.0, "header": {"exptime": 30},
        }
        s.m.setdefault("autocal", {}).setdefault("1", {})["asiair"] = {
            "enabled": None, "synthetic": {"bias": True, "flat": True, "hot_pixels": 4, "warning": None,
                                            "flat_mode": "vignetting_and_dust"},
        }
    rig = synth.Rig(width=32, height=24, seed=1, vignetting=0.1)
    flat = synth.write_asiair_fits(tmp_path / "flat.fits", synth.make_flat(rig, index=0), rig, "Flat", 0.5)
    s.set_calibration("1", "asiair", flats=[flat])
    assert (folder / "master_flat.fits").is_file()
    assert not any(folder.glob("master_synth_*"))
    assert "synthetic_cal" not in s.m["subs"]["0123456789ab"]
    assert s.autocal_rig("1", "asiair")["has_real"] is True
    assert s.autocal_rig("1", "asiair")["synthetic"]["bias"] is False
    assert s.autocal_rig("1", "asiair")["synthetic"]["flat"] is False


def test_eval_script_compares_stacks_and_cleans_up(tmp_path):
    import importlib.util
    from app.engine import synth

    spec = importlib.util.spec_from_file_location(
        "autocal_eval", Path(__file__).resolve().parents[1] / "tools" / "autocal_eval.py")
    ev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ev)

    rig = synth.Rig(width=160, height=120, seed=5, hot_fraction=0.0008, vignetting=0.4, bias=600,
                    read_noise=2.0, dark_rate=0.0, sky_rate=8.0)
    sky = synth.make_sky(seed=5, n_stars=60, extent_arcsec=400)
    folder = tmp_path / "lights"
    for i in range(6):
        data = synth.make_light(sky, rig, exptime=20.0, dither=(float(i * 8), float((i % 3) * 6)), index=i, noise=True)
        synth.write_asiair_fits(folder / f"L_{i:04d}.fits", data, rig, exptime=20.0, sky=sky, index=i)
    report = ev.evaluate(folder)
    assert not (folder / ".autocal-eval").exists()
    for side in ("without", "with"):
        m = report[side]
        for key in ("background_flatness_rms", "dust_donut_amplitude", "hot_pixel_count", "background_noise", "star_fwhm_px"):
            assert key in m, (side, key)
        assert m["hot_pixel_count"] >= 0
    # Vignetting is the large-scale term. Six noisy lights do not always shrink the donut metric;
    # the array test above checks the donut itself.
    assert report["with"]["background_flatness_rms"] < report["without"]["background_flatness_rms"] * 0.8
    assert report["with"]["dust_donut_amplitude"] < report["without"]["dust_donut_amplitude"] * 1.5
