"""My Equipment's verified ASIAIR feeds the frame puller (no data is written anywhere but tmp_path)."""
import json
from types import SimpleNamespace

from host.contracts.asiair import AsiairStatus
from host.core.factories import autostart_desktop_asiair, point_puller_at, remembered_asiair_host


class _Source:
    def __init__(self, state="idle"):
        self._state = state
        self.starts = []
        self.stops = 0
        self._manual_host = None

    def status(self):
        return AsiairStatus(state=self._state)

    def start(self, sink, manual_host=None):
        self.starts.append((sink, manual_host))

    def stop(self, timeout=2.0):
        self.stops += 1


class _Sink:
    started = False

    def start(self):
        self.started = True


def _state(tmp_path, source, config=None):
    return SimpleNamespace(asiair=source, frame_sink=_Sink(), config=config or {}, root=tmp_path)


def test_idle_puller_starts_on_the_verified_address(tmp_path):
    source = _Source("idle")
    state = _state(tmp_path, source)
    assert point_puller_at(state, "192.0.2.10") == "started"
    assert source.starts[-1][1] == "192.0.2.10"
    assert state.frame_sink.started and source.stops == 0


def test_searching_puller_is_retargeted(tmp_path):
    source = _Source("error")
    assert point_puller_at(_state(tmp_path, source), "192.0.2.11") == "retargeted"
    assert source.stops == 1 and source._manual_host == "192.0.2.11"


def test_connected_puller_is_never_interrupted(tmp_path):
    source = _Source("connected")
    assert point_puller_at(_state(tmp_path, source), "192.0.2.12") == "kept"
    assert source.starts == [] and source.stops == 0


def test_turned_off_puller_stays_off(tmp_path):
    source = _Source("idle")
    assert point_puller_at(_state(tmp_path, source, {"asiair": {"enabled": False}}), "192.0.2.13") == "off"
    assert source.starts == []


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
