"""Find a party target by name, catalog number, or typed coordinates.

``deep_sky.json.gz`` is the offline catalog. NGC and IC positions, sizes, constellations
and magnitudes come from OpenNGC (CC BY-SA 4.0). Sharpless, Barnard, LDN, LBN, vdB,
Melotte, Collinder, Arp, Hickson, Abell and the objects OpenNGC does not list come from
CDS/SIMBAD (ODbL 1.0), including the Nov 21 2026 snapshot. Common names in
``catalog.BRIGHT_OBJECTS`` win where both exist. Works fully offline. See ``CATALOG.md``.

Search ignores spaces, case, hyphens and apostrophes, so IC 1396, IC1396, ic-1396 and
"Elephant's Trunk" all resolve. A missing preview is the client's placeholder; this
module never invents an image.
"""

from __future__ import annotations

import gzip
import json
import math
import re
from functools import lru_cache
from pathlib import Path

from .catalog import BRIGHT_OBJECTS
from .target_match import angular_separation_deg

DATA = Path(__file__).with_name("deep_sky.json.gz")
CREDIT = (
    "NGC and IC: OpenNGC (CC BY-SA 4.0), https://github.com/mattiaverga/OpenNGC. "
    "Sharpless, Barnard, LDN, LBN, vdB, Melotte, Collinder, Arp, Hickson, Abell and named aliases: "
    "CDS/SIMBAD (ODbL 1.0). This research has made use of the SIMBAD database, operated at CDS, "
    "Strasbourg, France (Wenger et al. 2000, A&AS 143, 9)."
)
_FRIENDLY = {
    (row[0].replace("M", "M ", 1) if re.match(r"^M\d", row[0]) else row[0]): row[1]
    for row in BRIGHT_OBJECTS
}
_ID = re.compile(
    r"^\s*(messier|caldwell|sharpless|melotte|collinder|hickson|barnard|abell|"
    r"ngc|ic|sh\s*2|sh2|ldn|lbn|vdb|mel|cr|hcg|arp|m|c|b)\s*[-_ ]?\s*0*(\d{1,5})\s*([a-z]?)\s*$",
    re.I,
)
_EMBEDDED = re.compile(
    r"(?<![a-z0-9])(sharpless|sh\s*2|caldwell|barnard|messier|melotte|collinder|hickson|abell|"
    r"ngc|ic|ldn|lbn|vdb|mel|hcg|arp|m|c|b)\s*[-_]?\s*0*(\d{1,4})(?!\d)",
    re.I,
)
_CANON = {
    "messier": "m", "m": "m", "caldwell": "c", "c": "c", "sharpless": "sh2", "sh2": "sh2", "sh": "sh2",
    "barnard": "b", "b": "b", "abell": "abell", "melotte": "melotte", "mel": "mel",
    "collinder": "collinder", "cr": "cr", "hickson": "hcg", "hcg": "hcg", "ngc": "ngc", "ic": "ic",
    "ldn": "ldn", "lbn": "lbn", "vdb": "vdb", "arp": "arp",
}
_SEXA = re.compile(r"[hdms:°'\"]", re.I)
_CAT_RANK = {"M": 0, "NGC": 1, "IC": 2, "C": 3, "Caldwell": 3, "Sh2": 4, "Barnard": 5, "B": 5}


def _compact(text: str) -> str:
    """Letters and digits only, so spaces, hyphens and apostrophes do not matter."""
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _canon_id(prefix: str, number: str, letter: str = "") -> str:
    return f"{_CANON[prefix.lower()]}{int(number)}{(letter or '').lower()}"


def _from_tuple(row: list) -> dict:
    ids, names, ra, dec, otype, size = row
    return {
        "ids": list(ids), "names": list(names or []), "ra": ra, "dec": dec, "type": otype,
        "constellation": None, "major_arcmin": size, "minor_arcmin": None, "magnitude": None,
    }


@lru_cache(maxsize=1)
def _index() -> dict:
    try:
        payload = json.loads(gzip.open(DATA, "rt").read())
        raw = payload["rows"]
    except Exception:
        raw = []
    rows: list[dict] = []
    for item in raw:
        row = _from_tuple(item) if isinstance(item, list) else dict(item)
        ids = [re.sub(r"\s+", " ", str(i)).strip() for i in row.get("ids") or [] if str(i).strip()]
        names = [re.sub(r"\s+", " ", str(n)).strip() for n in row.get("names") or [] if str(n).strip()]
        common = next((_FRIENDLY[i] for i in ids if i in _FRIENDLY), None)
        if common is None:
            plain = [n for n in names if not _ID.match(n) and not re.match(r"^(AFGL|LBN|LDN|MWSC|DG|Ced)\b", n)]
            plain.sort(key=lambda n: (not re.search(r"Nebula|Galaxy|Cluster|Pleiades", n), len(n)))
            common = plain[0] if plain else (names[0] if names else None)
        row.update(ids=ids or ["object"], names=names, common=common)
        row["_ids"] = [_compact(i) for i in row["ids"]]
        row["_names"] = [_compact(n) for n in names + ([common] if common else [])]
        rows.append(row)
    # Hand-listed bright objects the snapshot does not carry.
    seen = {i for row in rows for i in row["_ids"]}
    for cat, common, ra, dec in BRIGHT_OBJECTS:
        key = cat.replace("M", "M ", 1) if re.match(r"^M\d", cat) else cat
        if _compact(key) in seen or _compact(cat) in seen:
            continue
        row = {
            "ids": [key], "names": [common], "common": common, "ra": ra, "dec": dec, "type": None,
            "constellation": None, "major_arcmin": None, "minor_arcmin": None, "magnitude": None,
            "_ids": [_compact(key)], "_names": [_compact(common)],
        }
        rows.append(row)
    by_id: dict[str, list[int]] = {}
    buckets: dict[str, list[int]] = {}
    for index, row in enumerate(rows):
        for ident in row["_ids"]:
            by_id.setdefault(ident, []).append(index)
            if len(ident) >= 2:
                buckets.setdefault(ident[:2], []).append(index)
        for name in row["_names"]:
            if len(name) >= 2:
                buckets.setdefault(name[:2], []).append(index)
    return {"rows": rows, "by_id": by_id, "buckets": {k: list(dict.fromkeys(v)) for k, v in buckets.items()}}


def _rows() -> list[dict]:
    return _index()["rows"]


def _card(row: dict) -> dict:
    designation = row["ids"][0]
    label = designation.replace("M ", "M", 1) if designation.startswith("M ") else designation
    aliases = []
    for item in row["ids"][1:] + row["names"]:
        shown = item.replace("M ", "M", 1) if str(item).startswith("M ") else item
        if shown and shown != label and shown != row.get("common") and shown not in aliases:
            aliases.append(shown)
    major = row.get("major_arcmin")
    return {
        "name": f"{label} · {row['common']}" if row.get("common") else label,
        "designation": label,
        "aliases": aliases[:12],
        "common_name": row.get("common"),
        "ra": row["ra"],
        "dec": row["dec"],
        "type": row.get("type"),
        "constellation": row.get("constellation"),
        "magnitude": row.get("magnitude"),
        "major_arcmin": major,
        "minor_arcmin": row.get("minor_arcmin"),
        "size_arcmin": major,
        "source": "catalog",
    }


def parse_coordinates(text: str) -> tuple[float, float] | None:
    """'83.82 -5.39', '83.82, -5.39', '05h35m17s -05d23m28s' or '05:35:17 -05:23:28' → (ra_deg, dec_deg)."""
    s = text.strip()
    parts = [p for p in re.split(r"[,\s]+", s) if p]
    try:
        if len(parts) == 2 and not _SEXA.search(s):
            ra, dec = float(parts[0]), float(parts[1])
        else:
            toks = re.findall(r"[-+]?\d+(?:\.\d+)?", s)
            if len(toks) != 6:
                return None
            nums = [abs(float(x)) for x in toks]
            ra = 15.0 * (nums[0] + nums[1] / 60 + nums[2] / 3600)
            dec = nums[3] + nums[4] / 60 + nums[5] / 3600
            dec = -dec if toks[3].startswith("-") else dec
    except ValueError:
        return None
    if not (0 <= ra < 360 and -90 <= dec <= 90):
        return None
    return ra, dec


def _order(item: tuple[int, int, dict]) -> tuple:
    score, tie, row = item
    first = row["ids"][0]
    head = first.split()[0]
    cat = _CAT_RANK.get(head, 6)
    num = int(re.sub(r"\D", "", first.split()[-1]) or 0)
    return (score, tie, cat, num, first)


def _add(scored: list, seen: set, score: int, row: dict) -> None:
    key = id(row)
    if key in seen:
        return
    seen.add(key)
    scored.append((score, 0 if row.get("common") else 1, row))


def search(query: str, limit: int = 20) -> list[dict]:
    q = (query or "").strip()
    if not q:
        return []
    coords = parse_coordinates(q)
    if coords and not _ID.match(q):
        from .naming import resolve_name

        name, source = resolve_name(coords[0], coords[1], simbad=False)
        return [{"name": name if source == "bundled catalog" else f"RA {coords[0]:.3f} Dec {coords[1]:+.3f}",
                 "designation": None, "aliases": [], "common_name": None, "ra": coords[0], "dec": coords[1],
                 "type": None, "constellation": None, "magnitude": None, "major_arcmin": None,
                 "minor_arcmin": None, "size_arcmin": None, "source": "coordinates"}]
    index = _index()
    rows = index["rows"]
    by_id = index["by_id"]
    cap = max(1, min(limit, 50))
    scored: list[tuple[int, int, dict]] = []
    seen: set[int] = set()
    parsed = _ID.match(q)
    if parsed:
        want = _canon_id(parsed.group(1), parsed.group(2), parsed.group(3))
        for index_ in by_id.get(want, []):
            _add(scored, seen, 0, rows[index_])
        # "NGC 70" also offers NGC 700… while the number is still short.
        if len(scored) < cap:
            prefix_hits = []
            for ident, indexes in by_id.items():
                if ident.startswith(want) and ident != want:
                    prefix_hits.append((len(ident), indexes[0]))
            prefix_hits.sort()
            for _, index_ in prefix_hits[:cap]:
                _add(scored, seen, 4, rows[index_])
    key = _compact(q)
    if len(key) >= 2:
        pool = index["buckets"].get(key[:2], [])
        for index_ in pool:
            row = rows[index_]
            if id(row) in seen and parsed:
                continue
            best = None
            for ident in row["_ids"]:
                if ident == key:
                    best = 0
                    break
                if ident.startswith(key):
                    best = 4 if best is None else min(best, 4)
            for name in row["_names"]:
                if name == key:
                    best = 0
                    break
                if name.startswith(key):
                    best = 1 if best is None else min(best, 1)
                elif len(key) >= 4 and key in name:
                    best = 3 if best is None else min(best, 3)
            if best is not None:
                _add(scored, seen, best, row)
    scored.sort(key=_order)
    return [_card(row) for _, _, row in scored[:cap]]


def resolve(query: str) -> dict | None:
    """The single best match for a name, or None."""
    found = search(query, limit=1)
    return found[0] if found else None


def nearest(ra: float, dec: float, radius_deg: float = 0.5) -> dict | None:
    """The closest catalog object within ``radius_deg``, or None."""
    best = None
    best_distance = radius_deg
    for row in _rows():
        if row.get("ra") is None or row.get("dec") is None:
            continue
        distance = angular_separation_deg(ra, dec, row["ra"], row["dec"])
        if distance < best_distance:
            best = row
            best_distance = distance
    return _card(best) if best else None


def guess_from_text(*texts: str | None) -> dict | None:
    """A FITS OBJECT header, ASIAIR plan name or folder name → a catalog object, if one is named in it."""
    for text in texts:
        if not text:
            continue
        t = str(text).strip()
        hit = search(t, limit=1) if len(t) <= 40 else []
        if hit and hit[0]["source"] == "catalog" and (
            _ID.match(t) or _compact(t) in (_compact(x) for x in [hit[0]["common_name"] or ""])
        ):
            return hit[0]
        for match in _EMBEDDED.finditer(t):
            card = resolve(f"{match.group(1)} {match.group(2)}")
            if card:
                return card
        if hit and hit[0]["source"] == "catalog":
            return hit[0]
    return None


def clear_cache() -> None:
    """Tests rebuild nothing; this exists so a long process can drop the index."""
    _index.cache_clear()
