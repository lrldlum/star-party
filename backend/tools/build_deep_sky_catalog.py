#!/usr/bin/env python3
"""Build the offline deep-sky catalog (OpenNGC + SIMBAD extras + named aliases).

Run from the repo root:

    python backend/tools/build_deep_sky_catalog.py

NGC and IC come from OpenNGC (CC BY-SA 4.0). Objects OpenNGC does not list, and the
Sharpless, Barnard, LDN, LBN, vdB, Melotte, Collinder, Arp, Hickson and Abell lists,
come from CDS/SIMBAD (ODbL 1.0), including the previous bundled snapshot. See
``backend/app/pipeline/CATALOG.md``.
"""

from __future__ import annotations

import csv
import gzip
import json
import math
import re
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "backend" / "app" / "pipeline" / "deep_sky.json.gz"
OLD = OUT
NGC_URL = "https://raw.githubusercontent.com/mattiaverga/OpenNGC/master/database_files/NGC.csv"
TAP = "https://simbad.harvard.edu/simbad/sim-tap/sync"
CACHE = Path("/tmp/catalogs")

# Friendly names and cross-ids amateurs actually type. Catalog ids are merged onto
# the named object when they sit on the same field; common names are always attached.
ALIASES: dict[str, list[str]] = {
    "IC 1396": ["Sh2-131", "Elephant's Trunk"],
    "IC 1396A": ["Elephant's Trunk", "Elephant Trunk Nebula"],
    "IC 1805": ["Heart Nebula", "Heart", "Sh2-190"],
    "IC 1848": ["Soul Nebula", "Soul", "Sh2-199"],
    "IC 5070": ["Pelican Nebula", "Pelican"],
    "NGC 7380": ["Wizard Nebula", "Wizard", "Sh2-142"],
    "NGC 2237": ["Rosette Nebula", "Rosette", "Sh2-275"],
    "NGC 2244": ["Rosette Cluster"],
    "NGC 7000": ["North America Nebula", "Caldwell 20", "C 20"],
    "IC 434": ["Horsehead Nebula", "Horsehead", "Barnard 33", "B 33"],
    "NGC 1499": ["California Nebula"],
    "NGC 281": ["Pacman Nebula", "Pacman"],
    "NGC 2264": ["Cone Nebula", "Christmas Tree Cluster"],
    "NGC 2024": ["Flame Nebula", "Flame"],
    "NGC 7635": ["Bubble Nebula", "Caldwell 11"],
    "NGC 7293": ["Helix Nebula"],
    "NGC 6992": ["Eastern Veil", "Network Nebula", "Veil Nebula"],
    "NGC 6960": ["Western Veil", "Witch's Broom", "Veil Nebula"],
    "NGC 1976": ["Orion Nebula", "Great Orion Nebula"],
    "M 31": ["Andromeda Galaxy", "Andromeda"],
    "M 45": ["Pleiades", "Seven Sisters", "Melotte 22", "Mel 22"],
    "M 8": ["Lagoon Nebula"],
    "M 16": ["Eagle Nebula", "Pillars of Creation"],
    "M 17": ["Omega Nebula", "Swan Nebula"],
    "M 20": ["Trifid Nebula"],
    "M 27": ["Dumbbell Nebula"],
    "M 57": ["Ring Nebula"],
    "M 1": ["Crab Nebula"],
    "M 51": ["Whirlpool Galaxy"],
    "M 101": ["Pinwheel Galaxy"],
    "M 104": ["Sombrero Galaxy"],
    "M 13": ["Hercules Globular"],
    "M 81": ["Bode's Galaxy"],
    "M 82": ["Cigar Galaxy"],
    "NGC 7023": ["Iris Nebula"],
    "IC 405": ["Flaming Star Nebula"],
    "IC 410": ["Tadpole Nebula", "Tadpoles"],
    "NGC 2359": ["Thor's Helmet"],
    "NGC 6888": ["Crescent Nebula"],
    "NGC 6302": ["Butterfly Nebula"],
    "NGC 2392": ["Eskimo Nebula", "Clown Face Nebula"],
    "NGC 6543": ["Cat's Eye Nebula"],
    "NGC 40": ["Bow-Tie Nebula"],
    "NGC 869": ["Double Cluster", "Caldwell 14", "C 14"],
    "NGC 884": ["Double Cluster"],
    "Sh2-155": ["Cave Nebula", "Cave", "Caldwell 9", "C 9"],
    "Sh2-129": ["Flying Bat Nebula", "Flying Bat"],
    "Sh2-101": ["Tulip Nebula"],
    "Sh2-157": ["Lobster Claw Nebula"],
    "Sh2-240": ["Spaghetti Nebula"],
    "Sh2-308": ["Dolphin Head Nebula"],
    "Abell 21": ["Medusa Nebula"],
    "Melotte 25": ["Hyades", "Caldwell 41", "C 41"],
    "Collinder 399": ["Coathanger", "Brocchi's Cluster"],
    "Coalsack Nebula": ["Coalsack", "Caldwell 99", "C 99"],
    "ACO 1656": ["Coma Cluster", "Abell 1656"],
    "ACO 426": ["Perseus Cluster", "Abell 426"],
    "ACO 1367": ["Leo Cluster", "Abell 1367"],
    "ACO 2151": ["Hercules Cluster", "Abell 2151"],
    "HCG 92": ["Stephan's Quintet", "Stephans Quintet"],
    "IC 1848": ["Soul Nebula", "Soul", "Sh2-199"],
    "IC 5070": ["Pelican Nebula", "Pelican"],
    "NGC 7380": ["Wizard Nebula", "Wizard", "Sh2-142"],
}

OPEN_TYPES = {
    "G": "galaxy", "GPair": "galaxy pair", "GTrpl": "galaxy trio", "GGroup": "galaxy group",
    "GCl": "globular cluster", "OCl": "open cluster", "PN": "planetary nebula", "HII": "nebula",
    "Neb": "nebula", "EmN": "emission nebula", "RfN": "reflection nebula", "SNR": "supernova remnant",
    "Cl+N": "cluster with nebulosity", "*Ass": "association", "*": "star", "**": "double star",
    "Dup": "duplicate", "Other": "object", "NonEx": "nonexistent", "Nova": "nova",
}
SIMBAD_TYPES = {
    "HII": "nebula", "RNe": "reflection nebula", "PN": "planetary nebula", "SNR": "supernova remnant",
    "OpC": "open cluster", "Cl*": "cluster", "GlC": "globular cluster", "As*": "asterism",
    "G": "galaxy", "GiG": "galaxy", "GiP": "galaxy", "EmG": "galaxy", "IG": "galaxy",
    "DNe": "dark nebula", "Cld": "nebula", "MoC": "molecular cloud", "ISM": "nebula",
    "ClG": "galaxy cluster", "GrG": "galaxy group", "CGG": "galaxy group",
}

_NUM_ID = re.compile(r"^[A-Za-z][A-Za-z0-9]*\s+\d+[A-Za-z]?$")


def compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def sep_deg(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    r1, d1, r2, d2 = (math.radians(v) for v in (ra1, dec1, ra2, dec2))
    cosine = math.sin(d1) * math.sin(d2) + math.cos(d1) * math.cos(d2) * math.cos(r1 - r2)
    return math.degrees(math.acos(min(1.0, max(-1.0, cosine))))


def sex_hms(text: str) -> float | None:
    parts = text.strip().split(":")
    if len(parts) < 2:
        return None
    sign = -1 if text.strip().startswith("-") else 1
    try:
        h, m = abs(float(parts[0])), float(parts[1])
        s = float(parts[2]) if len(parts) > 2 else 0.0
    except ValueError:
        return None
    return sign * (h + m / 60 + s / 3600)


def ra_deg(text: str) -> float | None:
    hours = sex_hms(text)
    return None if hours is None else hours * 15.0


def dec_deg(text: str) -> float | None:
    return sex_hms(text)


def num(text: str) -> float | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def cat_label(prefix: str, number: str, letter: str = "") -> str:
    return f"{prefix} {int(number)}{letter}"


def looks_id(text: str) -> bool:
    return bool(re.match(
        r"^(M|NGC|IC|Caldwell|C|Sh2|Barnard|B|LDN|LBN|vdB|Melotte|Mel|Collinder|Cr|Arp|Hickson|HCG|Abell|ACO|Ced)[\s-]*\d",
        text,
    ))


def new_row(ids: list[str], names: list[str], ra: float, dec: float, kind: str | None,
            constellation: str | None, major: float | None, minor: float | None, magnitude: float | None) -> dict:
    clean_ids, seen = [], set()
    for item in ids:
        item = re.sub(r"\s+", " ", item).strip()
        key = compact(item)
        if item and key and key not in seen:
            seen.add(key)
            clean_ids.append(item)
    clean_names = []
    for item in names:
        item = re.sub(r"\s+", " ", item).strip()
        if item and compact(item) not in seen and item not in clean_names:
            clean_names.append(item)
    if not clean_ids and clean_names:
        clean_ids = [clean_names.pop(0)]
    return {
        "ids": clean_ids or ["object"],
        "names": clean_names,
        "ra": round(ra, 6),
        "dec": round(dec, 6),
        "type": kind,
        "constellation": constellation or None,
        "major_arcmin": major,
        "minor_arcmin": minor,
        "magnitude": magnitude,
    }


def promote_messier(row: dict) -> None:
    messier = next((item for item in row["ids"] if re.fullmatch(r"M \d{1,3}", item)), None)
    if messier:
        row["ids"] = [messier] + [item for item in row["ids"] if item != messier]


class Catalog:
    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.by_id: dict[str, list[dict]] = {}

    def _index(self, row: dict, item: str) -> None:
        bucket = self.by_id.setdefault(compact(item), [])
        if row not in bucket:
            bucket.append(row)

    def find(self, text: str) -> dict | None:
        hits = self.by_id.get(compact(text)) or []
        return hits[0] if hits else None

    def add(self, row: dict) -> dict:
        promote_messier(row)
        existing = None
        for item in row["ids"]:
            for hit in self.by_id.get(compact(item)) or []:
                if sep_deg(row["ra"], row["dec"], hit["ra"], hit["dec"]) <= 1.0:
                    existing = hit
                    break
            if existing:
                break
        if existing is None:
            self.rows.append(row)
            for item in row["ids"]:
                self._index(row, item)
            return row
        for item in row["ids"]:
            if compact(item) not in {compact(i) for i in existing["ids"]}:
                existing["ids"].append(item)
            self._index(existing, item)
        for name in row["names"]:
            if name not in existing["names"]:
                existing["names"].append(name)
        if not existing.get("constellation") and row.get("constellation"):
            existing["constellation"] = row["constellation"]
        if existing.get("major_arcmin") is None and row.get("major_arcmin") is not None:
            existing["major_arcmin"] = row["major_arcmin"]
            existing["minor_arcmin"] = row.get("minor_arcmin")
        if existing.get("magnitude") is None and row.get("magnitude") is not None:
            existing["magnitude"] = row["magnitude"]
        if not existing.get("type") and row.get("type"):
            existing["type"] = row["type"]
        promote_messier(existing)
        return existing

    def attach(self, key: str, *aliases: str, max_merge_deg: float = 0.5) -> None:
        row = self.find(key)
        if row is None:
            return
        for alias in aliases:
            alias = alias.strip()
            if not alias:
                continue
            other = self.find(alias)
            if other is not None and other is not row:
                if sep_deg(row["ra"], row["dec"], other["ra"], other["dec"]) <= max_merge_deg and looks_id(alias):
                    for item in list(other["ids"]):
                        self._index(row, item)
                        if compact(item) not in {compact(i) for i in row["ids"]}:
                            row["ids"].append(item)
                    for name in other["names"]:
                        if name not in row["names"]:
                            row["names"].append(name)
                    if other in self.rows:
                        self.rows.remove(other)
                        for bucket in self.by_id.values():
                            if other in bucket:
                                bucket.remove(other)
                    continue
            if looks_id(alias):
                if compact(alias) not in {compact(i) for i in row["ids"]}:
                    row["ids"].append(alias)
                self._index(row, alias)
            elif alias not in row["names"]:
                row["names"].append(alias)


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 1000:
        return
    request = urllib.request.Request(url, headers={"User-Agent": "StarPartyCatalog/1.0"})
    with urllib.request.urlopen(request, timeout=120) as response:
        dest.write_bytes(response.read())


def tap(sql: str, cache_name: str) -> str:
    dest = CACHE / f"{cache_name}.txt"
    if dest.is_file() and dest.stat().st_size > 50:
        return dest.read_text(encoding="utf-8", errors="replace")
    url = TAP + "?" + urllib.parse.urlencode({
        "REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "text/plain", "QUERY": sql,
    })
    request = urllib.request.Request(url, headers={"User-Agent": "StarPartyCatalog/1.0 (offline bundle)"})
    with urllib.request.urlopen(request, timeout=180) as response:
        text = response.read().decode("utf-8", errors="replace")
    dest.write_text(text, encoding="utf-8")
    return text


def parse_table(text: str) -> list[dict]:
    lines = text.splitlines()
    header_at = next((i for i, ln in enumerate(lines) if "|" in ln and not set(ln.strip()) <= set("-|+ ")), None)
    if header_at is None:
        return []
    header = [part.strip() for part in lines[header_at].split("|")]
    rows = []
    for ln in lines[header_at + 1:]:
        if not ln.strip() or set(ln.strip()) <= set("-|+ "):
            continue
        parts = [part.strip().strip('"').strip() for part in ln.split("|")]
        if len(parts) < len(header):
            continue
        rows.append(dict(zip(header, parts)))
    return rows


def ngc_ic_label(name: str) -> str | None:
    match = re.fullmatch(r"(NGC|IC)\s*0*(\d{1,4})([A-Za-z]?)", name.strip(), re.I)
    if not match:
        return None
    return cat_label(match.group(1).upper(), match.group(2), match.group(3).upper())


def load_opengnc(catalog: Catalog, path: Path) -> None:
    with path.open(newline="", encoding="utf-8") as handle:
        for raw in csv.DictReader(handle, delimiter=";"):
            label = ngc_ic_label(raw["Name"])
            if label is None:
                continue
            ra, dec = ra_deg(raw["RA"]), dec_deg(raw["Dec"])
            if ra is None or dec is None:
                continue
            ids = [label]
            if raw["M"].strip():
                ids.insert(0, cat_label("M", raw["M"]))
            for part in raw["Identifiers"].split(","):
                caldwell = re.fullmatch(r"\s*C\s+0*(\d+)\s*", part)
                if caldwell:
                    number = caldwell.group(1)
                    ids.append(cat_label("C", number))
                    ids.append(cat_label("Caldwell", number))
                else:
                    kept = normalize_extra_id(part.strip())
                    if kept:
                        ids.append(kept)
            names = [part.strip() for part in raw["Common names"].split(",") if part.strip()]
            magnitude = num(raw["V-Mag"]) if num(raw["V-Mag"]) is not None else num(raw["B-Mag"])
            catalog.add(new_row(
                ids, names, ra % 360.0, dec, OPEN_TYPES.get(raw["Type"], "object"),
                (raw["Const"] or "").strip() or None, num(raw["MajAx"]), num(raw["MinAx"]), magnitude,
            ))


def normalize_extra_id(text: str) -> str | None:
    """Turn a SIMBAD identifier into a catalog label, or None when it is a star catalog."""
    text = re.sub(r"\s+", " ", text).strip()
    patterns = [
        (r"^SH 2-(\d+)([A-Za-z]?)$", "Sh2"),
        (r"^Barnard (\d+)([A-Za-z]?)$", "Barnard"),
        (r"^LDN (\d+)([A-Za-z]?)$", "LDN"),
        (r"^LBN (\d+)([A-Za-z]?)$", "LBN"),
        (r"^VDB (\d+)([A-Za-z]?)$", "vdB"),
        (r"^Cl Melotte (\d+)([A-Za-z]?)$", "Melotte"),
        (r"^Cl Collinder (\d+)([A-Za-z]?)$", "Collinder"),
        (r"^APG (\d+)([A-Za-z]?)$", "Arp"),
        (r"^HCG (\d+)$", "HCG"),
        (r"^PN A66 (\d+)([A-Za-z]?)$", "Abell"),
        (r"^ACO (\d+)$", "ACO"),
        (r"^NGC (\d+)([A-Za-z]?)$", "NGC"),
        (r"^IC (\d+)([A-Za-z]?)$", "IC"),
        (r"^M (\d+)$", "M"),
        (r"^Ced (\d+)([A-Za-z]?)$", "Ced"),
    ]
    for pattern, prefix in patterns:
        match = re.fullmatch(pattern, text, re.I)
        if not match:
            continue
        label = cat_label(prefix, match.group(1), match.group(2) if match.lastindex and match.lastindex >= 2 else "")
        extras = [label]
        twin = {
            "Barnard": "B", "Melotte": "Mel", "Collinder": "Cr", "HCG": "Hickson", "ACO": "Abell",
        }.get(prefix)
        if twin:
            extras.append(cat_label(twin, match.group(1), match.group(2) if match.lastindex and match.lastindex >= 2 else ""))
        return extras[0] if len(extras) == 1 else label
    return None


def extra_labels(simbad_id: str) -> list[str]:
    text = re.sub(r"\s+", " ", simbad_id).strip()
    label = normalize_extra_id(text)
    if label is None:
        if text.upper().startswith("NAME "):
            return []
        return []
    labels = [label]
    twin = {"Barnard": "B", "Melotte": "Mel", "Collinder": "Cr", "HCG": "Hickson", "ACO": "Abell"}.get(label.split()[0])
    if twin:
        number = label.split()[-1]
        labels.append(f"{twin} {number}")
    return labels


def keep_simbad_id(simbad_id: str, family: str) -> bool:
    text = re.sub(r"\s+", " ", simbad_id).strip()
    rules = {
        "sh": r"^SH 2-\d+[A-Za-z]?$",
        "barnard": r"^Barnard \d+[A-Za-z]?$",
        "ldn": r"^LDN \d+[A-Za-z]?$",
        "lbn": r"^LBN \d+[A-Za-z]?$",
        "vdb": r"^VDB \d+[A-Za-z]?$",
        "mel": r"^Cl Melotte \d+$",
        "cr": r"^Cl Collinder \d+$",
        "arp": r"^APG \d+[A-Za-z]?$",
        "hcg": r"^HCG \d+$",
        "abell_pn": r"^PN A66 \d+$",
        "aco": r"^ACO \d+$",
    }
    return re.fullmatch(rules[family], text, re.I) is not None


def add_simbad_family(catalog: Catalog, family: str, sql: str) -> int:
    rows = parse_table(tap(sql, family))
    grouped: dict[str, dict] = {}
    for row in rows:
        if not keep_simbad_id(row.get("id", ""), family):
            continue
        ra, dec = num(row.get("ra", "")), num(row.get("dec", ""))
        if ra is None or dec is None:
            continue
        bucket = grouped.setdefault(row.get("main_id") or row["id"], {
            "ra": ra, "dec": dec, "type": SIMBAD_TYPES.get(row.get("otype_txt") or "", "object"),
            "major": num(row.get("galdim_majaxis", "")), "minor": num(row.get("galdim_minaxis", "")),
            "ids": [], "names": [],
        })
        bucket["ids"].extend(extra_labels(row["id"]))
        if (row.get("id") or "").startswith("NAME "):
            bucket["names"].append(row["id"][5:].strip())
    added = 0
    for bucket in grouped.values():
        before = len(catalog.rows)
        catalog.add(new_row(
            bucket["ids"], bucket["names"], bucket["ra"] % 360.0, bucket["dec"], bucket["type"],
            None, bucket["major"], bucket["minor"], None,
        ))
        added += int(len(catalog.rows) != before)
    print(f"  {family}: {len(grouped)} objects ({added} new)")
    return added


def add_legacy_snapshot(catalog: Catalog) -> None:
    """Objects in the previous SIMBAD snapshot that OpenNGC does not list (IC 1396A, M45, …)."""
    if not OLD.is_file():
        return
    payload = json.loads(gzip.open(OLD, "rt").read())
    added = 0
    for ids, names, ra, dec, otype, size in payload["rows"]:
        if ra is None or dec is None:
            continue
        labels = []
        for ident in ids:
            label = ngc_ic_label(ident.replace(" ", "")) or re.sub(r"\s+", " ", ident).strip()
            if label:
                labels.append(label)
        if not labels:
            continue
        if any(catalog.find(label) for label in labels):
            row = catalog.add(new_row(labels, list(names or []), float(ra), float(dec),
                                      SIMBAD_TYPES.get(otype or "", None), None, num(str(size)) if size else None, None, None))
            continue
        catalog.add(new_row(labels, list(names or []), float(ra), float(dec),
                            SIMBAD_TYPES.get(otype or "", "object"), None, num(str(size)) if size else None, None, None))
        added += 1
    print(f"  legacy snapshot extras: {added}")


def fill_constellations(catalog: Catalog) -> None:
    donors = [row for row in catalog.rows if row.get("constellation")]
    if not donors:
        return
    bins: dict[int, list[dict]] = {}
    for row in donors:
        bins.setdefault(int(row["ra"] // 15) % 24, []).append(row)
    for row in catalog.rows:
        if row.get("constellation"):
            continue
        hour = int(row["ra"] // 15) % 24
        pool = []
        for delta in (0, -1, 1):
            pool.extend(bins.get((hour + delta) % 24, []))
        if not pool:
            continue
        nearest = min(pool, key=lambda other: sep_deg(row["ra"], row["dec"], other["ra"], other["dec"]))
        if sep_deg(row["ra"], row["dec"], nearest["ra"], nearest["dec"]) <= 8:
            row["constellation"] = nearest["constellation"]


QUERIES = {
    "sh": """SELECT b.main_id, b.ra, b.dec, b.otype_txt, b.galdim_majaxis, b.galdim_minaxis, i.id
FROM basic AS b JOIN ident AS i ON i.oidref = b.oid WHERE i.id LIKE 'SH  2-%'""",
    "barnard": """SELECT b.main_id, b.ra, b.dec, b.otype_txt, b.galdim_majaxis, b.galdim_minaxis, i.id
FROM basic AS b JOIN ident AS i ON i.oidref = b.oid WHERE i.id LIKE 'Barnard%'""",
    "ldn": """SELECT b.main_id, b.ra, b.dec, b.otype_txt, b.galdim_majaxis, b.galdim_minaxis, i.id
FROM basic AS b JOIN ident AS i ON i.oidref = b.oid WHERE i.id LIKE 'LDN%'""",
    "lbn": """SELECT b.main_id, b.ra, b.dec, b.otype_txt, b.galdim_majaxis, b.galdim_minaxis, i.id
FROM basic AS b JOIN ident AS i ON i.oidref = b.oid WHERE i.id LIKE 'LBN%'""",
    "vdb": """SELECT b.main_id, b.ra, b.dec, b.otype_txt, b.galdim_majaxis, b.galdim_minaxis, i.id
FROM basic AS b JOIN ident AS i ON i.oidref = b.oid WHERE i.id LIKE 'VDB%'""",
    "mel": """SELECT b.main_id, b.ra, b.dec, b.otype_txt, b.galdim_majaxis, b.galdim_minaxis, i.id
FROM basic AS b JOIN ident AS i ON i.oidref = b.oid WHERE i.id LIKE 'Cl Melotte%'""",
    "cr": """SELECT b.main_id, b.ra, b.dec, b.otype_txt, b.galdim_majaxis, b.galdim_minaxis, i.id
FROM basic AS b JOIN ident AS i ON i.oidref = b.oid WHERE i.id LIKE 'Cl Collinder%'""",
    "arp": """SELECT b.main_id, b.ra, b.dec, b.otype_txt, b.galdim_majaxis, b.galdim_minaxis, i.id
FROM basic AS b JOIN ident AS i ON i.oidref = b.oid WHERE i.id LIKE 'APG%'""",
    "hcg": """SELECT b.main_id, b.ra, b.dec, b.otype_txt, b.galdim_majaxis, b.galdim_minaxis, i.id
FROM basic AS b JOIN ident AS i ON i.oidref = b.oid WHERE i.id LIKE 'HCG%'""",
    "abell_pn": """SELECT b.main_id, b.ra, b.dec, b.otype_txt, b.galdim_majaxis, b.galdim_minaxis, i.id
FROM basic AS b JOIN ident AS i ON i.oidref = b.oid WHERE i.id LIKE 'PN A66%'""",
    "aco": """SELECT b.main_id, b.ra, b.dec, b.otype_txt, b.galdim_majaxis, b.galdim_minaxis, i.id
FROM basic AS b JOIN ident AS i ON i.oidref = b.oid
WHERE i.id LIKE 'ACO %' AND b.rvz_redshift < 0.04""",
    "named": """SELECT b.main_id, b.ra, b.dec, b.otype_txt, b.galdim_majaxis, b.galdim_minaxis, i.id
FROM basic AS b JOIN ident AS i ON i.oidref = b.oid
WHERE i.id IN ('IC 1396A', 'NAME Squid Nebula', 'NAME Coalsack Nebula', 'NAME Hyades', 'Ou 4', 'NAME Ou 4')""",
}


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    ngc_path = CACHE / "NGC.csv"
    print("OpenNGC…")
    download(NGC_URL, ngc_path)
    # Read the previous snapshot before we overwrite it.
    legacy = OLD.read_bytes() if OLD.is_file() else None
    catalog = Catalog()
    load_opengnc(catalog, ngc_path)
    print(f"  OpenNGC rows indexed: {len(catalog.rows)}")
    previous = CACHE / "previous.json.gz"
    if legacy and not previous.is_file():
        previous.write_bytes(legacy)
    print("SIMBAD families…")
    for family, sql in QUERIES.items():
        if family == "named":
            # Named leftovers are parsed with a looser id rule below.
            continue
        add_simbad_family(catalog, family, sql)
    named_rows = parse_table(tap(QUERIES["named"], "named"))
    for row in named_rows:
        ra, dec = num(row.get("ra", "")), num(row.get("dec", ""))
        if ra is None or dec is None:
            continue
        ident = re.sub(r"\s+", " ", row.get("id") or "").strip()
        labels = extra_labels(ident) or ([ident[5:].strip()] if ident.upper().startswith("NAME ") else [ident])
        if ident.upper().startswith("NAME "):
            catalog.add(new_row([], [ident[5:].strip()], ra % 360.0, dec, SIMBAD_TYPES.get(row.get("otype_txt") or "", "object"), None,
                                num(row.get("galdim_majaxis", "")), num(row.get("galdim_minaxis", "")), None))
        else:
            catalog.add(new_row(labels, [], ra % 360.0, dec, SIMBAD_TYPES.get(row.get("otype_txt") or "", "object"), None,
                                num(row.get("galdim_majaxis", "")), num(row.get("galdim_minaxis", "")), None))
    print(f"  named leftovers: {len(named_rows)}")
    if legacy:
        copy = CACHE / "previous.json.gz"
        payload = json.loads(gzip.open(copy, "rt").read())
        added = 0
        for ids, names, ra, dec, otype, size in payload["rows"]:
            if ra is None or dec is None:
                continue
            labels = []
            for ident in ids:
                label = ngc_ic_label(str(ident).replace(" ", "")) or re.sub(r"\s+", " ", str(ident)).strip()
                if label:
                    labels.append(label)
            if not labels or any(catalog.find(label) for label in labels):
                if labels and any(catalog.find(label) for label in labels):
                    catalog.add(new_row(labels, list(names or []), float(ra), float(dec),
                                        SIMBAD_TYPES.get(otype or "", None), None,
                                        num(str(size)) if size else None, None, None))
                continue
            catalog.add(new_row(labels, list(names or []), float(ra), float(dec),
                                SIMBAD_TYPES.get(otype or "", "object"), None,
                                num(str(size)) if size else None, None, None))
            added += 1
        print(f"  legacy snapshot extras: {added}")
    # M40 and M102 if the snapshot and OpenNGC still missed them.
    supplements = [
        (["M 40", "WNC 4"], ["Winnecke 4"], 185.551, 58.083, "double star", "UMa", None, None, 9.1),
        (["M 102", "NGC 5866"], ["Spindle Galaxy"], 226.623, 55.763, "galaxy", "Dra", 6.3, None, 9.9),
        (["M 45", "Melotte 22", "Mel 22"], ["Pleiades", "Seven Sisters"], 56.85, 24.1167, "open cluster", "Tau", 110.0, 110.0, 1.6),
    ]
    for ids, names, ra, dec, kind, const, major, minor, mag in supplements:
        if catalog.find(ids[0]) is None:
            catalog.add(new_row(ids, names, ra, dec, kind, const, major, minor, mag))
    print("aliases…")
    for key, names in ALIASES.items():
        catalog.attach(key, *names)
    # Squid: Ou 4 sits on Sh2-129. Attach the name even when SIMBAD has no separate row.
    if catalog.find("Squid Nebula") is None and catalog.find("Ou 4") is None:
        host = catalog.find("Sh2-129")
        if host is not None:
            host["names"].extend(name for name in ("Squid Nebula", "Squid") if name not in host["names"])
    fill_constellations(catalog)
    messier = [row for row in catalog.rows if row["ids"][0].startswith("M ")]
    print(f"rows {len(catalog.rows)} messier-first {len(messier)}")
    ic = catalog.find("IC 1396")
    trunk = catalog.find("IC 1396A")
    print("IC 1396", ic["ids"][:8] if ic else None, ic["names"][:4] if ic else None)
    print("IC 1396A", trunk["ids"][:6] if trunk else None, trunk["names"][:4] if trunk else None)
    payload = {
        "source": "OpenNGC (CC BY-SA 4.0) and CDS/SIMBAD (ODbL 1.0). See CATALOG.md.",
        "license": "CC BY-SA 4.0 for OpenNGC NGC/IC records; ODbL 1.0 for SIMBAD records and the previous snapshot.",
        "built": "2026-12-13",
        "rows": catalog.rows,
    }
    blob = json.dumps(payload, separators=(",", ":")).encode()
    with gzip.open(OUT, "wt", encoding="utf-8") as handle:
        handle.write(blob.decode())
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes, {len(catalog.rows)} rows)")


if __name__ == "__main__":
    main()
