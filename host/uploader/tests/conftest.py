"""Uploader tests stay inside pytest's tmp_path. Nothing is written under the repo."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def starparty_home(tmp_path, monkeypatch):
    monkeypatch.setenv("STARPARTY_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture(autouse=True)
def _dummy_fits_skip_preupload_gate(monkeypatch):
    """Uploader fixtures write blank dummy FITS. Gate tests turn this back on."""
    monkeypatch.setenv("STARPARTY_PREUPLOAD_GATE", "0")
