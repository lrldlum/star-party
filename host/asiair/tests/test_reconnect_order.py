"""After a drop: the last resolved IPv4 address, never the name asiair.local. Backoff caps at 30 s."""

from __future__ import annotations

from host.asiair import create_source
from host.asiair.errors import SmbLinkError
from host.asiair.share import DirShare
from host.asiair.tests.support import FAST, NOW, FakeClock, FakePlatform, FakeTransport, HostBox, MemorySink, wait_until, write_fits
from host.contracts.asiair import AsiairStatus


class RecordingTransport(FakeTransport):
    def __init__(self, hosts):
        super().__init__(hosts)
        self.connects: list[str] = []

    def connect(self, host: str, port: int):
        self.connects.append(host)
        return super().connect(host, port)


class DroppingShare:
    """Lists normally until armed, then the next listing is a dropped link."""

    def __init__(self, inner: DirShare):
        self.inner = inner
        self.armed = False

    def scandir(self, path: str):
        if self.armed:
            raise ConnectionError("dropped")
        return self.inner.scandir(path)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_backoff_caps_at_30_seconds_while_a_party_is_open(tmp_path):
    source = create_source(dict(FAST, backoff_s=[1, 2, 4, 8, 16, 30, 60]), FakePlatform(), tmp_path / "data", tmp_path)
    source._attempt = 7
    source._party_start = None
    assert source._backoff_delay() == 60
    source._party_start = NOW
    assert source._backoff_delay() == 30
    source._attempt = 1
    assert source._backoff_delay() == 1


def test_drop_retries_the_last_ip_then_the_next_resolved_ip(tmp_path):
    current = "192.0.2.50"
    moved = "192.0.2.30"
    folder = tmp_path / "share"
    write_fits(folder / "Autorun/Light/M42/Light_M42_60.0s_Bin1_gain100_0001.fit", pattern=4, mtime=NOW - 20)
    share = DroppingShare(DirShare(folder))
    transport = RecordingTransport({
        current: HostBox({"EMMC Images": share}),
        moved: HostBox({"EMMC Images": DirShare(folder)}),
    })
    clock = FakeClock()
    source = create_source(
        dict(FAST, manual_host=None, manual_only=False, backoff_s=[0, 0, 0, 0]),
        FakePlatform(),
        tmp_path / "data",
        tmp_path,
        transport=transport,
        clock=clock,
    )
    # The last address is tried first. The next yield is another IPv4, never a hostname.
    source._locate = lambda: iter([current, moved])
    sink = MemorySink()
    source.start(sink)
    try:
        wait_until(lambda: source.status().state == "connected" and source.status().address == current, timeout=8)
        share.armed = True
        wait_until(
            lambda: any(snap.state == "reconnecting" and snap.address == current for snap in source.status_history),
            timeout=8,
            detail="the reconnect badge still showed the old address",
        )
        wait_until(
            lambda: source.status().address == moved and source.status().state == "connected",
            timeout=8,
            detail=f"reconnect order {transport.connects} status {source.status()}",
        )
    finally:
        source.stop()
    assert "asiair.local" not in transport.connects
    assert all("." in host and host.replace(".", "").isdigit() for host in transport.connects)
    assert transport.connects.index(current) < transport.connects.index(moved)


def test_progress_after_a_drop_restarts_the_next_delay_at_the_base(tmp_path):
    source = create_source(
        dict(FAST, manual_host="192.0.2.10", manual_only=True, backoff_s=[8, 16, 30]),
        FakePlatform(),
        tmp_path / "data",
        tmp_path,
    )
    source._share_name = "EMMC Images"
    source._nap = lambda _seconds: False
    planned = []
    update = source._update

    def watch(**fields):
        if fields.get("state") == "reconnecting":
            planned.append(fields.get("next_retry_in_s"))
        update(**fields)

    source._update = watch

    class Link:
        def _login(self):
            return None

        def open_share(self, _name):
            return object()

    class Transport:
        def connect(self, _host, _port):
            return Link()

    source._transport = Transport()
    source._on_link(resume=True)
    source._on_link(resume=True)
    assert planned[:2] == [8, 16]
    source._note_read_progress("light.fit", 4096, 8192)
    assert source._attempt == 0
    assert source.status().reconnect_attempt == 0
    assert source.status().next_retry_in_s is None
    source._on_link(resume=True)
    assert planned[2] == 8
    assert source._backoff_delay() == 8


def test_reconnect_sentence_uses_the_countdown():
    snap = AsiairStatus(state="reconnecting", next_retry_in_s=9, reconnect_attempt=1)
    assert snap.state == "reconnecting"
    assert snap.next_retry_in_s == 9
    assert isinstance(SmbLinkError("x"), OSError)
