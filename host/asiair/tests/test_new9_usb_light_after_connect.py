"""NEW-9: a USB light that appears after connect, while the stick was empty, is pulled."""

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


def test_a_light_that_lands_on_usb_after_connect_is_pulled(tmp_path: Path):
    emmc, udisk = tmp_path / "emmc", tmp_path / "udisk"
    write_fits(emmc / "Autorun/Light/M42/Light_emmc.fit", pattern=1, mtime=NOW - 50)
    udisk.mkdir()
    transport = FakeTransport({"10.0.0.1": HostBox({"EMMC Images": DirShare(emmc), "Udisk Images": DirShare(udisk)})})
    source = create_source(
        dict(FAST),
        FakePlatform(ssid="ASIAIR_X"),
        tmp_path / "data",
        tmp_path / "root",
        transport=transport,
        clock=FakeClock(),
    )
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: any(frame.name == "Light_emmc.fit" for frame in sink.frames))
        write_fits(udisk / "Autorun/Light/M31/Light_usb.fit", naxis1=8, naxis2=8, pattern=2, mtime=NOW - 5)
        wait_until(
            lambda: any(frame.name == "Light_usb.fit" for frame in sink.frames),
            timeout=8,
            detail=f"USB light never pulled; status={source.status()}",
        )
        assert source.status().share == "Udisk Images"
    finally:
        source.stop()
