#!/usr/bin/env python3
"""Download local DSS2 thumbnails for the Create-a-Star-Party visual catalog.

Images come from CDS hips2fits (DSS2 color). They are stored under
backend/app/static/starboard/photos so the desktop host can serve them offline.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "mobile" / "src" / "imaging-catalog.json"
DEST = ROOT / "backend" / "app" / "static" / "starboard" / "photos"
UA = "StarParty/1.0 (local catalog thumbnails; +https://github.com/lrldlum/star-party)"


def fov_deg(size_arcmin: float) -> float:
    return min(3.2, max(0.28, (size_arcmin / 60.0) * 2.4))


def fetch_dss(ra: float, dec: float, size_arcmin: float) -> bytes:
    query = urllib.parse.urlencode({
        "hips": "CDS/P/DSS2/color",
        "width": 480,
        "height": 320,
        "fov": f"{fov_deg(size_arcmin):.3f}",
        "projection": "TAN",
        "coordsys": "icrs",
        "ra": f"{ra:.5f}",
        "dec": f"{dec:.5f}",
        "format": "jpg",
    })
    url = f"https://alasky.cds.unistra.fr/hips-image-services/hips2fits?{query}"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=45) as response:
        data = response.read()
    if data[:2] != b"\xff\xd8":
        raise RuntimeError(f"hips2fits did not return a JPEG for {ra},{dec}")
    image = Image.open(BytesIO(data)).convert("RGB")
    out = BytesIO()
    image.save(out, format="JPEG", quality=82, optimize=True)
    return out.getvalue()


def write_fallback(path: Path) -> None:
    image = Image.new("RGB", (480, 320), (6, 10, 22))
    draw = ImageDraw.Draw(image)
    rng = 17
    for i in range(140):
        rng = (rng * 1103515245 + 12345) & 0x7FFFFFFF
        x = rng % 480
        rng = (rng * 1103515245 + 12345) & 0x7FFFFFFF
        y = rng % 320
        rng = (rng * 1103515245 + 12345) & 0x7FFFFFFF
        bright = 90 + (rng % 140)
        r = 1 if rng % 5 else 2
        draw.ellipse((x - r, y - r, x + r, y + r), fill=(bright, bright, min(255, bright + 20)))
    image = image.filter(ImageFilter.GaussianBlur(radius=0.4))
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="JPEG", quality=80, optimize=True)


def main() -> None:
    catalog = json.loads(CATALOG.read_text())
    DEST.mkdir(parents=True, exist_ok=True)
    write_fallback(DEST / "sky-fallback.jpg")
    missing = []
    for target in catalog["targets"]:
        dest = DEST / f"{target['id']}.jpg"
        try:
            dest.write_bytes(fetch_dss(target["ra"], target["dec"], target["sizeArcmin"]))
            print(f"wrote {dest.name} ({dest.stat().st_size} bytes)")
        except Exception as exc:  # noqa: BLE001
            missing.append(f"{target['id']}: {exc}")
            print(f"FAILED {target['id']}: {exc}")
    if missing:
        raise SystemExit("photo download failed:\n" + "\n".join(missing))


if __name__ == "__main__":
    main()
