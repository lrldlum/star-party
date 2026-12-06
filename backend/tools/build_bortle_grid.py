"""Write the bundled place list the Bortle estimate reads.

    python tools/build_bortle_grid.py /path/to/ne_50m_populated_places_simple.geojson

Natural Earth is public domain. The output is latitude, longitude and pop_max
only. Runtime never downloads it. Prints a few sites so a rebuild can be checked
against app.bortle.sqm_from_cities.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.bortle import bortle_from_sqm, sqm_from_cities

OUT = Path(__file__).resolve().parents[1] / "app" / "bortle_places.json"

SAMPLES = (
    ("New York", 40.75, -73.98),
    ("London", 51.51, -0.13),
    ("Tokyo", 35.69, 139.75),
    ("mid-Pacific", 0.0, -150.0),
    ("Sahara", 23.0, 12.0),
    ("Mauna Kea", 19.82, -155.47),
)


def cities_from_geojson(path: Path) -> list[list[float]]:
    raw = json.loads(path.read_text())
    out = []
    for feature in raw["features"]:
        props = feature["properties"]
        pop = props.get("pop_max") or 0
        lat = props.get("latitude")
        lon = props.get("longitude")
        if lat is None or lon is None:
            coords = (feature.get("geometry") or {}).get("coordinates") or [None, None]
            lon, lat = coords[0], coords[1]
        if not pop or lat is None or lon is None or float(pop) < 1000:
            continue
        out.append([round(float(lat), 4), round(float(lon), 4), int(pop)])
    out.sort(key=lambda row: (-row[2], row[0], row[1]))
    return out


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: build_bortle_grid.py places.geojson")
    cities = cities_from_geojson(Path(sys.argv[1]))
    print(f"{len(cities)} places")
    rows = [(lat, lon, pop) for lat, lon, pop in cities]
    for name, lat, lon in SAMPLES:
        sqm = sqm_from_cities(lat, lon, rows)
        print(f"  {name:16} {sqm:5.2f}  Bortle {bortle_from_sqm(sqm)}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(cities, separators=(",", ":")))
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
