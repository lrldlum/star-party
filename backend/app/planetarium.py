"""Planetarium positions, catalog search, and coarse-site privacy.

Observer coordinates are reduced to the same half-degree cells discovery
already uses. Public payloads never carry the saved latitude or longitude.
Spherical astronomy here is independent of the stacking engine.
"""

from __future__ import annotations

import gzip
import json
import math
import os
import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import numpy as np
from astropy.coordinates import SkyCoord
from astropy.time import Time
import astropy.units as u

from .engine.sky import CATALOG_CREDIT, pretty_name

PIPELINE = Path(__file__).resolve().parent / "pipeline"
DEEP_SKY = PIPELINE / "deep_sky.json.gz"
BSC = Path(__file__).resolve().parent / "engine" / "bsc5_v65.json.gz"
SIDEREAL_DAY_S = 86164.0905
# Geometric horizon. Refraction of 34 arcmin is optional via horizon_deg.
GEOMETRIC_HORIZON_DEG = 0.0
STAR_HORIZON_DEG = -0.5667

# Familiar names for the brightest stars. The catalogue itself stores Bayer names.
PROPER_NAMES = {
    "sirius": "9Alp CMa", "canopus": "Alp Car", "arcturus": "16Alp Boo", "vega": "3Alp Lyr",
    "capella": "13Alp Aur", "rigel": "19Bet Ori", "procyon": "10Alp CMi", "betelgeuse": "58Alp Ori",
    "altair": "53Alp Aql", "aldebaran": "87Alp Tau", "spica": "67Alp Vir", "antares": "21Alp Sco",
    "pollux": "78Bet Gem", "fomalhaut": "24Alp PsA", "deneb": "50Alp Cyg", "regulus": "32Alp Leo",
    "castor": "66Alp Gem", "polaris": "1Alp UMi", "bellatrix": "24Gam Ori", "mizar": "79Zet UMa",
}

# Stick figures as catalogue name pairs. Missing names are skipped, never invented.
CONSTELLATION_LINES: dict[str, list[tuple[str, str]]] = {
    "Orion": [
        ("58Alp Ori", "50Zet Ori"), ("24Gam Ori", "34Del Ori"), ("34Del Ori", "46Eps Ori"),
        ("46Eps Ori", "50Zet Ori"), ("58Alp Ori", "53Kap Ori"), ("24Gam Ori", "19Bet Ori"),
        ("46Eps Ori", "44Iot Ori"),
    ],
    "Ursa Major": [
        ("50Alp UMa", "48Bet UMa"), ("48Bet UMa", "64Gam UMa"), ("64Gam UMa", "69Del UMa"),
        ("69Del UMa", "50Alp UMa"), ("69Del UMa", "77Eps UMa"), ("77Eps UMa", "79Zet UMa"),
        ("79Zet UMa", "85Eta UMa"),
    ],
    "Cassiopeia": [("45Eps Cas", "37Del Cas"), ("37Del Cas", "27Gam Cas"), ("27Gam Cas", "18Alp Cas"), ("18Alp Cas", "11Bet Cas")],
    "Cygnus": [("50Alp Cyg", "37Gam Cyg"), ("37Gam Cyg", "53Eps Cyg"), ("18Del Cyg", "37Gam Cyg")],
    "Scorpius": [("21Alp Sco", "26Eps Sco"), ("21Alp Sco", "35Lam Sco"), ("35Lam Sco", "The Sco"), ("7Del Sco", "8Bet1Sco")],
    "Leo": [("32Alp Leo", "68Del Leo"), ("68Del Leo", "41Gam1Leo"), ("32Alp Leo", "94Bet Leo")],
    "Gemini": [("66Alp Gem", "78Bet Gem"), ("78Bet Gem", "24Gam Gem")],
    "Taurus": [("87Alp Tau", "112Bet Tau")],
    "Canis Major": [("9Alp CMa", "2Bet CMa"), ("9Alp CMa", "21Eps CMa"), ("21Eps CMa", "25Del CMa")],
    "Crux": [("Alp1Cru", "Gam Cru"), ("Bet Cru", "Alp2Cru")],
    "Ursa Minor": [("1Alp UMi", "7Bet UMi"), ("7Bet UMi", "13Gam UMi")],
    "Perseus": [("33Alp Per", "26Bet Per"), ("26Bet Per", "45Eps Per")],
    "Andromeda": [("21Alp And", "43Bet And"), ("43Bet And", "57Gam1And")],
    "Pegasus": [("54Alp Peg", "53Bet Peg"), ("53Bet Peg", "8Eps Peg")],
    "Auriga": [("13Alp Aur", "34Bet Aur")],
    "Boötes": [("16Alp Boo", "8Eta Boo"), ("16Alp Boo", "36Eps Boo")],
    "Carina": [("Alp Car", "Bet Car"), ("Bet Car", "Eps Car")],
    "Centaurus": [("Alp1Cen", "Bet Cen"), ("Bet Cen", "Alp2Cen")],
    "Grus": [("Alp Gru", "Bet Gru")],
    "Aquila": [("53Alp Aql", "50Gam Aql")],
}


def _norm360(angle: float) -> float:
    return angle % 360.0


def _clamp(value: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return min(hi, max(lo, value))


def julian_day(when: datetime) -> float:
    """Julian Date (UTC). 2000-01-01 12:00 UTC is 2451545.0."""
    when = when.astimezone(timezone.utc)
    year, month = when.year, when.month
    day = when.day + (when.hour + (when.minute + (when.second + when.microsecond / 1e6) / 60) / 60) / 24
    if month <= 2:
        year -= 1
        month += 12
    century = year // 100
    gregorian = 2 - century + century // 4
    return math.floor(365.25 * (year + 4716)) + math.floor(30.6001 * (month + 1)) + day + gregorian - 1524.5


def gmst_deg(when: datetime) -> float:
    """Greenwich mean sidereal time in degrees (Meeus)."""
    jd = julian_day(when)
    century = (jd - 2451545.0) / 36525.0
    gst = (
        280.46061837
        + 360.98564736629 * (jd - 2451545.0)
        + 0.000387933 * century * century
        - century * century * century / 38710000.0
    )
    return _norm360(gst)


def lst_deg(when: datetime, lon_deg: float) -> float:
    return _norm360(gmst_deg(when) + lon_deg)


def hour_angle_deg(ra_deg: float, when: datetime, lon_deg: float) -> float:
    """Hour angle, degrees, positive west, in −180..180."""
    ha = (lst_deg(when, lon_deg) - ra_deg + 180.0) % 360.0 - 180.0
    return ha


def altaz(ra_deg: float, dec_deg: float, lat_deg: float, lon_deg: float, when: datetime) -> dict:
    """Horizontal coordinates. Azimuth is from north through east."""
    ha = hour_angle_deg(ra_deg, when, lon_deg)
    alt, az = altaz_from_ha(ha, dec_deg, lat_deg)
    return {"altitude_deg": alt, "azimuth_deg": az, "hour_angle_deg": ha}


def altaz_from_ha(ha_deg: float, dec_deg: float, lat_deg: float) -> tuple[float, float]:
    ha, dec, lat = map(math.radians, (ha_deg, dec_deg, lat_deg))
    sin_alt = math.sin(lat) * math.sin(dec) + math.cos(lat) * math.cos(dec) * math.cos(ha)
    alt = math.asin(_clamp(sin_alt))
    cos_alt = math.cos(alt)
    if abs(cos_alt) < 1e-12:
        return math.degrees(alt), 0.0
    sin_az = -math.sin(ha) * math.cos(dec) / cos_alt
    cos_az = (math.sin(dec) - math.sin(alt) * math.sin(lat)) / (cos_alt * math.cos(lat))
    az = math.degrees(math.atan2(sin_az, cos_az)) % 360.0
    return math.degrees(alt), az


def rise_transit_set(
    ra_deg: float, dec_deg: float, lat_deg: float, lon_deg: float, when: datetime,
    horizon_deg: float = GEOMETRIC_HORIZON_DEG,
) -> dict:
    """Next rise, transit and set at or after ``when``. Times are UTC.

    A circumpolar object has no rise or set. Altitude at the reported rise or
    set matches ``horizon_deg`` by construction of the hour-angle formula.
    """
    when = when.astimezone(timezone.utc)
    now = altaz(ra_deg, dec_deg, lat_deg, lon_deg, when)
    ha_now = (lst_deg(when, lon_deg) - ra_deg) % 360.0
    cos_h = _cos_hour_angle(lat_deg, dec_deg, horizon_deg)
    transit = _event_time(when, ha_now, 0.0)
    if cos_h is None or cos_h < -1.0 or cos_h > 1.0:
        always = _always_above(lat_deg, dec_deg, horizon_deg) if cos_h is None else cos_h < -1.0
        return {
            "altitude_deg": now["altitude_deg"],
            "azimuth_deg": now["azimuth_deg"],
            "rise": None,
            "transit": _iso(transit),
            "set": None,
            "circumpolar": "always" if always else "never",
            "horizon_deg": horizon_deg,
        }
    h0 = math.degrees(math.acos(_clamp(cos_h)))
    return {
        "altitude_deg": now["altitude_deg"],
        "azimuth_deg": now["azimuth_deg"],
        "rise": _iso(_event_time(when, ha_now, (360.0 - h0) % 360.0)),
        "transit": _iso(transit),
        "set": _iso(_event_time(when, ha_now, h0)),
        "circumpolar": None,
        "horizon_deg": horizon_deg,
    }


def _cos_hour_angle(lat_deg: float, dec_deg: float, horizon_deg: float) -> float | None:
    lat, dec, horizon = map(math.radians, (lat_deg, dec_deg, horizon_deg))
    denom = math.cos(lat) * math.cos(dec)
    if abs(denom) < 1e-12:
        return None
    return (math.sin(horizon) - math.sin(lat) * math.sin(dec)) / denom


def _always_above(lat_deg: float, dec_deg: float, horizon_deg: float) -> bool:
    value = _cos_hour_angle(lat_deg, dec_deg, horizon_deg)
    if value is None:
        return abs(dec_deg - lat_deg) < 90
    return value < -1.0


def _event_time(when: datetime, ha_now: float, ha_target: float) -> datetime:
    delta = (ha_target - ha_now) % 360.0
    return when + timedelta(seconds=delta / 360.0 * SIDEREAL_DAY_S)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def twilight(sun_altitude_deg: float) -> str:
    if sun_altitude_deg >= 0:
        return "day"
    if sun_altitude_deg >= -6:
        return "civil"
    if sun_altitude_deg >= -12:
        return "nautical"
    if sun_altitude_deg >= -18:
        return "astronomical"
    return "night"


def coarse_site(lat: float | None, lon: float | None) -> dict:
    """Half-degree cell. Exact saved coordinates are not copied into the result."""
    if lat is None or lon is None:
        return {"available": False, "coarse": True}
    try:
        lat_f, lon_f = float(lat), float(lon)
    except (TypeError, ValueError):
        return {"available": False, "coarse": True}
    if not math.isfinite(lat_f) or not math.isfinite(lon_f):
        return {"available": False, "coarse": True}
    if not -90 <= lat_f <= 90 or not -180 <= lon_f <= 180:
        return {"available": False, "coarse": True}
    cell_lat = round(lat_f * 2) / 2
    cell_lon = round(lon_f * 2) / 2
    cell_lat = max(-90.0, min(90.0, cell_lat))
    cell_lon = ((cell_lon + 180.0) % 360.0) - 180.0
    return {"available": True, "coarse": True, "latitude": cell_lat, "longitude": cell_lon}


def _aware(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


@lru_cache(maxsize=8)
def _body_tracks(stamp: str) -> dict:
    """Equatorial positions from 12 h before the hour through 12 h after. No site."""
    start = datetime.fromisoformat(stamp)
    moments = [start + timedelta(hours=i) for i in range(-12, 13)]
    times = Time(moments)
    from astropy.coordinates import get_body, get_sun

    sun = get_sun(times)
    packed = {"sun": _equatorial(sun)}
    moon = get_body("moon", times)
    packed["moon"] = _equatorial(moon)
    elong = sun.separation(moon)
    packed["moon_illum"] = [round(float(v), 4) for v in (1.0 - np.cos(elong.rad)) / 2.0]
    for name in ("mercury", "venus", "mars", "jupiter", "saturn", "uranus", "neptune"):
        packed[name] = _equatorial(get_body(name, times))
    packed["at"] = [_iso(m) for m in moments]
    return packed


def _equatorial(coord) -> list[list[float]]:
    return [[round(float(ra), 5), round(float(dec), 5)] for ra, dec in zip(coord.ra.deg, coord.dec.deg)]


def body_track(when: datetime) -> dict:
    hour = _aware(when).replace(minute=0, second=0, microsecond=0)
    return _body_tracks(hour.isoformat())


def bodies_at(when: datetime, lat: float, lon: float) -> list[dict]:
    track = body_track(when)
    moments = [datetime.fromisoformat(item) for item in track["at"]]
    target = _aware(when)
    index = min(range(len(moments)), key=lambda i: abs((moments[i] - target).total_seconds()))
    out = []
    for name in ("sun", "moon", "mercury", "venus", "mars", "jupiter", "saturn", "uranus", "neptune"):
        ra, dec = track[name][index]
        horizontal = altaz(ra, dec, lat, lon, when)
        row = {
            "name": name, "ra": ra, "dec": dec,
            "altitude_deg": round(horizontal["altitude_deg"], 4),
            "azimuth_deg": round(horizontal["azimuth_deg"], 4),
            "type": "moon" if name == "moon" else "star" if name == "sun" else "planet",
        }
        if name == "moon":
            row["illumination"] = track.get("moon_illum", [None])[index]
        out.append(row)
    return out


def chart(lat: float | None, lon: float | None, when: datetime) -> dict:
    """Sky for the coarse cell. The caller's exact coordinates are not returned."""
    site = coarse_site(lat, lon)
    when = _aware(when)
    payload = {
        "at": _iso(when),
        "site": {k: site[k] for k in ("available", "coarse") if k in site},
        "twilight": None,
        "bodies": [],
        "credit": CATALOG_CREDIT,
    }
    if site["available"]:
        # The cell center is what the planetarium may use. It is not the saved point.
        payload["site"]["latitude"] = site["latitude"]
        payload["site"]["longitude"] = site["longitude"]
        rows = bodies_at(when, site["latitude"], site["longitude"])
        sun = next(row for row in rows if row["name"] == "sun")
        payload["twilight"] = twilight(sun["altitude_deg"])
        payload["bodies"] = rows
        track = body_track(when)
        payload["track"] = {
            "at": track["at"],
            "bodies": {name: track[name] for name in (
                "sun", "moon", "mercury", "venus", "mars", "jupiter", "saturn", "uranus", "neptune",
            )},
        }
    return payload


@lru_cache(maxsize=1)
def _bsc_rows() -> list:
    with gzip.open(BSC, "rt") as handle:
        return json.load(handle)["stars"]


@lru_cache(maxsize=1)
def _star_index() -> dict[str, dict]:
    index = {}
    for row in _bsc_rows():
        ra, dec, mag = row[0], row[1], row[2]
        raw = row[3] if len(row) > 3 else ""
        card = {"ra": ra, "dec": dec, "magnitude": mag, "name": pretty_name(raw) if raw else "", "raw": raw}
        for key in {raw, raw.replace(" ", ""), pretty_name(raw) if raw else ""}:
            if key:
                index[key.casefold()] = card
    return index


def stars(max_mag: float = 6.5, limit: int = 9000) -> list[dict]:
    out = []
    for row in _bsc_rows():
        if row[2] > max_mag:
            continue
        item = {"ra": row[0], "dec": row[1], "magnitude": row[2]}
        if len(row) > 3 and row[2] <= 4.5 and pretty_name(row[3]):
            item["name"] = pretty_name(row[3])
        out.append(item)
        if len(out) >= limit:
            break
    return out


def _catalog_record(ids, names, ra, dec, otype, size) -> dict | None:
    try:
        ra_f, dec_f = float(ra), float(dec)
    except (TypeError, ValueError):
        return None
    if not (0 <= ra_f < 360 and -90 <= dec_f <= 90):
        return None
    return {
        "ids": [str(i) for i in ids] if isinstance(ids, list) else ([str(ids)] if ids else []),
        "names": [str(n) for n in names] if isinstance(names, list) else [],
        "ra": ra_f, "dec": dec_f, "type": str(otype or "object"),
        "size_arcmin": float(size) if isinstance(size, (int, float)) else None,
    }


def _load_rows(path: Path) -> list[dict]:
    """List rows from the planetarium snapshot, or dict rows from the offline catalog."""
    try:
        raw = json.loads(gzip.open(path, "rt").read())
    except (OSError, ValueError, json.JSONDecodeError):
        return []
    rows = raw.get("rows") if isinstance(raw, dict) else raw
    out = []
    if not isinstance(rows, list):
        return out
    for row in rows:
        if isinstance(row, dict):
            size = row.get("size_arcmin")
            if size is None:
                size = row.get("major_arcmin")
            parsed = _catalog_record(row.get("ids"), row.get("names"), row.get("ra"), row.get("dec"), row.get("type"), size)
        elif isinstance(row, (list, tuple)) and len(row) >= 6:
            parsed = _catalog_record(*row[:6])
        else:
            parsed = None
        if parsed:
            out.append(parsed)
    return out


def extra_catalog_paths() -> list[Path]:
    """Expanded catalogs, including one dropped by codex/target-catalog when that file is present."""
    found: list[Path] = []
    env = os.environ.get("STARPARTY_DSO_CATALOG", "").strip()
    if env:
        found.append(Path(env))
    for name in ("target_catalog.json.gz", "expanded_catalog.json.gz"):
        found.append(PIPELINE / name)
    folder = PIPELINE / "catalogs"
    if folder.is_dir():
        found.extend(sorted(folder.glob("*.json.gz")))
    unique = []
    seen = set()
    for path in found:
        key = str(path.resolve()) if path.exists() else str(path)
        if key in seen or path.name == "deep_sky.json.gz" or not path.is_file():
            continue
        seen.add(key)
        unique.append(path)
    return unique


class ObjectCatalog:
    """Deep-sky records from the bundled snapshot plus any expanded file that is present."""

    def __init__(self, paths: list[Path] | None = None):
        self.paths = list(paths) if paths is not None else extra_catalog_paths()

    def records(self) -> list[dict]:
        rows = _load_rows(DEEP_SKY)
        seen = {(round(row["ra"], 4), round(row["dec"], 4), row["ids"][0] if row["ids"] else "") for row in rows}
        for path in self.paths:
            for row in _load_rows(path):
                key = (round(row["ra"], 4), round(row["dec"], 4), row["ids"][0] if row["ids"] else "")
                if key in seen:
                    continue
                seen.add(key)
                row["expanded"] = True
                rows.append(row)
        return rows


def _card_from_target(row: dict) -> dict:
    return {
        "name": row.get("name") or row.get("designation") or "Object",
        "designation": row.get("designation"),
        "type": row.get("type") or "object",
        "magnitude": None,
        "size_arcmin": row.get("size_arcmin"),
        "ra": row.get("ra"),
        "dec": row.get("dec"),
        "kind": "deep",
    }


def _score_text(query: str, row: dict) -> int | None:
    key = re.sub(r"[^a-z0-9]+", " ", query.lower()).strip()
    compact = key.replace(" ", "")
    labels = [*(row.get("ids") or []), *(row.get("names") or [])]
    best = None
    for label in labels:
        norm = re.sub(r"[^a-z0-9]+", " ", label.lower()).strip()
        flat = norm.replace(" ", "")
        if norm == key or flat == compact:
            best = 0
        elif norm.startswith(key) or flat.startswith(compact):
            best = 1 if best is None else min(best, 1)
        elif key and key in norm:
            best = 3 if best is None else min(best, 3)
    return best


def search(query: str, limit: int = 20, catalog: ObjectCatalog | None = None) -> list[dict]:
    """Name or catalog id across stars and deep-sky objects. No observer location."""
    text = (query or "").strip()
    if not text:
        return []
    limit = max(1, min(int(limit), 50))
    from .pipeline import targets

    found: list[tuple[int, dict]] = []
    for row in targets.search(text, limit=limit):
        if row.get("source") == "coordinates":
            found.append((0, {
                "name": row["name"], "designation": None, "type": "position", "magnitude": None,
                "size_arcmin": None, "ra": row["ra"], "dec": row["dec"], "kind": "position",
            }))
        else:
            found.append((0, _card_from_target(row)))
    catalog = catalog or ObjectCatalog()
    for row in catalog.records() if catalog.paths else []:
        if not row.get("expanded"):
            continue
        score = _score_text(text, row)
        if score is None:
            continue
        label = row["ids"][0] if row["ids"] else "Object"
        found.append((score + 1, {
            "name": label, "designation": label, "type": row["type"], "magnitude": None,
            "size_arcmin": row["size_arcmin"], "ra": row["ra"], "dec": row["dec"], "kind": "deep",
        }))
    proper = PROPER_NAMES.get(re.sub(r"[^a-z]", "", text.lower()))
    index = _star_index()
    star_keys = []
    if proper and proper.casefold() in index:
        star_keys.append(proper.casefold())
    folded = text.casefold()
    if folded in index:
        star_keys.append(folded)
    for key, card in index.items():
        if folded and (folded in key or folded in card["name"].casefold()):
            star_keys.append(key)
    seen_stars = set()
    for key in star_keys:
        card = index.get(key)
        if not card or card["raw"] in seen_stars:
            continue
        seen_stars.add(card["raw"])
        found.append((0 if proper and key == proper.casefold() else 2, {
            "name": card["name"] or card["raw"], "designation": card["raw"], "type": "star",
            "magnitude": card["magnitude"], "size_arcmin": None, "ra": card["ra"], "dec": card["dec"],
            "kind": "star",
        }))
        if len(seen_stars) >= limit:
            break
    found.sort(key=lambda item: (item[0], item[1].get("magnitude") if item[1].get("magnitude") is not None else 99))
    unique = []
    seen = set()
    for _, row in found:
        mark = (row["kind"], round(float(row["ra"]), 4), round(float(row["dec"]), 4), row["name"])
        if mark in seen:
            continue
        seen.add(mark)
        unique.append(row)
        if len(unique) >= limit:
            break
    return unique


def object_card(query: str, lat: float | None, lon: float | None, when: datetime) -> dict | None:
    rows = search(query, limit=1)
    if not rows:
        return None
    row = dict(rows[0])
    site = coarse_site(lat, lon)
    row["rise"] = row["transit"] = row["set"] = None
    row["altitude_deg"] = None
    row["circumpolar"] = None
    if site["available"] and row.get("ra") is not None:
        events = rise_transit_set(row["ra"], row["dec"], site["latitude"], site["longitude"], _aware(when))
        row["rise"] = events["rise"]
        row["transit"] = events["transit"]
        row["set"] = events["set"]
        row["altitude_deg"] = round(events["altitude_deg"], 4)
        row["circumpolar"] = events["circumpolar"]
    row["site_available"] = site["available"]
    return row


@lru_cache(maxsize=1)
def figures() -> dict:
    """Constellation lines, names, and a Milky Way band. No observer location."""
    index = _star_index()
    constellations = []
    for name, pairs in CONSTELLATION_LINES.items():
        if name.endswith(" extra"):
            continue
        lines = []
        points = []
        for left, right in pairs:
            a, b = index.get(left.casefold()), index.get(right.casefold())
            if not a or not b:
                continue
            lines.append([[a["ra"], a["dec"]], [b["ra"], b["dec"]]])
            points.append((a["ra"], a["dec"]))
            points.append((b["ra"], b["dec"]))
        if not lines:
            continue
        ras = [p[0] for p in points]
        decs = [p[1] for p in points]
        constellations.append({
            "name": name,
            "lines": lines,
            "label": [round(sum(ras) / len(ras), 4), round(sum(decs) / len(decs), 4)],
        })
    return {
        "constellations": constellations,
        "milky_way": milky_way(),
        "credit": CATALOG_CREDIT + " Deep-sky positions: CDS/SIMBAD (ODbL 1.0).",
    }


def milky_way() -> list[list[list[float]]]:
    """Galactic equator ± a few degrees, split where right ascension wraps."""
    north = []
    south = []
    for lon in range(0, 360, 3):
        width = 10 if min(lon, 360 - lon) < 40 or abs(lon - 180) > 140 else 5
        for bucket, lat in ((north, width), (south, -width)):
            coord = SkyCoord(l=lon * u.deg, b=lat * u.deg, frame="galactic").icrs
            bucket.append([round(float(coord.ra.deg) % 360.0, 4), round(float(coord.dec.deg), 4)])
    return _split_wrap(north) + _split_wrap(south)


def _split_wrap(points: list[list[float]]) -> list[list[list[float]]]:
    if not points:
        return []
    chunks: list[list[list[float]]] = [[points[0]]]
    for point in points[1:]:
        if abs(point[0] - chunks[-1][-1][0]) > 180:
            chunks.append([])
        chunks[-1].append(point)
    return [chunk for chunk in chunks if len(chunk) >= 2]


def deep_sky(min_arcmin: float = 10.0, limit: int = 800, catalog: ObjectCatalog | None = None) -> list[dict]:
    catalog = catalog or ObjectCatalog()
    rows = []
    for row in catalog.records():
        size = row.get("size_arcmin") or 0
        messier = any(str(i).startswith("M ") or str(i).startswith("M") for i in row["ids"][:1])
        if size < min_arcmin and not messier:
            continue
        rows.append({
            "name": row["ids"][0] if row["ids"] else "Object",
            "type": row["type"],
            "ra": row["ra"],
            "dec": row["dec"],
            "size_arcmin": row["size_arcmin"],
        })
    rows.sort(key=lambda item: -(item["size_arcmin"] or 0))
    return rows[: max(1, min(limit, 2000))]
