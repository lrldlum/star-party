"""Read a copy of the live linear stack. The npz on disk is not opened for write."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np


def load_linear_copy(root: Path) -> np.ndarray | None:
    """Mean of ``cache/live_running.npz``, copied into a new array.

    Returns None when the running stack is not there. Does not read or write
    ``master_linear.npy``.
    """
    path = Path(root) / "cache" / "live_running.npz"
    if not path.is_file():
        return None
    with np.load(path, allow_pickle=False) as z:
        sum_w = np.array(z["sum_w"], dtype=np.float64, copy=True)
        sum_wx = np.array(z["sum_wx"], dtype=np.float64, copy=True)
    with np.errstate(all="ignore"):
        mean = sum_wx / sum_w
    bad = ~np.isfinite(mean) | (sum_w <= 0)
    mean = np.where(bad, np.nan, mean)
    return mean.astype(np.float32)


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
