"""FITS, naming, network-problem, and read-tuner specs ported from the phone tests."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from host.asiair.copying import verify_local_copy
from host.asiair.discovery import asiair_network_problem
from host.asiair.fits import expected_fits_size, parse_fits_header
from host.asiair.names import is_asiair_ssid, is_light_path, night_of, parse_asiair_name, subnet_hosts
from host.asiair.tuner import ReadTuner

PUBLIC = Path(__file__).resolve().parents[3] / "backend" / "tests" / "data" / "public"
MB = 1024 * 1024


def test_fits_header_on_the_public_sample():
    sample = PUBLIC / "M13_blue_0001.fits"
    if not sample.exists():
        pytest.skip("public sample not in this checkout")
    data = sample.read_bytes()
    header = parse_fits_header(data[: 2880 * 2])
    assert header.complete
    assert header.cards["EXPTIME"] == 5
    assert header.cards["DATE-OBS"] == "2013-05-05T04:09:39"
    assert expected_fits_size(header) == len(data)
    partial = parse_fits_header(data[:160])
    assert partial.complete is False


def test_asiair_naming_rules():
    assert is_light_path("Autorun/Light/M42/Light_M42_120.0s_Bin1_2600MC_gain100_20261113-221501_-10.0C_0001.fit")
    assert is_light_path("Plan/Light/M 31/Light_M 31_300.0s_Bin1_L_gain100_20261113-221501_-10.0C_0001.fits")
    assert is_light_path("Autorun/Light/M42/Light_M42_120.0s_Bin1_2600MC_gain100_20261113-221501_-10.0C_0001.xisf")
    assert is_light_path("Autorun/Light/M42/Light_M42_0001.tif")
    assert is_light_path("Autorun/Light/M42/Light_M42_0001.tiff")
    for path in [
        "Autorun/Dark/Dark_1.fit",
        "Autorun/Light/M42/Preview/x.fit",
        "Autorun/Light/M42/Stacked_M42.fit",
        "Autorun/Light/M42/master_light.fit",
        "Autorun/Light/M42/notes.txt",
        "Autorun/Flat/a.fits",
        "Autorun/Bias/b.fit",
        "Autorun/Light/M42/Light_x.jpg",
    ]:
        assert is_light_path(path) is False, path
    meta = parse_asiair_name("Light_M31_300.0s_Bin1_L_gain100_20261113-221501_-10.0C_0001.fit")
    assert (meta.exptime, meta.gain, meta.filter, meta.ccd_temp, meta.binning) == (300, 100, "L", -10, 1)
    assert parse_asiair_name("Light_M42_120.0s_Bin1_2600MC_gain100_20261113-221501_-10.0C_0001.fit").filter is None
    assert parse_asiair_name("Light_NGC7000_180.0s_Bin1_2600MM_Ha_gain100_20261113-221501_-10.0C_0001.fit").filter == "Ha"
    # 01:30 belongs to the previous evening's session.
    assert night_of(datetime(2026, 11, 14, 1, 30).timestamp()) == "2026-11-13"
    assert night_of(datetime(2026, 11, 13, 22, 0).timestamp()) == "2026-11-13"


def test_ssid_and_subnet_helpers():
    assert is_asiair_ssid("ASIAIR_7F2A")
    assert is_asiair_ssid("asiair-home")
    assert not is_asiair_ssid("HomeWiFi")
    assert not is_asiair_ssid(None)
    hosts = subnet_hosts("192.168.4.37")
    assert len(hosts) == 253
    assert "192.168.4.37" not in hosts
    assert hosts[0] == "192.168.4.1"


def test_network_problem_plain_messages():
    assert "on cellular, not Wi-Fi" in asiair_network_problem({"type": "cellular", "ipAddress": "100.64.1.2"})
    assert "no network" in asiair_network_problem({"type": "none"})
    problem = asiair_network_problem(
        {"type": "wifi", "ipAddress": "192.168.1.23", "subnet": "255.255.255.0", "ssid": "Home"},
        "10.0.0.1",
    )
    assert "10.0.0.1 is not on this Wi-Fi (Home): your phone is 192.168.1.23" in problem
    assert asiair_network_problem({"type": "wifi", "ipAddress": "10.0.0.23", "subnet": "255.255.255.0"}, "10.0.0.1") is None
    assert asiair_network_problem({"type": "wifi", "ipAddress": "192.168.1.23", "subnet": "255.255.0.0"}, "192.168.7.9") is None
    assert asiair_network_problem({"type": "wifi", "ipAddress": "192.168.1.23"}, "192.168.1.40:445") is None
    assert asiair_network_problem(None, "10.0.0.1") is None
    assert asiair_network_problem({"type": None, "ipAddress": None}, "10.0.0.1") is None
    assert asiair_network_problem({"type": "wifi", "ipAddress": "192.168.1.23"}, "asiair.local") is None
    assert asiair_network_problem({"type": "wifi", "ipAddress": "192.168.1.23"}, "127.0.0.1:1455") is None
    assert asiair_network_problem({"type": "wifi", "ipAddress": "192.168.1.23", "ssid": "Home"}) is None


def test_read_tuner_steps_down_and_back_up():
    tuner = ReadTuner(MB, 4)
    assert (tuner.level.chunk, tuner.level.window) == (MB, 4)
    assert tuner.step_down() is True
    assert (tuner.level.chunk, tuner.level.window) == (256 * 1024, 2)
    assert tuner.step_down() is True
    assert (tuner.level.chunk, tuner.level.window) == (64 * 1024, 1)
    assert tuner.step_down() is False
    assert tuner.on_success(7 * MB) is False
    assert tuner.on_success(MB) is True
    assert tuner.label() == "256KBx2"
    for _ in range(8):
        tuner.on_success(MB)
    assert tuner.label() == "1024KBx4"
    small = ReadTuner(64 * 1024, 4)
    assert [(level.chunk, level.window) for level in small.levels] == [(65536, 4), (65536, 1)]


def test_verify_local_copy_catches_a_truncated_file(tmp_path: Path):
    from host.asiair.tests.support import write_fits

    path = tmp_path / "Light_0001.fit"
    size = write_fits(path, naxis1=100, naxis2=18, pattern=3)
    # 100*18*2 = 3600, padded. Just check the happy path and a short copy.
    assert verify_local_copy(path, size) is None
    path.write_bytes(path.read_bytes()[: 2880 * 1])
    # Rebuild a file whose header promises more than the bytes on disk.
    promised = write_fits(tmp_path / "full.fit", naxis1=64, naxis2=45, pattern=9)
    short = tmp_path / "short.fit"
    short.write_bytes((tmp_path / "full.fit").read_bytes()[:2880])
    text = verify_local_copy(short, promised)
    assert text is not None and "truncated on this computer" in text
    text = verify_local_copy(short, 2880)
    assert text is not None and "FITS header promises" in text
    missing = verify_local_copy(tmp_path / "nope.fit", size)
    assert missing is not None and "missing" in missing
