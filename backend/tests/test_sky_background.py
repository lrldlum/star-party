"""Sky-background measurement, API fields, standard-master invariance, dark-sky weights."""

from __future__ import annotations

import numpy as np
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app import engine_routes
from app.engine.session import StackSession
from app.engine.sky_background import (
    contributor_sky,
    dark_sky_weight,
    dark_sky_weights,
    measure_sky_background,
)
from app.engine.synth import write_asiair_fits

from engine_helpers import SKY, justin_rig, write_lights


def test_measure_sky_background_reads_median_mad_and_flux_per_second():
    rng = np.random.default_rng(3)
    frame = rng.normal(120.0, 4.0, (40, 50, 3)).astype(np.float32)
    frame[10:14, 10:14] = 4000.0  # stars should not move the median
    sky = measure_sky_background(frame, exptime=60.0)
    assert sky["sky_median_adu"] == pytest.approx(120.0, abs=1.5)
    assert 0.5 < sky["sky_mad_adu"] < 8.0
    assert sky["sky_flux_per_s"] == pytest.approx(sky["sky_median_adu"] / 60.0, rel=1e-6)
    brighter = measure_sky_background(frame + 80.0, exptime=60.0)
    assert brighter["sky_median_adu"] > sky["sky_median_adu"] + 70
    assert brighter["sky_flux_per_s"] > sky["sky_flux_per_s"]


def test_contributor_sky_is_the_median_of_accepted_subs():
    subs = [
        {"status": "accepted", "sky": {"sky_median_adu": 100.0, "sky_mad_adu": 4.0, "sky_flux_per_s": 2.0}},
        {"status": "accepted", "sky": {"sky_median_adu": 300.0, "sky_mad_adu": 6.0, "sky_flux_per_s": 6.0}},
        {"status": "rejected", "sky": {"sky_median_adu": 900.0, "sky_mad_adu": 9.0, "sky_flux_per_s": 18.0}},
    ]
    row = contributor_sky([s for s in subs if s["status"] == "accepted"])
    assert row["sky_median_adu"] == 200.0
    assert row["sky_flux_per_s"] == 4.0
    assert row["subs"] == 2


def test_dark_sky_weight_favors_lower_background_and_higher_snr():
    dark = {"weight": 1.0, "sky": {"sky_flux_per_s": 2.0}, "quality": {"noise": 2.0}, "star_ratio": 1.2}
    bright = {"weight": 1.0, "sky": {"sky_flux_per_s": 8.0}, "quality": {"noise": 4.0}, "star_ratio": 0.8}
    assert dark_sky_weight(1.0, dark, reference_sky=4.0, reference_snr=0.4) > dark_sky_weight(
        1.0, bright, reference_sky=4.0, reference_snr=0.4
    )
    weights = dark_sky_weights({"a": dark, "b": bright}, ["a", "b"])
    assert weights["a"] > weights["b"]


def _who(request: Request) -> dict:
    uid = request.headers.get("x-test-user")
    if not uid:
        from fastapi import HTTPException
        raise HTTPException(401, "Sign in first.")
    return {"id": uid, "name": uid.title()}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_routes, "_PREVIEW_KEY", None)
    monkeypatch.setenv("STACKS_DIR", str(tmp_path / "stacks"))
    app = FastAPI()
    app.include_router(engine_routes.router)
    app.dependency_overrides[engine_routes.current_member] = _who
    return TestClient(app)


def H(user):
    return {"x-test-user": user}


def _upload(client, sid, user, path):
    with open(path, "rb") as fh:
        return client.post(f"/api/stacks/{sid}/subs", files={"file": (path.name, fh, "application/fits")}, headers=H(user))


def _write_sky_lights(folder, rig, n, sky_rate, prefix):
    rig = justin_rig(name=rig, sky_rate=sky_rate, seed=11 if prefix == "dark" else 22)
    paths = []
    for i in range(n):
        from app.engine import synth
        data = synth.make_light(SKY, rig, 60.0, (0.0, 0.0), index=i, noise=True)
        paths.append(write_asiair_fits(folder / f"{prefix}_Light_{i:04d}.fits", data, rig, exptime=60.0, sky=SKY, index=i))
    return paths


def test_api_persists_sky_fields_and_keeps_the_standard_master(client, tmp_path):
    dark_paths = _write_sky_lights(tmp_path / "dark", "dark-rig", 2, sky_rate=4.0, prefix="dark")
    bright_paths = _write_sky_lights(tmp_path / "bright", "bright-rig", 2, sky_rate=36.0, prefix="bright")
    created = client.post("/api/stacks", json={"name": "Mixed Bortle"}, headers=H("host")).json()
    sid = created["id"]
    assert client.post(f"/api/stacks/{sid}/join", headers=H("dark")).status_code == 200
    assert client.post(f"/api/stacks/{sid}/join", headers=H("bright")).status_code == 200
    for path in dark_paths:
        body = _upload(client, sid, "dark", path).json()["sub"]
        assert body["status"] == "accepted"
        assert body["sky"]["sky_median_adu"] > 0
        assert body["sky"]["sky_mad_adu"] > 0
        assert body["sky"]["sky_flux_per_s"] > 0
    dark_flux = []
    bright_flux = []
    for path in dark_paths:
        pass
    for path in bright_paths:
        body = _upload(client, sid, "bright", path).json()["sub"]
        assert body["status"] == "accepted"
        bright_flux.append(body["sky"]["sky_flux_per_s"])

    status = client.get(f"/api/stacks/{sid}", headers=H("host")).json()
    contrib = {row["member"]: row for row in status["contributions"]}
    assert contrib["dark"]["sky"]["sky_flux_per_s"] < contrib["bright"]["sky"]["sky_flux_per_s"]
    listed = client.get(f"/api/stacks/{sid}/contributions", headers=H("dark")).json()
    assert all("sky" in row for row in listed)
    masters = client.get(f"/api/stacks/{sid}/masters", headers=H("host")).json()
    assert len(masters["masters"]) == 8
    assert masters["dark_sky"]["available"] is True

    session = StackSession(tmp_path / "stacks" / sid)
    standard = np.load(session.root / "outputs" / "master_linear.npy")
    weights_before = {k: v["weight"] for k, v in session.m["subs"].items()}
    session._write_dark_sky_master()
    standard_after = np.load(session.root / "outputs" / "master_linear.npy")
    np.testing.assert_array_equal(standard, standard_after)
    assert {k: v["weight"] for k, v in session.m["subs"].items()} == weights_before

    dark_master = np.load(session.root / "outputs" / "dark_sky" / "master_linear.npy")
    assert dark_master.shape == standard.shape
    assert not np.allclose(dark_master, standard)

    dark_only = StackSession.create(tmp_path / "dark_only", "dark only")
    bright_only = StackSession.create(tmp_path / "bright_only", "bright only")
    dark_only.join("dark", "Dark", host=True)
    bright_only.join("bright", "Bright", host=True)
    for path in dark_paths:
        dark_only.add_sub("dark", path)
    for path in bright_paths:
        bright_only.add_sub("bright", path)
    dark_only.integrate()
    bright_only.integrate()
    dark_ref = np.load(dark_only.root / "outputs" / "master_linear.npy")
    bright_ref = np.load(bright_only.root / "outputs" / "master_linear.npy")
    # Dark-sky weighting pulls the mixed master toward the darker contributor.
    assert np.nanmean(np.abs(dark_master - dark_ref)) < np.nanmean(np.abs(standard - dark_ref))
    assert np.nanmean(np.abs(dark_master - bright_ref)) > np.nanmean(np.abs(dark_master - dark_ref))

    preview = client.get(f"/api/stacks/{sid}/masters/dark-sky/preview", headers=H("host"))
    assert preview.status_code == 200
    contrib_api = {row["member"]: row for row in masters["contributions"]}
    assert contrib_api["dark"]["dark_sky_weight_pct"] > contrib_api["bright"]["dark_sky_weight_pct"]


def test_engine_records_sky_on_each_accepted_sub(tmp_path):
    session = StackSession.create(tmp_path / "s", "sky")
    session.join("justin", "Justin", host=True)
    paths = write_lights(tmp_path / "l", justin_rig(), 2)
    for path in paths:
        rec = session.add_sub("justin", path)
        assert rec["status"] == "accepted"
        assert rec["sky"]["sky_median_adu"] > 0
        assert rec["sky"]["sky_flux_per_s"] == pytest.approx(rec["sky"]["sky_median_adu"] / 60.0, rel=1e-5)
    rows = session.contributions()
    assert rows[0]["sky"]["subs"] == 2
