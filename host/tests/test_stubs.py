"""Stubs are deterministic, and a missing factory falls back to them."""

from __future__ import annotations

from host.core.factories import load_asiair, load_network, load_uploader
from host.core.stubs import StubAsiairSource, StubNetworkManager, StubUploader
from host.platform.fake import FakePlatform


class _Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def test_asiair_stub_script():
    clock = _Clock()
    source = StubAsiairSource(clock=clock)
    sink = StubUploader()
    assert source.status().state == "idle"
    source.start(sink, manual_host="10.0.0.1")
    assert source.status().state == "searching"
    clock.t = 1.5
    connected = source.status()
    assert connected.state == "connected"
    assert connected.frames_pulled >= 1
    clock.t = 3.2
    again = source.status()
    assert again.state == "reconnecting"
    assert again.reconnect_attempt == 1
    source.pause("disk_full")
    assert source.status().paused_reason == "disk_full"
    source.resume()
    assert source.status().paused_reason is None


def test_factories_fall_back(tmp_path, monkeypatch):
    monkeypatch.delenv("HOST_STUBS", raising=False)
    platform = FakePlatform()
    # asiair, network, and the guest uploader have landed. HOST_STUBS=1 still returns the stubs.
    from host.asiair import create_source
    from host.network.manager import NetworkManager
    from host.uploader.http_uploader import HttpUploader

    loaded = load_asiair({}, platform, tmp_path, tmp_path, stubs=False)
    assert type(loaded) is type(create_source({}, platform, tmp_path, tmp_path))
    wired = load_network({}, platform, 9, stubs=False)
    assert isinstance(wired, NetworkManager)
    assert wired.port == 9
    assert wired.bind_addresses() == [("127.0.0.1", 9)]
    assert isinstance(load_uploader(tmp_path, platform, {}, stubs=False), HttpUploader)
    monkeypatch.setenv("HOST_STUBS", "1")
    assert isinstance(load_asiair({}, platform, tmp_path, tmp_path, stubs=False), StubAsiairSource)
    assert isinstance(load_uploader(tmp_path, platform, {}, stubs=False), StubUploader)
    assert isinstance(load_network({}, platform, 9, stubs=False), StubNetworkManager)
    assert isinstance(load_network({}, platform, 9, stubs=True), StubNetworkManager)
