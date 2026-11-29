"""Disk cap pauses ingest and deletes nothing."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi import HTTPException

from host.core.disk import DiskMonitor, assert_upload_space, install_monitor
from host.core.stubs import StubAsiairSource, StubUploader


def _hash(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        digest.update(str(path.relative_to(root)).encode())
        if path.is_file() and not path.is_symlink():
            digest.update(path.read_bytes())
    return digest.hexdigest()


def test_tiny_cap_pauses_and_resumes_without_deleting(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    (data / "keep.txt").write_bytes(b"abc" * 100)
    before = _hash(data)
    asiair = StubAsiairSource()
    asiair.start(StubUploader())
    monitor = DiskMonitor(
        data,
        lambda: {"disk_cap_gb": 1 / (2 ** 30), "min_free_gb": 0},
        lambda _path: 10 ** 15,
        asiair,
    )
    snap = monitor.snapshot()
    assert snap["full"] is True
    assert snap["full_reason"]
    assert asiair.status().paused_reason == "disk_full"
    assert _hash(data) == before
    monitor.config_getter = lambda: {"disk_cap_gb": 100, "min_free_gb": 0}
    monitor._used_at = 0
    resumed = monitor.snapshot()
    assert resumed["full"] is False
    assert asiair.status().paused_reason is None
    assert _hash(data) == before

    monkeypatch.setenv("HOST_MODE", "1")
    install_monitor(monitor)
    monitor.config_getter = lambda: {"disk_cap_gb": 1 / (2 ** 30), "min_free_gb": 0}
    monitor._used_at = 0
    monitor.snapshot()
    with pytest.raises(HTTPException) as exc:
        assert_upload_space()
    assert exc.value.status_code == 507
    assert "disk is full" in exc.value.detail.lower()
    assert _hash(data) == before
