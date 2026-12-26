"""Pre-stack quality gate: HFR, star-count drop, satellite trails, host toggle/override."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits

from app.engine import synth
from app.engine.debayer import debayer
from app.engine.frame_gate import (
    HIGH_HFR,
    LOW_STAR_COUNT,
    SATELLITE_TRAIL,
    GateBaseline,
    GateConfig,
    detect_satellite_trail,
    evaluate,
    measure_hfr,
    rig_baseline,
)
from app.engine.session import LiveParams, SessionError, StackSession
from app.engine.stars import assess, detect_stars, luminance
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from engine_helpers import SKY, justin_rig, write_lights


def _lum(raw: np.ndarray) -> np.ndarray:
    return luminance(debayer(raw, "RGGB"))


def _write(path: Path, raw: np.ndarray, rig, index: int = 0, exptime: float = 60.0) -> Path:
    return synth.write_asiair_fits(path, raw, rig, exptime=exptime, sky=SKY, index=index)


def _session(tmp_path, live=None) -> StackSession:
    s = StackSession.create(tmp_path / "stack", name="gate", live=live)
    s.join("justin", "Justin", host=True)
    return s


def test_good_frame_passes_the_gate():
    rig = justin_rig()
    lum = _lum(synth.make_light(SKY, rig, 60.0, index=1))
    stars = detect_stars(lum)
    q = assess(stars)
    assert q.status == "accepted" and q.star_count > 40
    hfr = measure_hfr(lum, stars)
    assert hfr is not None and 0.8 < hfr < 3.0
    decision = evaluate(lum, stars, baseline=GateBaseline(n=4, hfr_px=hfr, star_count=q.star_count), hfr_px=hfr)
    assert decision.accept and decision.code is None
    assert not detect_satellite_trail(lum).found


def test_bloated_hfr_is_rejected_against_session_median():
    rig = justin_rig()
    good = _lum(synth.make_light(SKY, rig, 60.0, index=1))
    good_stars = detect_stars(good)
    good_hfr = measure_hfr(good, good_stars)
    bloated = _lum(synth.make_light(SKY, justin_rig(fwhm_arcsec=10.0), 60.0, index=1))
    stars = detect_stars(bloated)
    hfr = measure_hfr(bloated, stars)
    assert hfr is not None and good_hfr is not None
    assert hfr > 1.6 * good_hfr
    decision = evaluate(
        bloated, stars,
        baseline=GateBaseline(n=4, hfr_px=good_hfr, star_count=len(good_stars)),
        hfr_px=hfr,
    )
    assert not decision.accept and decision.code == HIGH_HFR
    assert HIGH_HFR in (decision.reason or "")


def test_cloud_star_drop_is_rejected_against_baseline():
    rig = justin_rig()
    raw = synth.make_light(SKY, rig, 60.0, index=4)
    good = _lum(raw)
    good_n = len(detect_stars(good))
    cloud = raw.copy()
    cloud[:, : int(cloud.shape[1] * 0.75)] = np.median(raw)
    lum = _lum(cloud)
    stars = detect_stars(lum)
    assert len(stars) < 0.5 * good_n
    decision = evaluate(
        lum, stars,
        baseline=GateBaseline(n=4, hfr_px=measure_hfr(good, detect_stars(good)), star_count=good_n),
    )
    assert not decision.accept and decision.code == LOW_STAR_COUNT
    assert not detect_satellite_trail(lum).found  # cloud edge is not a satellite


def test_satellite_streak_is_detected_and_good_frames_are_not():
    rig = justin_rig()
    good = _lum(synth.make_light(SKY, rig, 60.0, index=1))
    sat = _lum(synth.make_light(SKY, rig, 60.0, index=2, satellite=True))
    assert not detect_satellite_trail(good).found
    hit = detect_satellite_trail(sat)
    assert hit.found and hit.span >= 0.28
    stars = detect_stars(sat)
    decision = evaluate(sat, stars, baseline=GateBaseline(n=4, hfr_px=1.7, star_count=len(stars)))
    assert not decision.accept and decision.code == SATELLITE_TRAIL


def test_satellite_can_be_flagged_instead_of_rejected():
    rig = justin_rig()
    sat = _lum(synth.make_light(SKY, rig, 60.0, index=2, satellite=True))
    stars = detect_stars(sat)
    decision = evaluate(sat, stars, config=GateConfig(satellite="flag"))
    assert decision.accept and decision.flag and decision.code == SATELLITE_TRAIL


def test_gate_off_accepts_a_satellite_frame():
    rig = justin_rig()
    sat = _lum(synth.make_light(SKY, rig, 60.0, index=2, satellite=True))
    stars = detect_stars(sat)
    decision = evaluate(sat, stars, config=GateConfig(enabled=False))
    assert decision.accept and decision.code is None


def test_live_session_records_reject_codes_and_keeps_stacking(tmp_path):
    rig = justin_rig()
    lights = tmp_path / "lights"
    s = _session(tmp_path)
    good_paths = write_lights(lights, rig, 4, exptime=60.0)
    for p in good_paths:
        rec = s.add_sub("justin", p)
        assert rec["status"] == "accepted", rec.get("reason")
        assert rec["quality"].get("hfr_px")

    sat = _write(lights / "sat.fits", synth.make_light(SKY, rig, 60.0, index=20, satellite=True), rig, index=20)
    rec = s.add_sub("justin", sat)
    assert rec["status"] == "rejected" and rec["reject_code"] == SATELLITE_TRAIL
    assert SATELLITE_TRAIL in rec["reason"]
    assert (s.root / "raw" / f"{rec['id']}.fits").exists()

    bloated = _write(
        lights / "soft.fits",
        synth.make_light(SKY, justin_rig(fwhm_arcsec=10.0), 60.0, index=21),
        rig, index=21,
    )
    rec = s.add_sub("justin", bloated)
    assert rec["status"] == "rejected" and rec["reject_code"] == HIGH_HFR

    raw = synth.make_light(SKY, rig, 60.0, index=22)
    cloud = raw.copy()
    cloud[:, : int(cloud.shape[1] * 0.80)] = np.median(raw)
    rec = s.add_sub("justin", _write(lights / "cloud.fits", cloud, rig, index=22))
    assert rec["status"] == "rejected" and rec["reject_code"] == LOW_STAR_COUNT

    later = _write(lights / "good_later.fits", synth.make_light(SKY, rig, 60.0, index=23), rig, index=23)
    rec = s.add_sub("justin", later)
    assert rec["status"] == "accepted", rec.get("reason")

    contrib = s.contributions()[0]
    codes = {row.get("code") for row in contrib["rejections"]}
    assert {SATELLITE_TRAIL, HIGH_HFR, LOW_STAR_COUNT} <= codes
    assert contrib["subs_in_stack"] == 5 and contrib["rejected"] == 3
    hdr = fits.getheader(s.root / "outputs" / "master.fits")
    assert hdr["NCOMBINE"] == 5


def test_host_can_disable_the_gate_and_override_a_rejection(tmp_path):
    rig = justin_rig()
    lights = tmp_path / "lights"
    s = _session(tmp_path)
    for p in write_lights(lights, rig, 3):
        assert s.add_sub("justin", p)["status"] == "accepted"

    sat = _write(lights / "sat.fits", synth.make_light(SKY, rig, 60.0, index=30, satellite=True), rig, index=30)
    rejected = s.add_sub("justin", sat)
    assert rejected["status"] == "rejected" and rejected["reject_code"] == SATELLITE_TRAIL

    accepted = s.override_quality_reject(rejected["id"])
    assert accepted["status"] == "accepted"
    assert accepted.get("quality_override") is True
    assert s.contributions()[0]["subs_in_stack"] == 4

    s.set_quality_gate(quality_gate=False)
    sat2 = _write(lights / "sat2.fits", synth.make_light(SKY, rig, 60.0, index=31, satellite=True), rig, index=31)
    rec = s.add_sub("justin", sat2)
    assert rec["status"] == "accepted", rec.get("reason")

    with pytest.raises(SessionError):
        s.set_quality_gate(quality_gate_hfr_rel=0.5)


def test_rig_baseline_uses_accepted_frames_of_the_same_rig():
    subs = {
        "a": {"status": "accepted", "member": "justin", "rig": "asiair", "received_at": "1",
              "quality": {"hfr_px": 1.6, "star_count": 80}},
        "b": {"status": "accepted", "member": "justin", "rig": "asiair", "received_at": "2",
              "quality": {"hfr_px": 1.8, "star_count": 90}},
        "c": {"status": "rejected", "member": "justin", "rig": "asiair", "received_at": "3",
              "quality": {"hfr_px": 4.0, "star_count": 10}},
        "d": {"status": "accepted", "member": "amy", "rig": "asiair", "received_at": "4",
              "quality": {"hfr_px": 3.0, "star_count": 40}},
        "e": {"status": "accepted", "member": "justin", "rig": "asiair", "channel": "Ha", "received_at": "5",
              "quality": {"hfr_px": 1.9, "star_count": 12}},
    }
    subs["a"]["channel"] = "R"
    subs["b"]["channel"] = "R"
    base = rig_baseline(subs, "justin", "asiair", channel="R")
    assert base.n == 2
    assert base.hfr_px == pytest.approx(1.7)
    assert base.star_count == pytest.approx(85)
    ha = rig_baseline(subs, "justin", "asiair", channel="Ha")
    assert ha.n == 1 and ha.star_count == 12


def test_narrowband_after_broadband_on_the_same_rig_is_not_a_cloud(tmp_path):
    """Ha frames have fewer stars than R/G/B; the baseline is per filter, not mixed."""
    from test_channels import _mono_rig, _write

    s = _session(tmp_path)
    for p in write_lights(tmp_path / "osc", justin_rig(), 2):
        assert s.add_sub("justin", p, rig="osc")["status"] == "accepted"
    for i, (filt, resp) in enumerate([("Red", (1.0, .1, .05)), ("Green", (.1, 1.0, .1)),
                                      ("Ha 7nm", (1.0, .05, .02))]):
        for p in _write(tmp_path / "mono", _mono_rig(f"m{i}", resp, seed=50 + i), 2, filt, exptime=120.0):
            rec = s.add_sub("justin", p, rig="mono")
            assert rec["status"] == "accepted", rec


def test_live_params_default_enables_the_gate():
    live = LiveParams.from_dict({})
    assert live.quality_gate is True
    assert live.quality_gate_satellite == "reject"
    live = LiveParams.from_dict({"quality_gate_satellite": "flag"})
    assert live.quality_gate_satellite == "flag"


def _api_who(request: Request) -> dict:
    uid = request.headers.get("x-test-user")
    if not uid:
        raise HTTPException(401, "Sign in first.")
    return {"id": uid, "name": uid.title()}


def test_quality_gate_api_is_host_only(tmp_path, monkeypatch):
    from app import engine_routes

    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _api_who
    client = TestClient(app)

    def headers(user):
        return {"x-test-user": user}

    created = client.post("/api/stacks", json={"name": "gate api"}, headers=headers("justin"))
    assert created.status_code == 200, created.text
    sid = created.json()["id"]
    client.post(f"/api/stacks/{sid}/join", headers=headers("amy"))
    got = client.get(f"/api/stacks/{sid}/quality-gate", headers=headers("amy"))
    assert got.status_code == 200
    assert got.json()["live"]["quality_gate"] is True
    assert client.put(f"/api/stacks/{sid}/quality-gate", json={"quality_gate": False},
                      headers=headers("amy")).status_code == 403
    put = client.put(f"/api/stacks/{sid}/quality-gate", json={"quality_gate_satellite": "flag"},
                     headers=headers("justin"))
    assert put.status_code == 200
    assert put.json()["live"]["quality_gate_satellite"] == "flag"
