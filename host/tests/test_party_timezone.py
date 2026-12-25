"""Frames taken after a UTC party start are not skipped in America/New_York."""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from pathlib import Path

from host.asiair import create_source
from host.asiair.share import DirShare
from host.asiair.tests.support import FAST, FakeClock, FakePlatform, FakeTransport, HostBox, MemorySink, wait_until, write_fits
from host.core.app import _party_epoch


def _new_york():
    previous = os.environ.get("TZ")
    os.environ["TZ"] = "America/New_York"
    time.tzset()

    def restore() -> None:
        if previous is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = previous
        time.tzset()

    return restore


def test_a_naive_utc_party_start_is_not_shifted_five_hours():
    restore = _new_york()
    try:
        naive = datetime(2026, 12, 13, 3, 0, 0)
        want = datetime(2026, 12, 13, 3, 0, tzinfo=timezone.utc).timestamp()
        assert _party_epoch(naive) == want
        # The bug this guards: naive.timestamp() in New York reads 03:00 as Eastern, five hours later.
        assert naive.timestamp() == want + 5 * 3600
    finally:
        restore()


def test_a_frame_after_party_start_is_not_skipped_in_new_york(tmp_path: Path):
    """22:30 Eastern is 03:30 UTC. A party that started at 03:00 UTC must take that frame."""
    restore = _new_york()
    try:
        start = _party_epoch(datetime(2026, 12, 13, 3, 0, 0))
        assert start is not None
        kept = "Light_M42_60.0s_Bin1_2600MC_gain100_20261212-223000_0.0deg_0.0C_0001.fit"
        skipped = "Light_M42_60.0s_Bin1_2600MC_gain100_20261212-210000_0.0deg_0.0C_0002.fit"
        root = tmp_path / "emmc"
        folder = root / "Autorun" / "Light" / "M42"
        folder.mkdir(parents=True)
        write_fits(folder / kept, image_type="Light", naxis1=8, naxis2=8, pattern=3, mtime=start + 60)
        write_fits(folder / skipped, image_type="Light", naxis1=8, naxis2=8, pattern=4, mtime=start - 3600)
        local_kept = datetime(2026, 12, 12, 22, 30, 0).timestamp()
        assert local_kept >= start
        assert datetime(2026, 12, 12, 21, 0, 0).timestamp() < start
        transport = FakeTransport({"192.0.2.20": HostBox({"EMMC Images": DirShare(root)})})
        source = create_source(
            dict(FAST, manual_host="192.0.2.20"),
            FakePlatform(ssid="ASIAIR_TEST"),
            tmp_path / "data",
            tmp_path / "root",
            transport=transport,
            clock=FakeClock(),
        )
        source.set_import(drive="onboard", folder=None, target="M42", party_start=start)
        sink = MemorySink()
        source.start(sink)
        try:
            wait_until(lambda: any(frame.name == kept for frame in sink.frames), detail="post-start frame was skipped")
            assert skipped not in {frame.name for frame in sink.frames}
        finally:
            source.stop()
    finally:
        restore()


def test_ingest_follows_a_close_and_a_new_choice_without_restart():
    from types import SimpleNamespace

    from host.core.ingest import HostIngest

    class Store:
        def __init__(self):
            self.value = {"id": 1, "status": "open", "stack_id": "aaaaaa"}

        def resolve_feed(self, _memory):
            return self.value

    store = Store()
    state = SimpleNamespace(
        party={"id": 1, "status": "open", "stack_id": "aaaaaa"},
        invites=SimpleNamespace(store=store),
        asiair=SimpleNamespace(),
    )
    sink = HostIngest(state)
    assert sink._bind() is not None and sink._bind().stack_id == "aaaaaa"
    store.value = None
    assert sink._bind() is None
    store.value = {"id": 2, "status": "open", "stack_id": "bbbbbb"}
    assert sink._bind().stack_id == "bbbbbb"
