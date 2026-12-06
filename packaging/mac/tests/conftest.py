"""Put the repo root and packaging/mac on sys.path."""

from __future__ import annotations

import sys
from pathlib import Path

MAC = Path(__file__).resolve().parents[1]
ROOT = Path(__file__).resolve().parents[3]
for entry in (str(ROOT), str(MAC)):
    if entry not in sys.path:
        sys.path.insert(0, entry)
