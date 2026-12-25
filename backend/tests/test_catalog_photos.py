"""Every visual-catalog card has a local DSS thumbnail the host can serve."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "mobile" / "src" / "imaging-catalog.json"
PHOTOS = ROOT / "backend" / "app" / "static" / "starboard" / "photos"


def test_visual_catalog_photos_exist_on_disk():
    catalog = json.loads(CATALOG.read_text())
    missing = []
    assert (PHOTOS / "sky-fallback.jpg").is_file()
    for target in catalog["targets"]:
        path = PHOTOS / f"{target['id']}.jpg"
        if not path.is_file() or path.stat().st_size < 1000:
            missing.append(target["id"])
        else:
            assert path.read_bytes()[:2] == b"\xff\xd8"
    assert not missing, missing
    assert 40 <= len(catalog["targets"]) <= 80
