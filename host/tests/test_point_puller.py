"""My Equipment's verified ASIAIR feeds the frame puller (no data is written anywhere but tmp_path)."""
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from host.asiair import create_source
from host.asiair.share import DirShare
from host.asiair.tests.support import (
    FAST, NOW, FakeClock, FakePlatform, FakeTransport, HostBox, MemorySink, wait_until, write_fits,
)
from host.contracts.asiair import AsiairStatus
from host.core.factories import autostart_desktop_asiair, point_puller_at, remembered_asiair_host


class _Source:
    """Minimal stand-in with the retarget contract."""

    def __init__(self, state="idle", retarget="stopped", running=True):
        self._state = state
        self._retarget = retarget
        self._running = running
        self.starts = []
        self.retargets = []

    def status(self):
        return AsiairStatus(state=self._state)

    def retarget(self, host):
        self.retargets.append(host)
        return self._retarget

    def is_running(self):
        return self._running

    def start(self, sink, manual_host=None):
        self.starts.append((sink, manual_host))


class _Sink:
    started = False

    def start(self):
        self.started = True


def _state(tmp_path, source, config=None):
    return SimpleNamespace(asiair=source, frame_sink=_Sink(), config=config or {}, root=tmp_path)


def test_no_worker_means_start_on_the_verified_address(tmp_path):
    source = _Source()
    state = _state(tmp_path, source)
    assert point_puller_at(state, "192.0.2.10") == "started"
    assert source.starts[-1][1] == "192.0.2.10" and state.frame_sink.started


def test_never_reports_success_without_a_live_worker(tmp_path):
    assert point_puller_at(_state(tmp_path, _Source(running=False)), "192.0.2.10") == "busy"


def test_running_puller_is_retargeted_in_place_without_start_or_stop(tmp_path):
    source = _Source(state="error", retarget="retargeted")
    assert point_puller_at(_state(tmp_path, source), "192.0.2.11") == "retargeted"
    assert source.retargets == ["192.0.2.11"] and source.starts == []


def test_connected_to_another_device_switches(tmp_path):
    assert point_puller_at(_state(tmp_path, _Source("connected", "switching")), "192.0.2.12") == "switching"


def test_turned_off_puller_stays_off(tmp_path):
    source = _Source()
    assert point_puller_at(_state(tmp_path, source, {"asiair": {"enabled": False}}), "192.0.2.13") == "off"
    assert source.starts == [] and source.retargets == []


def test_autostart_uses_the_remembered_device(tmp_path):
    (tmp_path / "equipment-asiair.json").write_text(json.dumps({"host": "192.0.2.14"}), encoding="utf-8")
    source = _Source()
    state = _state(tmp_path, source)
    assert remembered_asiair_host(state) == "192.0.2.14"
    assert autostart_desktop_asiair(state) is True
    assert source.starts[-1][1] == "192.0.2.14"


def test_config_address_wins_over_remembered(tmp_path):
    (tmp_path / "equipment-asiair.json").write_text(json.dumps({"host": "192.0.2.14"}), encoding="utf-8")
    source = _Source()
    autostart_desktop_asiair(_state(tmp_path, source, {"asiair": {"manual_host": "192.0.2.15"}}))
    assert source.starts[-1][1] == "192.0.2.15"


# --- the real puller with a fake SMB transport (QA's E1 and E2 repros) ---------------------------------

class SlowMissTransport(FakeTransport):
    """An unreachable address blocks for miss_delay seconds, like a real SMB probe that times out."""

    def __init__(self, hosts, miss_delay):
        super().__init__(hosts)
        self.miss_delay = miss_delay

    def probe(self, host, port, timeout):
        if host not in self.hosts:
            time.sleep(self.miss_delay)
        return super().probe(host, port, timeout)


def _share(tmp_path: Path, name: str):
    root = tmp_path / name
    write_fits(root / "Autorun/Light/M42/Light_M42_60.0s_Bin1_gain100_0001.fit", image_type="Light", pattern=3, mtime=NOW - 30)
    return DirShare(root)


def _real(tmp_path, transport):
    return create_source(dict(FAST), FakePlatform(ssid=None), tmp_path / "data", tmp_path / "root",
                         transport=transport, clock=FakeClock())


def test_e1_retarget_during_a_slow_probe_still_ends_up_pulling(tmp_path):
    good = "192.0.2.20"
    transport = SlowMissTransport({good: HostBox({"EMMC Images": _share(tmp_path, "emmc")})}, miss_delay=5.0)
    source = _real(tmp_path, transport)
    sink = MemorySink()
    state = _state(tmp_path, source)
    state.frame_sink = sink
    source.start(sink, manual_host="192.0.2.99")  # unreachable
    try:
        time.sleep(0.5)  # the worker is inside the 5 s probe
        assert source.status().state in {"searching", "idle", "error"}
        assert point_puller_at(state, good) == "retargeted"
        wait_until(lambda: source.status().state == "connected" and len(sink.frames) == 1, timeout=30,
                   detail="the retargeted puller never connected and pulled")
        assert source.status().address == good
        assert source.is_running()
    finally:
        source.stop(timeout=10)


def test_e1_after_a_stop_in_progress_start_waits_instead_of_returning_dead(tmp_path):
    good = "192.0.2.21"
    transport = SlowMissTransport({good: HostBox({"EMMC Images": _share(tmp_path, "emmc")})}, miss_delay=3.0)
    source = _real(tmp_path, transport)
    sink = MemorySink()
    source.start(sink, manual_host="192.0.2.98")
    try:
        time.sleep(0.5)
        source.stop(timeout=0.2)  # returns while the worker is still in the probe
        source.start(sink, manual_host=good)  # must wait for the old worker, then start a new one
        assert source.is_running()
        wait_until(lambda: len(sink.frames) == 1, timeout=30, detail="no frame after restart")
    finally:
        source.stop(timeout=10)


def test_e2_connected_puller_switches_when_a_different_asiair_is_verified(tmp_path):
    a, b = "192.0.2.30", "192.0.2.31"
    transport = SlowMissTransport({a: HostBox({"EMMC Images": _share(tmp_path, "a")}),
                                   b: HostBox({"EMMC Images": _share(tmp_path, "b")})}, miss_delay=0.0)
    source = _real(tmp_path, transport)
    sink = MemorySink()
    state = _state(tmp_path, source)
    state.frame_sink = sink
    source.start(sink, manual_host=a)
    try:
        wait_until(lambda: source.status().state == "connected" and source.status().address == a, timeout=15)
        assert point_puller_at(state, a) == "kept"
        assert point_puller_at(state, b) == "switching"
        wait_until(lambda: source.status().state == "connected" and source.status().address == b, timeout=15,
                   detail="puller stayed on the old ASIAIR")
        assert source.is_running()
    finally:
        source.stop(timeout=10)
