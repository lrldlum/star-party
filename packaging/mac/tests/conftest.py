"""Put the repo root and packaging/mac on sys.path."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-0123456789abcdef0123456789abcdef")  # tests only; real deploys must set their own

MAC = Path(__file__).resolve().parents[1]
ROOT = Path(__file__).resolve().parents[3]
for entry in (str(ROOT), str(MAC)):
    if entry not in sys.path:
        sys.path.insert(0, entry)
