"""Make ``host`` importable and shut tunnels down if a test fails midway."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def managers():
    """Collect managers so a failed test still stops their tunnel processes."""
    found = []
    yield found
    for manager in found:
        close = getattr(manager, "close", None)
        if callable(close):
            close()
        else:
            manager.stop_tunnel()
