"""The v5 window never opens the host admin page, so the puller must start on its own.

These failed while load_asiair() turned a missing smbclient/sspilib import into a silent
stub, and the puller started only on POST /host/api/asiair/connect.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from host.core.factories import autostart_desktop_asiair, load_asiair


ROOT = Path(__file__).resolve().parents[2]


def test_windows_host_requirements_pin_sspilib():
    text = (ROOT / "packaging/windows/requirements-host-win.txt").read_text()
    assert "sspilib>=0.5.0" in text


def test_missing_sspilib_is_logged_and_not_stubbed(monkeypatch, caplog):
    import host.core.factories as factories

    def boom():
        raise ModuleNotFoundError("No module named 'sspilib'")

    monkeypatch.setattr(factories, "_import_asiair", boom)
    with caplog.at_level(logging.ERROR):
        with pytest.raises(ModuleNotFoundError, match="sspilib"):
            load_asiair({}, None, Path("."), Path("."))
    assert "sspilib" in caplog.text
    assert "will not pull" in caplog.text


class _Source:
    def __init__(self):
        self.started = None

    def start(self, sink, manual_host=None):
        self.started = (sink, manual_host)


class _Sink:
    def __init__(self):
        self.started = False

    def start(self):
        self.started = True


def test_desktop_window_starts_the_puller_without_the_admin_page():
    source = _Source()
    sink = _Sink()
    state = type("S", (), {})()
    state.config = {"asiair": {"manual_host": "192.168.40.200"}}
    state.asiair = source
    state.frame_sink = sink
    assert autostart_desktop_asiair(state) is True
    assert sink.started is True
    assert source.started == (sink, "192.168.40.200")


def test_turned_off_asiair_is_not_autostarted():
    source = _Source()
    state = type("S", (), {})()
    state.config = {"asiair": {"enabled": False, "manual_host": "192.168.40.200"}}
    state.asiair = source
    state.frame_sink = _Sink()
    assert autostart_desktop_asiair(state) is False
    assert source.started is None


def test_desktop_spawn_marks_the_window():
    text = (ROOT / "packaging/windows/desktop/main.js").read_text()
    assert "STARPARTY_DESKTOP" in text
