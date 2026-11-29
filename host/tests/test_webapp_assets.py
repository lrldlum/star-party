"""Every image the guest bundle names is a file the host can serve."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEBAPP = ROOT / "backend" / "app" / "static" / "webapp"


def test_bundle_asset_urls_exist_on_disk() -> None:
    missing = []
    uris = set()
    for js in WEBAPP.rglob("*.js"):
        uris.update(re.findall(r"/assets/[A-Za-z0-9_@./+-]+\.png", js.read_text(encoding="utf-8", errors="ignore")))
    assert uris, "the guest bundle names no images"
    for uri in sorted(uris):
        if not (WEBAPP / uri.lstrip("/")).is_file():
            missing.append(uri)
    assert not missing, missing[:8]
