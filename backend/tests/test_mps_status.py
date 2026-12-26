"""Host status reports the MPS backend when that stacker is active."""

from __future__ import annotations

from app.engine import gpu


def test_backend_name_reports_mps(monkeypatch):
    monkeypatch.setenv("STACK_BACKEND", "mps")
    monkeypatch.setenv("STACK_FAKE_MPS", "1")
    gpu.reset()
    assert gpu.backend_name() == "mps"
    assert gpu.startup_check() == "mps"
    gpu.reset()


def test_backend_name_falls_back_to_cpu_without_mps(monkeypatch):
    monkeypatch.setenv("STACK_BACKEND", "mps")
    monkeypatch.delenv("STACK_FAKE_MPS", raising=False)
    gpu.reset()
    assert gpu.backend_name() == "cpu"
    gpu.reset()
