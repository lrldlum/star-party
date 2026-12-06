"""NEW-13: an ASIAIR restart must not tell the user the SMB login failed."""

from pathlib import Path

from host.asiair import create_source
from host.asiair.errors import SmbLoginError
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


def test_a_restart_login_failure_is_reported_as_unreachable(tmp_path: Path):
    root = tmp_path / "emmc"
    write_fits(root / "Autorun/Light/M42/Light_after.fit", pattern=3, mtime=NOW - 20)

    class Restarted(DirShare):
        def __init__(self, folder: Path) -> None:
            super().__init__(folder)
            self.armed = False
            self.fired = False

        def scandir(self, path: str):
            if self.armed and not self.fired:
                self.fired = True
                raise SmbLoginError("SMB login failed")
            return super().scandir(path)

    share = Restarted(root)
    transport = FakeTransport({"10.0.0.1": HostBox({"EMMC Images": share})})
    source = create_source(
        dict(FAST, backoff_s=[0, 0, 0, 0, 0, 0, 0]),
        FakePlatform(ssid="ASIAIR_X"),
        tmp_path / "data",
        tmp_path / "root",
        transport=transport,
        clock=FakeClock(),
    )
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: any(frame.name == "Light_after.fit" for frame in sink.frames))
        share.armed = True
        wait_until(
            lambda: any(snap.state == "reconnecting" for snap in source.status_history),
            timeout=5,
            detail="restart did not reconnect",
        )
    finally:
        source.stop()
    messages = [snap.last_error or "" for snap in source.status_history]
    assert all("SMB login failed" not in message for message in messages)
    assert any("unreachable" in message.lower() for message in messages)
