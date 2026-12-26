"""macOS desktop equipment routes answer instead of 404."""

from __future__ import annotations

from host.asiair.macos_equipment import request


def test_macos_connect_rejects_a_public_address() -> None:
    assert request("connect", "8.8.8.8") == {"error": "wrong_network"}


def test_macos_discover_reports_not_found_when_nothing_answers(monkeypatch) -> None:
    monkeypatch.setattr("host.asiair.macos_equipment._smb_open", lambda host, timeout=1.5: False)
    assert request("discover") == {"error": "not_found"}
