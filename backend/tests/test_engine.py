"""Core stacking engine: FITS headers, calibration, debayer, stars, registration,
rejection, weighted integration, live multi-member stacking and the leave policy."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits

from app.engine import synth
from app.engine.align import AlignmentError, find_transform, phase_correlate, warp
from app.engine.calibration import CalibrationError, CalibrationSet
from app.engine.debayer import debayer, mosaic
from app.engine.fitsio import load_fits, read_header, shift_pattern
from app.engine.integrate import IntegrationParams, RunningStack, integrate
from app.engine.session import SessionError, StackSession
from app.engine.stars import assess, detect_stars, luminance

from engine_helpers import SKY, background_noise, friend_rig, justin_rig, write_calibration, write_lights


# ------------------------------------------------------------------ FITS
def test_reads_asiair_header(tmp_path):
    rig = justin_rig()
    path = write_lights(tmp_path, rig, 1, exptime=120.0)[0]
    info = read_header(path)
    assert info.imagetyp == "light"
    assert info.exptime == 120.0
    assert info.bayerpat == "RGGB"
    assert info.instrument == "ZWO ASI2600MC Pro"
    assert info.focallen == 600.0 and info.xpixsz == 3.76
    assert abs(info.pixscale - 1.2925) < 0.001
    assert (info.width, info.height) == (rig.width, rig.height)
    assert info.ra == pytest.approx(SKY.ra) and info.dec == pytest.approx(SKY.dec)
    data, _, parsed = load_fits(path)
    assert data.dtype == np.float32 and data.shape == (rig.height, rig.width)
    assert data.min() >= 0 and data.max() <= 65535  # BZERO-scaled uint16 decoded


def test_header_variants(tmp_path):
    hdr = fits.Header()
    hdr["IMAGETYP"] = "Dark Frame"
    hdr["EXPOSURE"] = 300
    hdr["BAYERPAT"] = "RGGB"
    hdr["XBAYROFF"] = 1
    hdr["OBJCTRA"] = "05 35 17.3"
    hdr["OBJCTDEC"] = "-05 23 28"
    fits.writeto(tmp_path / "d.fits", np.zeros((8, 8), np.uint16), hdr)
    info = read_header(tmp_path / "d.fits")
    assert info.imagetyp == "dark" and info.exptime == 300
    assert info.bayerpat == "GRBG"  # RGGB seen one column over
    assert info.ra == pytest.approx(83.822, abs=1e-3) and info.dec == pytest.approx(-5.391, abs=1e-3)
    assert shift_pattern("RGGB", 1, 1) == "BGGR"


# ------------------------------------------------------------------ debayer
@pytest.mark.parametrize("pattern", ["RGGB", "BGGR", "GRBG", "GBRG"])
def test_debayer_recovers_smooth_color(pattern):
    yy, xx = np.mgrid[0:64, 0:80].astype(np.float32)
    rgb = np.stack([100 + xx, 200 + 0.5 * yy, 50 + 0.2 * (xx + yy)], axis=-1)
    out = debayer(mosaic(rgb, pattern), pattern)
    inner = (slice(2, -2), slice(2, -2))
    assert np.abs(out[inner] - rgb[inner]).max() < 0.6


def test_debayer_puts_red_in_red():
    rgb = np.zeros((40, 40, 3), np.float32)
    rgb[..., 0] = 1000.0
    out = debayer(mosaic(rgb, "RGGB"), "RGGB")
    assert out[..., 0].mean() == pytest.approx(1000.0, rel=1e-3)
    assert out[..., 1].max() == 0 and out[..., 2].max() == 0


# ------------------------------------------------------------------ calibration
def test_calibration_removes_vignetting_dust_and_hot_pixels(tmp_path):
    rig = justin_rig(hot_fraction=0.002, vignetting=0.35)
    cal_files = write_calibration(tmp_path, rig, exptime=60.0)
    cal = CalibrationSet.build(bias=cal_files["bias"], darks=cal_files["darks"], flats=cal_files["flats"])
    assert cal.hot_pixels.sum() > 0.5 * rig.hot_fraction * rig.width * rig.height
    empty_sky = synth.Sky(np.array([]), np.array([]), np.array([]), np.zeros((0, 3)))
    raw = synth.make_light(empty_sky, rig, 60.0, index=3)
    calibrated = cal.apply(raw, 60.0, bayer=True)

    def corner_center(img):
        g = img[0::2, 1::2]  # one green CFA plane
        h, w = g.shape
        corner = np.median(g[: h // 8, : w // 8])
        center = np.median(g[h // 2 - h // 10: h // 2 + h // 10, w // 2 - w // 10: w // 2 + w // 10])
        return corner / center

    before = corner_center(raw - rig.bias)
    after = corner_center(calibrated)
    assert before < 0.8, before
    assert abs(after - 1) < 0.03, after
    hot = rig.hot_map() > 0
    sky = float(np.median(calibrated))
    excess_before = float(np.mean((raw - rig.bias)[hot])) - float(np.median(raw - rig.bias))
    excess_after = float(np.mean(np.abs(calibrated[hot] - sky)))
    assert excess_before > 500 and excess_after < 0.1 * excess_before, (excess_before, excess_after)
    with pytest.raises(CalibrationError):
        cal.apply(raw[:-2], 60.0)


def test_dark_scaling_with_bias(tmp_path):
    rig = justin_rig(hot_fraction=0.003, dark_rate=0.5)
    files = write_calibration(tmp_path, rig, exptime=120.0, n=3)
    cal = CalibrationSet.build(bias=files["bias"], darks=files["darks"])
    dark60 = synth.make_dark(rig, 60.0, index=99)
    out = cal.apply(dark60, 60.0)
    assert abs(float(np.median(out))) < 2.0  # thermal + bias removed at half the dark's exposure


# ------------------------------------------------------------------ stars & quality
def test_star_detection_and_trail_rejection():
    rig = justin_rig()
    good = debayer(synth.make_light(SKY, rig, 60.0, index=1), "RGGB")
    trailed = debayer(synth.make_light(SKY, rig, 60.0, index=2, trail_px=14.0), "RGGB")
    q_good = assess(detect_stars(luminance(good)))
    assert q_good.status == "accepted" and q_good.star_count > 40
    assert 1.5 < q_good.fwhm < 4.5  # 3.2"/1.29"/px = 2.5 px
    q_trail = assess(detect_stars(luminance(trailed)))
    assert q_trail.status == "rejected" and "trail" in q_trail.flags


# ------------------------------------------------------------------ registration
def _true_map(src_rig, ref_rig, src_dither, ref_dither, pts):
    sx, sy = src_rig.pixel_to_sky(pts[:, 0], pts[:, 1], *src_dither)
    rx, ry = ref_rig.sky_to_pixel(sx, sy, *ref_dither)
    return np.column_stack([rx, ry])


def test_registration_across_scopes_cameras_rotation_and_flip():
    ref_rig, src_rig = justin_rig(), friend_rig()
    ref_d, src_d = (3.0, -4.0), (-15.0, 9.0)
    ref = debayer(synth.make_light(SKY, ref_rig, 60.0, ref_d, index=1), "RGGB")
    src = debayer(synth.make_light(SKY, src_rig, 120.0, src_d, index=1), "RGGB")
    s_ref, s_src = detect_stars(luminance(ref)), detect_stars(luminance(src))
    t = find_transform(s_src.xy(), s_ref.xy())
    assert t.flipped
    assert t.scale == pytest.approx(1.94 / 1.29, rel=0.005)
    grid = np.array([[x, y] for x in (20, 160, 300) for y in (20, 130, 240)], float)
    err = np.hypot(*(t.apply(grid) - _true_map(src_rig, ref_rig, src_d, ref_d, grid)).T)
    assert err.max() < 0.35, err
    warped = warp(src, t, ref.shape[:2])
    assert np.isfinite(warped[..., 0]).mean() > 0.3


def test_registration_rejects_unrelated_field():
    rig = justin_rig(hot_fraction=0.0)
    a = detect_stars(luminance(debayer(synth.make_light(SKY, rig, 60.0, index=1), "RGGB")))
    for seed in (999, 5, 6):
        other = synth.make_sky(seed=seed)
        b = detect_stars(luminance(debayer(synth.make_light(other, rig, 60.0, index=1), "RGGB")))
        with pytest.raises(AlignmentError):
            find_transform(b.xy(), a.xy())


def test_hot_pixels_do_not_lock_alignment(tmp_path):
    """Same camera, different sky: identical hot pixels must not "align" the frames."""
    from app.engine.calibration import cosmetic_correct

    rig = justin_rig(hot_fraction=0.002)
    raw = synth.make_light(SKY, rig, 60.0, index=1)
    fixed, n = cosmetic_correct(raw, cfa=True)
    hot = rig.hot_map() > 0
    assert (fixed[hot] != raw[hot]).sum() >= 0.9 * hot.sum()
    # Star cores (undersampled, 2.5 px FWHM) survive the cosmetic pass.
    clean = synth.make_light(SKY, justin_rig(hot_fraction=0.0), 60.0, index=1, noise=False)
    peak = np.unravel_index(np.argmax(clean), clean.shape)
    assert fixed[peak] == raw[peak]
    other = synth.make_sky(seed=999)
    a = write_lights(tmp_path, rig, 1)[0]
    data = synth.make_light(other, rig, 60.0, index=5)
    b = synth.write_asiair_fits(tmp_path / "other.fits", data, rig, exptime=60.0, sky=SKY, index=5)
    s = StackSession.create(tmp_path / "s")
    s.join("justin")
    assert s.add_sub("justin", a)["status"] == "accepted"
    rec = s.add_sub("justin", b)
    assert rec["status"] == "rejected" and "could not align" in rec["reason"], rec["reason"]


def test_phase_correlation_translation():
    from scipy.ndimage import gaussian_filter, shift

    rng = np.random.default_rng(0)
    ref = gaussian_filter(rng.normal(0, 1, (200, 240)), 2) * 50
    moved = shift(ref, (4.4, -6.3), order=3, mode="wrap")
    t = phase_correlate(moved, ref)
    assert t.matrix[0, 2] == pytest.approx(6.3, abs=0.25)
    assert t.matrix[1, 2] == pytest.approx(-4.4, abs=0.25)


# ------------------------------------------------------------------ rejection & weights
def test_sigma_clipping_removes_satellite_trail():
    rig = justin_rig()
    frames = [debayer(synth.make_light(SKY, rig, 60.0, index=i, satellite=(i == 3)), "RGGB") for i in range(7)]
    trail = frames[3] - np.median(np.stack(frames), axis=0)
    mask = trail.mean(axis=2) > 1000
    assert mask.sum() > 200
    clean = np.mean([f for j, f in enumerate(frames) if j != 3], axis=0)
    plain = integrate(frames, [1.0] * 7, IntegrationParams(rejection="none"))
    resid_plain = np.abs(plain.image - clean).mean(axis=2)[mask].mean()
    assert resid_plain > 300
    for method in ("sigma", "winsorized"):
        res = integrate(frames, [1.0] * 7, IntegrationParams(rejection=method))
        resid_clip = np.abs(res.image - clean).mean(axis=2)[mask].mean()
        assert resid_clip < 0.05 * resid_plain, (method, resid_clip, resid_plain)
        good = res.rejected_fraction[:3] + res.rejected_fraction[4:]
        assert res.rejected_fraction[3] > max(good)
        assert max(good) < 0.03, good


def test_weighted_integration_prefers_low_noise():
    rng = np.random.default_rng(5)
    truth = np.full((60, 60, 3), 100.0, np.float32)
    quiet = [truth + rng.normal(0, 1, truth.shape).astype(np.float32) for _ in range(4)]
    loud = [truth + rng.normal(0, 8, truth.shape).astype(np.float32) for _ in range(4)]
    w = [1.0] * 4 + [1 / 64] * 4
    weighted = integrate(quiet + loud, w, IntegrationParams(rejection="none")).image
    equal = integrate(quiet + loud, [1.0] * 8, IntegrationParams(rejection="none")).image
    assert np.std(weighted - truth) < 0.6 * np.std(equal - truth)


def test_running_stack_clips_outliers_incrementally():
    rng = np.random.default_rng(6)
    rs = RunningStack((40, 40, 3))
    for i in range(8):
        f = 100 + rng.normal(0, 1, (40, 40, 3))
        if i == 6:
            f[20, :, :] += 5000  # plane trail after warmup
        rs.add(f.astype(np.float32), 1.0)
    assert np.abs(rs.mean()[20] - 100).max() < 2.5


# ------------------------------------------------------------------ live party session
@pytest.fixture()
def party(tmp_path):
    lights = tmp_path / "lights"
    a = write_lights(lights, justin_rig(), 6, exptime=60.0, satellite_at=2, trailed_at=5)
    b = write_lights(lights, friend_rig(), 4, exptime=120.0)
    s = StackSession.create(tmp_path / "stack", name="M42 Star Party")
    s.join("justin", "Justin", host=True)
    s.join("amy", "Amy")
    return s, a, b


def _master(s):
    return fits.getdata(s.root / "outputs" / "master.fits")


def test_live_stack_two_members_and_contributions(party):
    s, a, b = party
    versions, noise = [], []
    order = [("justin", a[0]), ("amy", b[0]), ("justin", a[1]), ("amy", b[1]), ("justin", a[2]),
             ("justin", a[3]), ("amy", b[2]), ("justin", a[4]), ("justin", a[5]), ("amy", b[3])]
    for who, p in order:
        rec = s.add_sub(who, p)
        versions.append(s.m["version"])
        if rec["status"] == "accepted":
            noise.append(background_noise(np.load(s.root / "outputs" / "master_linear.npy"), (40, 260, 40, 360)))
    assert versions == sorted(versions) and versions[-1] >= 9
    subs = s.m["subs"]
    trailed = [r for r in subs.values() if r["filename"].endswith("0005.fits") and r["member"] == "justin"]
    assert trailed[0]["status"] == "rejected" and "trail" in trailed[0]["reason"]
    friend = [r for r in subs.values() if r["member"] == "amy"]
    assert all(r["status"] == "accepted" for r in friend)
    assert all(r["transform"]["flipped"] for r in friend)
    sat = [r for r in subs.values() if r["filename"].endswith("0002.fits") and r["member"] == "justin"][0]
    others = [r["rejected_pixel_fraction"] for r in subs.values() if r["status"] == "accepted" and r is not sat]
    assert sat["rejected_pixel_fraction"] > 1.5 * np.median(others)
    assert noise[-1] < 0.6 * noise[0], noise
    contrib = {c["member"]: c for c in s.contributions()}
    assert contrib["justin"]["subs_in_stack"] == 5 and contrib["justin"]["rejected"] == 1
    assert contrib["amy"]["subs_in_stack"] == 4 and contrib["amy"]["exposure_s"] == 480
    assert contrib["justin"]["weight_pct"] + contrib["amy"]["weight_pct"] == pytest.approx(100, abs=0.05)
    hdr = fits.getheader(s.root / "outputs" / "master.fits")
    assert hdr["NCOMBINE"] == 9 and hdr["NCONTRIB"] == 2
    assert hdr["EXPTIME"] == pytest.approx(5 * 60 + 4 * 120)
    for name in ("master.fits", "master_stretched.tif", "master_stretched_16bit.png", "master_share.jpg", "preview.png"):
        assert (s.root / "outputs" / name).stat().st_size > 1000


def test_member_leaving_keeps_their_subs_by_default(party):
    s, a, b = party
    for p in a[:3]:
        s.add_sub("justin", p)
    for p in b[:3]:
        s.add_sub("amy", p)
    before = _master(s).copy()
    version = s.m["version"]
    result = s.leave("amy")  # default: no opt-out
    assert result["withdrawn_subs"] == []
    assert result["member"]["status"] == "left" and result["member"]["subs_on_leave"] == "kept"
    amy = [r for r in s.m["subs"].values() if r["member"] == "amy"]
    assert len(amy) == 3 and all(r["status"] == "accepted" for r in amy)
    assert all((s.root / "cache" / f"{r['id']}.npy").exists() for r in amy)
    assert s.m["version"] == version  # nothing to restack
    np.testing.assert_array_equal(_master(s), before)
    s.add_sub("justin", a[3])  # later restacks still include Amy's subs and credit
    hdr = fits.getheader(s.root / "outputs" / "master.fits")
    assert hdr["NCOMBINE"] == 7 and hdr["NCONTRIB"] == 2
    contrib = {c["member"]: c for c in s.contributions()}
    assert contrib["amy"]["status"] == "left" and contrib["amy"]["subs_in_stack"] == 3
    with pytest.raises(SessionError):
        s.add_sub("amy", b[3])  # left members cannot upload until they rejoin
    s.join("amy")
    assert s.add_sub("amy", b[3])["status"] == "accepted"


def test_member_can_opt_out_and_pull_their_subs(party):
    s, a, b = party
    for p in a[:4]:
        s.add_sub("justin", p)
    for p in b[:3]:
        s.add_sub("amy", p)
    with_amy = _master(s).copy()
    justin_ids = [sid for sid, r in s.m["subs"].items() if r["member"] == "justin" and r["status"] == "accepted"]
    result = s.leave("amy", remove_subs=True)
    assert len(result["withdrawn_subs"]) == 3
    assert result["member"]["subs_on_leave"] == "withdrawn"
    amy = [r for r in s.m["subs"].values() if r["member"] == "amy"]
    assert all(r["status"] == "withdrawn" for r in amy)
    assert not any((s.root / "cache" / f"{r['id']}.npy").exists() for r in amy)  # pixels deleted
    hdr = fits.getheader(s.root / "outputs" / "master.fits")
    assert hdr["NCOMBINE"] == 4 and hdr["NCONTRIB"] == 1 and "Amy" not in repr(hdr)
    frames = [np.load(s.root / "cache" / f"{sid}.npy") for sid in justin_ids]
    weights = [s.m["subs"][sid]["weight"] for sid in justin_ids]
    expected = integrate(frames, weights, IntegrationParams.from_dict(s.m["integration"])).image
    got = np.moveaxis(_master(s), 0, -1)
    np.testing.assert_allclose(got, expected, rtol=1e-6, atol=1e-4, equal_nan=True)
    assert not np.allclose(np.nan_to_num(got), np.nan_to_num(np.moveaxis(with_amy, 0, -1)))
    contrib = {c["member"]: c for c in s.contributions()}
    assert contrib["amy"]["subs_in_stack"] == 0 and contrib["amy"]["withdrawn"] == 3
    s.join("amy")
    s.add_sub("justin", a[4])
    assert all(r["status"] == "withdrawn" for r in s.m["subs"].values() if r["member"] == "amy")


def test_opt_out_by_reference_owner_and_last_member(tmp_path):
    lights = tmp_path / "l"
    a = write_lights(lights, justin_rig(), 3)
    b = write_lights(lights, friend_rig(), 3)
    s = StackSession.create(tmp_path / "s")
    s.join("amy", "Amy")
    s.join("justin", "Justin", host=True)
    for p in b:
        s.add_sub("amy", p)  # Amy's first sub defines the reference grid
    for p in a:
        s.add_sub("justin", p)
    s.leave("amy", remove_subs=True)
    assert s.m["reference"]["owner_withdrawn"] is True
    assert fits.getheader(s.root / "outputs" / "master.fits")["NCOMBINE"] == 3
    s.leave("justin", remove_subs=True)
    assert not (s.root / "outputs" / "master.fits").exists()


def test_calibrated_session_duplicates_and_non_lights(tmp_path):
    rig = justin_rig(vignetting=0.35)
    cal = write_calibration(tmp_path / "cal", rig, 60.0)
    lights = write_lights(tmp_path / "l", rig, 3)
    s = StackSession.create(tmp_path / "s")
    s.join("justin", "Justin", host=True)
    info = s.set_calibration("justin", bias=cal["bias"], darks=cal["darks"], flats=cal["flats"])
    assert info["bias"] and info["dark"] and info["flat"]
    rec = s.add_sub("justin", lights[0])
    assert rec["calibrated"] == ["bias", "dark", "flat"]
    assert s.add_sub("justin", lights[0])["duplicate"] is True
    dark = s.add_sub("justin", cal["darks"][0])
    assert dark["status"] == "rejected" and "dark" in dark["reason"]
    s.add_sub("justin", lights[1])
    img = np.load(s.root / "outputs" / "master_linear.npy")
    # Ground truth: the reference frame rendered with no vignetting, noise, bias or dark.
    dither = tuple(np.random.default_rng(rig.seed).uniform(-12, 12, 2))
    ideal_rig = justin_rig(vignetting=0.0, hot_fraction=0.0, dark_rate=0.0, bias=0.0)
    ideal = debayer(synth.make_light(SKY, ideal_rig, 60.0, dither, index=0, noise=False), "RGGB")
    vig_rig = justin_rig(vignetting=0.35, hot_fraction=0.0, dark_rate=0.0, bias=0.0)
    raw_ref = debayer(synth.make_light(SKY, vig_rig, 60.0, dither, index=0, noise=False), "RGGB")

    def ratio(x):
        g = x[..., 1]
        h, w = g.shape
        return np.nanmedian(g[:h // 8, :w // 8]) / np.nanmedian(g[h // 2 - 20:h // 2 + 20, w // 2 - 20:w // 2 + 20])

    assert abs(ratio(raw_ref) - ratio(ideal)) > 0.15  # vignetting is real
    assert abs(ratio(img) - ratio(ideal)) < 0.02, (ratio(img), ratio(ideal))  # and the flat removed it


def test_running_mode_beyond_full_restack_limit(tmp_path):
    a = write_lights(tmp_path / "l", justin_rig(), 5)
    s = StackSession.create(tmp_path / "s", live={"full_restack_limit": 2, "full_restack_every": 100})
    s.join("justin", "Justin")
    for p in a:
        s.add_sub("justin", p)
    assert s.m["last_integration"]["mode"] == "running"
    running = np.load(s.root / "outputs" / "master_linear.npy")
    assert s.integrate()["mode"] == "full"
    exact = np.load(s.root / "outputs" / "master_linear.npy")
    ok = np.isfinite(running) & np.isfinite(exact)
    assert np.median(np.abs(running[ok] - exact[ok])) < 1.0


def test_session_survives_reopen(party):
    s, a, b = party
    s.add_sub("justin", a[0])
    s.add_sub("amy", b[0])
    again = StackSession(s.root)
    assert len(again.accepted_ids()) == 2
    assert json.loads((s.root / "manifest.json").read_text())["members"]["amy"]["name"] == "Amy"


# ------------------------------------------------------------------ public sample FITS
PUBLIC = Path(__file__).parent / "data" / "public"


@pytest.mark.skipif(not (PUBLIC / "M13_blue_0001.fits").exists(), reason="public sample FITS not downloaded")
def test_public_m13_frames_stack(tmp_path):
    """Five real 5 s CCD lights of M13 (astropy-data tutorial set, MaxIm DL headers)."""
    files = sorted(PUBLIC.glob("M13_blue_000*.fits"))
    assert len(files) == 5
    info = read_header(files[0])
    assert info.imagetyp == "light" and info.exptime == 5.0 and info.instrument == "Orion SSDSI"
    s = StackSession.create(tmp_path / "m13", name="M13")
    s.join("astropy", "astropy-data")
    for f in files:
        rec = s.add_sub("astropy", f)
        assert rec["status"] == "accepted", rec["reason"]
    single = load_fits(files[0])[0]
    master = np.load(s.root / "outputs" / "master_linear.npy")
    box = (100, 400, 100, 500)
    plain = np.mean([load_fits(f)[0] for f in files], axis=0)
    n1, n5, n_plain = background_noise(single, box), background_noise(master, box), background_noise(plain, box)
    # These frames carry fixed-pattern noise, so even a plain mean only reaches ~0.65x, not 1/sqrt(5).
    assert n5 < 0.7 * n1, (n1, n5)
    assert n5 <= 1.02 * n_plain, (n5, n_plain)


@pytest.mark.skipif(not (PUBLIC / "HorseHead.fits").exists(), reason="public sample FITS not downloaded")
def test_public_horsehead_registration():
    """A real DSS plate, rotated/scaled/shifted with added noise, is registered back."""
    from scipy.ndimage import affine_transform

    ref, _, _ = load_fits(PUBLIC / "HorseHead.fits")
    theta, scale, shift = np.radians(23.0), 1.12, np.array([14.0, -9.0])
    m = scale * np.array([[np.cos(theta), -np.sin(theta)], [np.sin(theta), np.cos(theta)]])
    inv = np.linalg.inv(m)  # src(x,y) = m @ ref(x,y) + shift
    rc = np.array([[inv[1, 1], inv[1, 0]], [inv[0, 1], inv[0, 0]]])
    off_xy = -inv @ shift
    src = affine_transform(ref, rc, offset=(off_xy[1], off_xy[0]), output_shape=ref.shape, order=3, cval=np.nan)
    rng = np.random.default_rng(3)
    src = src + rng.normal(0, 0.02 * float(np.nanstd(ref)), src.shape)
    t = find_transform(detect_stars(src).xy(), detect_stars(ref).xy())
    pts = np.array([[200.0, 200.0], [600.0, 300.0], [450.0, 700.0]])
    np.testing.assert_allclose(t.apply(pts @ m.T + shift), pts, atol=0.5)
    assert t.scale == pytest.approx(1 / scale, rel=0.01)
