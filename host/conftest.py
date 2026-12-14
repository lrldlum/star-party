"""Parent conftest for the host package.

Loaded before ``host.platform.tests`` because that directory is a package.
Its import loads ``host.platform``, which imports ``fcntl``. On Windows the
stand-in has to be in ``sys.modules`` first.

The ASIAIR puller thread is not a daemon: Quit joins it. A test that returns
while that thread is still in its scan sleep makes pytest wait after the
summary. Teardown stops every puller still running.
"""

from __future__ import annotations

import os
import tempfile

import pytest

os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-0123456789abcdef0123456789abcdef")  # tests only; real deploys must set their own
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="sp-host-data-"))
os.environ.setdefault("PARTY_IDLE_SWEEP", "0")

from host._fcntl_shim import install_fcntl

install_fcntl()


@pytest.fixture(autouse=True)
def _stop_asiair_pullers():
    yield
    try:
        from host.asiair.source import stop_live_sources
    except Exception:
        return
    stop_live_sources()
