"""Pre-upload quality gate: reject bad lights locally, keep calibration, never touch source files."""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pytest

from app.engine import synth
from host.contracts.types import PulledFrame
from host.preupload_gate import SKIP_PREFIX, PreuploadGate, is_calibration, skip_message
from host.uploader.http_uploader import create_uploader
from host.uploader.tests.fake_host import FakeHost
from host.uploader.tests.fake_platform import FakePlatform
from host.uploader.tests.fitsutil import sha256_file

SKY = synth.make_sky(seed=7)


def _rig(**kw):
    base = dict(name="justin", width=400, height=300, scale=1.29, seed=11)
    base.update(kw)
    return synth.Rig(**base)


def _write_light(path: Path, raw, rig, imagetyp="Light", index=0) -> Path:
    return synth.write_asiair_fits(path, raw, rig, imagetyp=imagetyp, exptime=60.0, sky=SKY, index=index)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_reason_labels_match_the_requested_copy():
    assert skip_message("trail") == "Skipped before upload: star trails"
    assert skip_message("low_star_count") == "Skipped before upload: clouds / low star count"
    assert is_calibration("dark") and is_calibration("darkflat") and not is_calibration("light")


def test_good_light_passes_and_bad_lights_are_rejected(tmp_path):
    gate = PreuploadGate(enabled=True)
    rig = _rig()
    good = _write_light(tmp_path / "good.fits", synth.make_light(SKY, rig, 60.0, index=1), rig, index=1)
    before = good.read_bytes()
    decision = gate.evaluate_path(good, frame_type="light", name=good.name)
    assert decision.accept, decision
    assert good.read_bytes() == before
    for i in range(2, 5):
        extra = _write_light(tmp_path / f"good{i}.fits", synth.make_light(SKY, rig, 60.0, index=i), rig, index=i)
        assert gate.evaluate_path(extra, frame_type="light").accept

    blank = _write_light(tmp_path / "blank.fits", np.full((rig.height, rig.width), 400.0, np.float32), rig)
    cloudy_raw = synth.make_light(SKY, rig, 60.0, index=4)
    cloudy_raw[:, : int(cloudy_raw.shape[1] * 0.90)] = np.median(cloudy_raw)
    cloudy = _write_light(tmp_path / "cloud.fits", cloudy_raw, rig, index=4)
    soft = _write_light(
        tmp_path / "soft.fits",
        synth.make_light(SKY, _rig(fwhm_arcsec=10.0), 60.0, index=5),
        _rig(fwhm_arcsec=10.0),
        index=5,
    )
    trailed = _write_light(
        tmp_path / "trail.fits",
        synth.make_light(SKY, rig, 60.0, index=6, trail_px=12.0),
        rig,
        index=6,
    )

    blank_d = gate.evaluate_path(blank, frame_type="light")
    cloud_d = gate.evaluate_path(cloudy, frame_type="light")
    soft_d = gate.evaluate_path(soft, frame_type="light")
    trail_d = gate.evaluate_path(trailed, frame_type="light")

    assert not blank_d.accept and blank_d.skip_message.startswith(SKIP_PREFIX)
    assert "clouds / low star count" in (blank_d.skip_message or "")
    assert not cloud_d.accept and cloud_d.code in {"few_stars", "low_star_count"}
    assert "clouds / low star count" in (cloud_d.skip_message or "")
    assert not soft_d.accept and soft_d.code in {"high_hfr", "unresolved", "few_stars"}
    assert not trail_d.accept and trail_d.code in {"trail", "satellite_trail"}
    assert trail_d.skip_message.startswith("Skipped before upload: star trails")
    for path in (blank, cloudy, soft, trailed):
        assert path.is_file()


def test_calibration_frames_bypass_the_star_gate(tmp_path):
    gate = PreuploadGate(enabled=True)
    rig = _rig()
    dark = _write_light(tmp_path / "dark.fits", synth.make_dark(rig, 60.0), rig, imagetyp="Dark")
    flat = _write_light(tmp_path / "flat.fits", synth.make_flat(rig), rig, imagetyp="Flat")
    bias = _write_light(tmp_path / "bias.fits", synth.make_bias(rig), rig, imagetyp="Bias")
    for path, kind in ((dark, "dark"), (flat, "flat"), (bias, "bias"), (dark, "darkflat")):
        decision = gate.evaluate_path(path, frame_type=kind)
        assert decision.accept and decision.skipped_analysis


def test_force_upload_overrides_a_rejection(tmp_path):
    gate = PreuploadGate(enabled=True)
    rig = _rig()
    blank = _write_light(tmp_path / "blank.fits", np.full((rig.height, rig.width), 400.0, np.float32), rig)
    assert not gate.evaluate_path(blank, frame_type="light", sha256="ab" * 32).accept
    forced = gate.evaluate_path(blank, frame_type="light", sha256="ab" * 32, force=True)
    assert forced.accept


def test_uploader_rejects_bad_lights_before_any_http(tmp_path, monkeypatch):
    monkeypatch.setenv("STARPARTY_PREUPLOAD_GATE", "1")
    host = FakeHost(tmp_path / "host-data")
    platform = FakePlatform(tmp_path)
    up = create_uploader(tmp_path / "uploader", platform, {"schema_version": 1, "preupload_gate": True})
    try:
        token = "spi_" + "1" * 32
        host.allow(token, "ok")
        up.configure(__import__("host.contracts.uploader", fromlist=["UploadTarget"]).UploadTarget(
            host.base_url, token,
        ))
        up.start()
        rig = _rig()
        good = _write_light(tmp_path / "good.fits", synth.make_light(SKY, rig, 60.0, index=1), rig, index=1)
        blank = _write_light(tmp_path / "blank.fits", np.full((rig.height, rig.width), 400.0, np.float32), rig)
        dark = _write_light(tmp_path / "dark.fits", synth.make_dark(rig, 60.0), rig, imagetyp="Dark")

        def frame(path: Path, kind: str) -> PulledFrame:
            return PulledFrame(
                local_path=path, name=path.name, size=path.stat().st_size, sha256=sha256_file(path),
                frame_type=kind, remote_key=path.name, mtime=path.stat().st_mtime,
            )

        source_blank = blank.read_bytes()
        up.accept(frame(blank, "light"))
        assert blank.read_bytes() == source_blank
        assert up.preupload.status()["skipped"] >= 1
        assert (up.preupload.status()["last_reason"] or "").startswith(SKIP_PREFIX)
        assert up.status().queued == 0
        assert host.sub_count == 0
        assert host.puts == []

        up.accept(frame(dark, "dark"))
        up.accept(frame(good, "light"))
        deadline = __import__("time").time() + 20
        while __import__("time").time() < deadline:
            st = up.status()
            if st.uploaded >= 2 and st.queued == 0 and st.uploading == 0:
                break
            __import__("time").sleep(0.05)
        assert up.status().uploaded >= 2, up.status()
        assert up.preupload.status()["skipped"] >= 1
    finally:
        up.stop()
        host.close()


def test_host_ingest_skips_a_blank_light_and_keeps_the_source(tmp_path, monkeypatch):
    monkeypatch.setenv("STARPARTY_PREUPLOAD_GATE", "1")
    from host.core.ingest import HostIngest

    class State:
        config = {"preupload_gate": True}
        data_dir = tmp_path / "data"
        asiair = None

    State.data_dir.mkdir()
    sink = HostIngest(State())
    sink.start()
    rig = _rig()
    source = tmp_path / "asiair" / "blank.fits"
    source.parent.mkdir()
    _write_light(source, np.full((rig.height, rig.width), 400.0, np.float32), rig)
    original = source.read_bytes()
    pulled = tmp_path / "pull_blank.fits"
    pulled.write_bytes(original)
    frame = PulledFrame(
        local_path=pulled, name=source.name, size=pulled.stat().st_size, sha256=_sha(pulled),
        frame_type="light", remote_key="Light/blank.fits", mtime=pulled.stat().st_mtime,
    )
    sink.accept(frame)
    deadline = __import__("time").time() + 10
    while __import__("time").time() < deadline and sink.preupload.status()["skipped"] < 1:
        __import__("time").sleep(0.05)
    sink.stop()
    assert source.read_bytes() == original
    assert sink.preupload.status()["skipped"] >= 1
    assert (sink.preupload.status()["last_reason"] or "").startswith(SKIP_PREFIX)
