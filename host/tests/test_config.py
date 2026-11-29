"""Config defaults, unknown keys, invalid values, and the port_fallback flag."""

from __future__ import annotations

from host.core.config import default_config, host_page_changes, load_config, normalize, save_config


def test_unknown_keys_kept_and_invalid_port_falls_back(caplog):
    cfg = normalize({"schema_version": 1, "port": "nope", "extra": {"kept": True}, "disk_cap_gb": 0})
    assert cfg["port"] == 8741
    assert cfg["extra"] == {"kept": True}
    assert cfg["disk_cap_gb"] == 0
    assert cfg["port_fallback"] is False
    assert "port" in caplog.text


def test_port_fallback_must_be_bool():
    assert normalize({"port_fallback": "yes"})["port_fallback"] is False
    assert normalize({"port_fallback": True})["port_fallback"] is True


def test_atomic_round_trip_and_host_page_keys(tmp_path):
    path = tmp_path / "config.json"
    save_config(path, default_config())
    loaded = load_config(path)
    assert loaded["schema_version"] == 1
    assert loaded["port"] == 8741
    patch = host_page_changes({
        "lan_mode": True,
        "port": 9,
        "port_fallback": True,
        "tunnel": {"enabled": True, "url": "https://nope.example"},
        "asiair": {"enabled": False, "scan_interval_s": 1},
        "party": {"name": "Friday", "target": "M42"},
    })
    assert "port" not in patch
    assert "port_fallback" not in patch
    assert patch["tunnel"] == {"enabled": True}
    assert patch["asiair"] == {"enabled": False}
    assert "scan_interval_s" not in patch["asiair"]
