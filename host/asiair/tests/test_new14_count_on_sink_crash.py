"""NEW-14: a plain exception from the sink must not inflate frames_pulled."""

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


def test_frames_pulled_matches_frames_accepted_after_a_sink_crash(tmp_path: Path):
    root = tmp_path / "emmc"
    write_fits(root / "Autorun/Light/M42/Light_once.fit", pattern=7, mtime=NOW - 10)
    transport = FakeTransport({"10.0.0.1": HostBox({"EMMC Images": DirShare(root)})})
    source = create_source(
        dict(FAST, backoff_s=[0] * 7),
        FakePlatform(ssid="ASIAIR_X"),
        tmp_path / "data",
        tmp_path / "root",
        transport=transport,
        clock=FakeClock(),
    )
    sink = MemorySink()
    state = {"n": 0}
    real = sink.accept

    def accept(frame):
        state["n"] += 1
        if state["n"] == 1:
            raise OSError("disk hiccup in the sink")
        return real(frame)

    sink.accept = accept
    source.start(sink)
    try:
        wait_until(lambda: len(sink.frames) == 1, timeout=10)
    finally:
        source.stop()
    assert source.status().frames_pulled == len(sink.frames), (source.status().frames_pulled, len(sink.frames))
