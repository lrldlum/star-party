"""Read a copy of the live linear stack. The npz on disk is not opened for write."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

_CHUNK_ROWS = 64


def load_linear_copy(root: Path) -> np.ndarray | None:
    """Mean of ``cache/live_running.npz``, copied into a new float32 array.

    The sums on disk are float64. They are converted and divided in row
    chunks so a 26 MP colour stack does not hold two full float64 copies.
    Returns None when the running stack is not there. Does not read or write
    ``master_linear.npy``.
    """
    path = Path(root) / "cache" / "live_running.npz"
    if not path.is_file():
        return None
    with np.load(path, allow_pickle=False) as z:
        sum_w = z["sum_w"]
        sum_wx = z["sum_wx"]
        out = np.empty(sum_wx.shape, dtype=np.float32)
        height = int(sum_wx.shape[0])
        for y0 in range(0, height, _CHUNK_ROWS):
            y1 = min(height, y0 + _CHUNK_ROWS)
            weight = np.asarray(sum_w[y0:y1], dtype=np.float32)
            total = np.asarray(sum_wx[y0:y1], dtype=np.float32)
            strip = out[y0:y1]
            np.divide(total, weight, out=strip, where=weight > 0)
            bad = ~np.isfinite(strip) | (weight <= 0)
            if bad.any():
                strip[bad] = np.nan
    return out


def accepted_count(root: Path) -> int:
    path = Path(root) / "manifest.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    subs = manifest.get("subs") or {}
    if not isinstance(subs, dict):
        return 0
    return sum(1 for row in subs.values() if isinstance(row, dict) and row.get("status") == "accepted")
