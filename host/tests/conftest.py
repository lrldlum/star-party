"""Host tests. Temp directories only. Never bind port 8741."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

import pytest  # noqa: E402

# Keep host party tests independent of the runner's RAM/GPU. Hardware-tier tests override this.
os.environ.setdefault(
    "STARPARTY_HARDWARE_JSON",
    '{"gpu_model":"Test GPU 12GB","vram_bytes":12884901888,"ram_bytes":68719476736,'
    '"cpu_cores":16,"free_disk_bytes":536870912000,"stack_backend_requested":"cuda",'
    '"stack_backend_active":"cuda"}',
)


@pytest.fixture(autouse=True)
def _restore_process_state():
    saved = os.environ.copy()
    yield
    os.environ.clear()
    os.environ.update(saved)
    try:
        from app.config import get_settings
        get_settings.cache_clear()
    except Exception:
        pass
    try:
        import app.db as db
        db._engine_obj = None
        db.SessionLocal = None
    except Exception:
        pass
    try:
        import app.storage as storage
        storage._client = None
    except Exception:
        pass
    try:
        from host.core.disk import install_monitor
        from host.core.limits import reset_limits
        install_monitor(None)
        reset_limits()
    except Exception:
        pass
