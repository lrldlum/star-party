"""Host ASIAIR import: which drive, which target folder, and frames after the party started.

The listing is an in-process SMB share (DirShare behind FakeTransport), not a socket.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from host.asiair import create_source
from host.asiair.share import DirShare
from host.asiair.tests.support import (
    FAST,
    NOW,
    FakeClock,
    FakePlatform,
    FakeTransport,
    HostBox,
    MemorySink,
    wait_until,
    write_fits,
)
from host.tests.test_routes import _auth, _client

OLD_NAME = "Light_IC 342_240.0s_Bin1_2600MC_gain100_20261202-022320_268.1deg_-10.1C_0084.fit"
NEW_NAME = "Light_IC 342_240.0s_Bin1_2600MC_gain100_20261204-230000_268.1deg_-10.1C_0085.fit"
PARTY_START = datetime(2026, 12, 4, 22, 0, 0).timestamp()


def test_drive_names_map_usb_and_sd_and_hide_unknown_shares():
    from host.asiair.import_pick import present_drives

    listed = present_drives(["EMMC Images", "USB Images", "Samba", "Images"])
    assert [item["id"] for item in listed] == ["onboard", "usb"]
    assert listed[1]["share"] == "USB Images"
    assert present_drives(["SD Images"]) == [{"id": "sd", "label": "SD", "share": "SD Images"}]
    both = present_drives(["TF Images", "Udisk Images"])
    assert [item["id"] for item in both] == ["usb", "sd"]
    assert both[0]["share"] == "Udisk Images"
    assert both[1]["share"] == "TF Images"
    assert present_drives(["Samba"]) == []


def test_ic342_matches_a_folder_named_with_spaces_dashes_or_underscores():
    from host.asiair.import_pick import match_target_folder

    assert match_target_folder(["M31", "IC 342", "NGC 224"], "IC342") == "IC 342"
    assert match_target_folder(["IC-342"], "ic 342") == "IC-342"
    assert match_target_folder(["IC_342"], "IC342") == "IC_342"
    assert match_target_folder(["ic342"], "IC 342") == "ic342"
    assert match_target_folder(["M31", "NGC 224"], "IC342") is None


def test_filename_timestamp_is_the_capture_time_and_mtime_is_the_fallback():
    from host.asiair.import_pick import capture_epoch

    assert capture_epoch(OLD_NAME, 0) == datetime(2026, 12, 2, 2, 23, 20).timestamp()
    assert capture_epoch(NEW_NAME, 0) == datetime(2026, 12, 4, 23, 0, 0).timestamp()
    assert capture_epoch("Light_no_stamp.fit", 1_700_000_000_000_000_000) == 1_700_000_000.0


def _light(root: Path, folder: str, name: str, mtime: float, pattern: int) -> None:
    # Non-zero image so two lights are not the same bytes (a header-only file ignores pattern).
    write_fits(root / folder / name, image_type="Light", naxis1=8, naxis2=8, pattern=pattern, mtime=mtime)


def _source(tmp: Path, shares: dict, **extra):
    transport = FakeTransport({"10.0.0.1": HostBox(shares)})
    clock = FakeClock()
    cfg = dict(FAST)
    cfg.update(extra)
    source = create_source(
        cfg,
        FakePlatform(ssid="ASIAIR_TEST"),
        tmp / "data",
        tmp / "root",
        transport=transport,
        clock=clock,
    )
    return source


def test_lists_present_drives_and_the_selected_share_is_the_one_that_is_pulled(tmp_path: Path):
    emmc, usb = tmp_path / "emmc", tmp_path / "usb"
    _light(emmc, "Autorun/Light/M42", "Light_emmc.fit", NOW - 10, 1)
    _light(usb, "Autorun/Light/M42", "Light_usb.fit", NOW - 50, 2)
    source = _source(
        tmp_path,
        {
            "EMMC Images": DirShare(emmc),
            "Udisk Images": DirShare(usb),
            "Samba": DirShare(tmp_path / "samba"),
        },
    )
    (tmp_path / "samba").mkdir()
    source.set_import(drive="usb", folder=None, target=None, party_start=None)
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) >= 1, detail=f"nothing pulled; {source.status()}")
        names = {frame.name for frame in sink.frames}
        assert names == {"Light_usb.fit"}
        view = source.import_view()
        assert [item["id"] for item in view["drives"]] == ["onboard", "usb"]
        assert "sd" not in [item["id"] for item in view["drives"]]
        assert view["drive"] == "usb"
        assert source.status().share == "Udisk Images"
    finally:
        source.stop()


def test_a_selected_sd_share_is_used_when_it_is_present(tmp_path: Path):
    emmc, sd = tmp_path / "emmc", tmp_path / "sd"
    _light(emmc, "Autorun/Light/M42", "Light_emmc.fit", NOW - 5, 1)
    _light(sd, "Autorun/Light/M42", "Light_sd.fit", NOW - 40, 3)
    source = _source(tmp_path, {"EMMC Images": DirShare(emmc), "SD Images": DirShare(sd)})
    source.set_import(drive="sd", folder=None, target=None, party_start=None)
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: any(frame.name == "Light_sd.fit" for frame in sink.frames), detail=f"SD light not pulled; {source.status()}")
        assert {frame.name for frame in sink.frames} == {"Light_sd.fit"}
        assert [item["id"] for item in source.import_view()["drives"]] == ["onboard", "sd"]
        assert source.status().share == "SD Images"
    finally:
        source.stop()


def test_target_ic342_loads_the_folder_ic_342_and_leaves_other_targets(tmp_path: Path):
    root = tmp_path / "emmc"
    _light(root, "Autorun/Light/IC 342", "Light_match.fit", NOW - 20, 4)
    _light(root, "Autorun/Light/M 31", "Light_other.fit", NOW - 20, 5)
    source = _source(tmp_path, {"EMMC Images": DirShare(root)})
    source.set_import(drive="onboard", folder=None, target="IC342", party_start=None)
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) >= 1, detail=f"matched folder was not pulled; {source.status()}")
        assert {frame.name for frame in sink.frames} == {"Light_match.fit"}
        assert source.import_view()["folder"] == "IC 342"
        assert source.import_view()["folders"] == []
        assert set(source.import_view()["folder_listing"]) == {"IC 342", "M 31"}
    finally:
        source.stop()


def test_an_unmatched_target_lists_folders_and_pulls_no_lights(tmp_path: Path):
    root = tmp_path / "emmc"
    _light(root, "Autorun/Light/IC 342", "Light_ic.fit", NOW - 20, 6)
    _light(root, "Autorun/Light/M 31", "Light_m.fit", NOW - 20, 7)
    source = _source(tmp_path, {"EMMC Images": DirShare(root)})
    source.set_import(drive=None, folder=None, target="NGC 6888", party_start=None)
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(
            lambda: source.import_view().get("folders"),
            detail=f"folders were not offered; {source.import_view()} {source.status()}",
        )
        assert set(source.import_view()["folders"]) == {"IC 342", "M 31"}
        assert sink.frames == []
    finally:
        source.stop()


def test_a_picked_folder_is_used_when_the_target_name_does_not_match(tmp_path: Path):
    root = tmp_path / "emmc"
    _light(root, "Autorun/Light/Horsehead", "Light_hh.fit", NOW - 20, 8)
    _light(root, "Autorun/Light/M 31", "Light_m.fit", NOW - 20, 9)
    source = _source(tmp_path, {"EMMC Images": DirShare(root)})
    source.set_import(drive="onboard", folder="Horsehead", target="NGC 6888", party_start=None)
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) == 1, detail=f"picked folder was not pulled; {source.status()}")
        assert sink.frames[0].name == "Light_hh.fit"
    finally:
        source.stop()


def test_a_light_from_the_party_start_second_is_pulled(tmp_path: Path):
    """ASIAIR names only have one-second resolution, so that second is this party, not an earlier one."""
    root = tmp_path / "emmc"
    name = "Light_same_second.fit"
    _light(root, "Autorun/Light/M42", name, PARTY_START, 7)
    source = _source(tmp_path, {"EMMC Images": DirShare(root)})
    source.set_import(drive="onboard", folder=None, target="M42", party_start=PARTY_START)
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: any(frame.name == name for frame in sink.frames), detail="same-second light was skipped")
    finally:
        source.stop()


def test_frames_before_party_start_are_skipped_despite_backfill_and_the_seen_list(tmp_path: Path):
    """Filename time wins. A recent mtime and a huge backfill still do not pull a pre-party frame.

    A frame after the party start is pulled even when the seen baseline lists it and its mtime
    is outside backfill_minutes.
    """
    root = tmp_path / "emmc"
    folder = "Autorun/Light/IC 342"
    _light(root, folder, OLD_NAME, NOW - 30, 11)
    _light(root, folder, NEW_NAME, NOW - 7200, 12)
    _light(root, folder, "Light_after_mtime.fit", PARTY_START + 120, 13)
    _light(root, folder, "Light_before_mtime.fit", PARTY_START - 3600, 14)
    _light(root, "Autorun/Light/M 31", "Light_other_target.fit", NOW - 20, 15)
    seen_key = f"EMMC Images/{folder}/{NEW_NAME}"
    seen_path = tmp_path / "root" / "asiair-seen.json"
    seen_path.parent.mkdir(parents=True, exist_ok=True)
    seen_path.write_text(json.dumps({"by_key": {}, "baseline": [seen_key]}), encoding="utf-8")
    source = _source(
        tmp_path,
        {"EMMC Images": DirShare(root)},
        backfill_minutes=100000,
    )
    source.set_import(drive="onboard", folder=None, target="IC 342", party_start=PARTY_START)
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(
            lambda: {frame.name for frame in sink.frames} >= {NEW_NAME, "Light_after_mtime.fit"},
            detail=f"post-party frames were not pulled; got {[frame.name for frame in sink.frames]} {source.status()}",
        )
        names = {frame.name for frame in sink.frames}
        assert OLD_NAME not in names
        assert "Light_before_mtime.fit" not in names
        assert "Light_other_target.fit" not in names
        assert NEW_NAME in names
    finally:
        source.stop()


def test_put_asiair_persists_the_drive_and_folder_on_the_party(tmp_path: Path):
    client = _client(tmp_path)
    assert client.get("/host/api/asiair/equipment").status_code == 401
    _auth(client)
    summary = client.get("/host/api/asiair/equipment")
    assert summary.status_code == 200
    assert not {"address", "steps", "last_error", "share"} & summary.json().keys()
    created = client.put("/host/api/party", json={"name": "Friday party", "target": "IC342"})
    assert created.status_code == 200
    started = created.json()["party"]["created_at"]
    assert isinstance(started, (int, float)) and started > 0
    saved = client.put("/host/api/asiair", json={"drive": "sd", "folder": "IC 342"})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["drive"] == "sd"
    party = client.get("/host/api/party").json()["party"]
    assert party["asiair_drive"] == "sd"
    assert party["asiair_folder"] == "IC 342"
    assert party["created_at"] == started
    again = client.get("/host/api/asiair").json()
    assert again["drive"] == "sd"
    assert again["folder"] == "IC 342"
    rejected = client.put("/host/api/asiair", json={"drive": "tape"})
    assert rejected.status_code == 422


def test_teardown_stops_a_puller_the_test_left_running(tmp_path: Path):
    """The scan loop blocks on the stop event. Teardown has to set it.

    This test does not call stop(). The puller sleeps for half a minute. Without
    the autouse fixture, pytest waits for that non-daemon thread after the summary.
    """
    import threading

    from host.asiair.clock import RealClock

    root = tmp_path / "emmc"
    (root / "Autorun").mkdir(parents=True)
    transport = FakeTransport({"10.0.0.1": HostBox({"EMMC Images": DirShare(root)})})
    source = create_source(
        {"scan_interval_s": 30, "settle_polls": 1, "settle_interval_s": 0, "backfill_minutes": 10},
        FakePlatform(ssid="ASIAIR_TEST"),
        tmp_path / "data",
        tmp_path / "root",
        transport=transport,
        clock=RealClock(),
    )
    source.start(MemorySink())
    assert source._thread is not None and source._thread.is_alive()
    assert any(thread.name == "asiair" and thread.is_alive() and not thread.daemon for thread in threading.enumerate())


def test_no_asiair_thread_is_left_after_the_previous_test():
    import threading

    alive = [thread for thread in threading.enumerate() if thread.name == "asiair" and thread.is_alive()]
    assert alive == []


def test_calibration_browse_and_read_stays_in_the_chosen_folder(tmp_path):
    import numpy as np
    from astropy.io import fits
    import pytest

    from host.asiair.manual_calibration import frame_reader, list_frames

    root = "Autorun/Flat"
    selected = tmp_path / root / "Ha"
    selected.mkdir(parents=True)
    frame = selected / "flat.fit"
    fits.writeto(frame, np.ones((8, 8), dtype=np.uint16),
                 fits.Header({"FILTER": "Ha", "DATE-OBS": "2026-12-08T20:00:00", "EXPTIME": 1.2}))
    before = frame.read_bytes()
    excluded = tmp_path / root / "Windows"
    excluded.mkdir()
    (excluded / "private.fit").write_bytes(before)
    link = selected / "link.fit"
    try:
        link.symlink_to(excluded / "private.fit")
    except OSError:
        pass  # Windows accounts without symlink permission still exercise the directory allow-list.

    share = DirShare(tmp_path)
    assert list_frames(share, "flat") == [{
        "root": root, "path": root + "/Ha/flat.fit", "name": "flat.fit", "size": len(before),
        "filter": "Ha", "date": "2026-12-08T20:00:00", "exposure": 1.2,
    }]
    opened, size = frame_reader(share, "flat", root, root + "/Ha/flat.fit")
    with opened:
        assert opened.read() == before
    assert size == len(before) and frame.read_bytes() == before
    with pytest.raises(ValueError):
        frame_reader(share, "flat", root, root + "/Windows/private.fit")
    with pytest.raises(FileNotFoundError):
        frame_reader(share, "flat", root, root + "/Ha/link.fit")
