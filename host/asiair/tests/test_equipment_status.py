"""Status polls must not open an SMB session while the puller is connected, or more than once per 30 s."""

from __future__ import annotations

import subprocess
import sys
import time

from host.asiair.windows_equipment import ProbeGate, cancel_probe, puller_view, status_report
from host.contracts.asiair import AsiairStatus


def test_connected_puller_never_starts_a_probe():
    started = []
    gate = ProbeGate()
    puller = AsiairStatus(state="connected", address="192.0.2.10", frames_pulled=3,
                          current_file="Light_0002.fit", current_bytes=4096, current_total=8000)
    body = status_report(puller, {"host": "192.0.2.10"}, gate, now=100.0, start_probe=started.append)
    assert started == []
    assert body["state"] == "connected"
    assert body["host"] == "192.0.2.10"
    assert body["frames_pulled"] == 3
    assert body["current_file"] == "Light_0002.fit"
    assert body["current_bytes"] == 4096
    status_report(puller, {"host": "192.0.2.10"}, gate, now=1000.0, start_probe=started.append)
    assert started == []


def test_disconnected_probe_is_at_most_once_per_30_seconds():
    started = []
    gate = ProbeGate()
    puller = AsiairStatus(state="reconnecting", address="192.0.2.10", next_retry_in_s=8, reconnect_attempt=2)
    first = status_report(puller, {"host": "192.0.2.10"}, gate, now=10.0, start_probe=started.append)
    assert started == ["192.0.2.10"]
    assert first["state"] == "reconnecting"
    assert first["next_retry_in_s"] == 8
    assert "Reconnecting" not in first  # the screen builds the sentence from the countdown
    status_report(puller, {"host": "192.0.2.10"}, gate, now=39.9, start_probe=started.append)
    assert started == ["192.0.2.10"]
    gate.running = False
    gate.body = {"host": "192.0.2.10", "error": "not_found"}
    status_report(puller, {"host": "192.0.2.10"}, gate, now=40.0, start_probe=started.append)
    assert started == ["192.0.2.10", "192.0.2.10"]


def test_no_saved_device_does_not_probe():
    started = []
    body = status_report(AsiairStatus(state="idle"), None, ProbeGate(), now=0.0, start_probe=started.append)
    assert started == []
    assert body["error"] == "not_found"
    assert puller_view(AsiairStatus(state="searching"))["state"] == "searching"


def test_cancel_kills_the_probe_process():
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        import host.asiair.windows_equipment as equipment

        equipment._probe_proc = proc
        assert cancel_probe() is True
        proc.wait(timeout=5)
        assert proc.returncode is not None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
