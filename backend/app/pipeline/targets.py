"""Find a party target by name: Messier, NGC, IC, common names, or a typed RA/Dec.

Data: ``deep_sky.json.gz`` is a snapshot (Nov 21 2026) of every SIMBAD object that carries a Messier, NGC or
IC identifier (11,863 objects: 110 Messier, NGC, IC), with ICRS position, object type, size and the SIMBAD
"NAME" identifiers. Source: CDS/SIMBAD (Wenger et al. 2000, A&AS 143, 9), queried over TAP from the
simbad.harvard.edu mirror. SIMBAD data are under the Open Database Licence (ODbL 1.0): "This research has
made use of the SIMBAD database, operated at CDS, Strasbourg, France." The friendlier common names in
``catalog.BRIGHT_OBJECTS`` win where both exist. Works fully offline.
"""

from __future__ import annotations

import gzip
import json
import re
from functools import lru_cache
from pathlib import Path

from .catalog import BRIGHT_OBJECTS

DATA = Path(__file__).with_name("deep_sky.json.gz")
CREDIT = "Object positions: CDS/SIMBAD (ODbL 1.0), Wenger et al. 2000, A&AS 143, 9."
OTYPES = {
    "HII": "nebula", "RNe": "reflection nebula", "PN": "planetary nebula", "SNR": "supernova remnant",
    "OpC": "open cluster", "Cl*": "cluster", "GlC": "globular cluster", "As*": "asterism",
    "G": "galaxy", "GiG": "galaxy", "GiP": "galaxy", "SyG": "galaxy", "Sy1": "galaxy", "Sy2": "galaxy",
    "AGN": "galaxy", "LIN": "galaxy", "SBG": "galaxy", "EmG": "galaxy", "BiC": "galaxy", "IG": "galaxy",
    "GiC": "galaxy", "rG": "galaxy", "H2G": "galaxy", "LSB": "galaxy", "bCG": "galaxy", "Sy*": "galaxy",
    "QSO": "quasar", "ISM": "nebula", "MoC": "molecular cloud", "DNe": "dark nebula", "Cld": "nebula",
    "GrG": "galaxy group", "CGG": "galaxy group", "ClG": "galaxy cluster", "PaG": "galaxy pair",
}
_CAT = re.compile(r"^\s*(m|messier|ngc|ic)\s*[-_ ]?\s*(\d{1,4})\s*([a-z]?)\s*$", re.I)
_SEXA = re.compile(r"[hdms:°'\"]", re.I)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _pretty(names: list[str]) -> str | None:
    """A readable common name: mixed case, not an abbreviation like 'NORTH AMER NEB'."""
    good = [n for n in names if not n.isupper() and len(n) > 2]
    if not good:
        return None
    # Prefer names with "Nebula", "Galaxy", "Cluster" etc. and then the longest plain one.
    good.sort(key=lambda n: (not re.search(r"Nebula|Galaxy|Cluster|Pleiades|Veil|Pillars", n), -len(n)))
    return good[0]


@lru_cache(maxsize=1)
def _rows() -> list[dict]:
    friendly = {row[0].replace("M", "M ", 1) if re.match(r"^M\d", row[0]) else row[0]: row for row in BRIGHT_OBJECTS}
    out = []
    seen_ids = set()
    try:
        raw = json.loads(gzip.open(DATA, "rt").read())["rows"]
    except Exception:
        raw = []
    for ids, names, ra, dec, otype, size in raw:
        common = None
        for ident in ids:
            if ident in friendly:
                common = friendly[ident][1]
                break
        common = common or _pretty(names)
        out.append({"ids": ids, "names": names, "common": common, "ra": ra, "dec": dec,
                    "type": OTYPES.get(otype or "", "object" if otype else None), "size_arcmin": size})
        seen_ids.update(ids)
    # Anything in the hand-made list that the snapshot lacks (or when the snapshot is missing).
    for key, (cat, common, ra, dec) in friendly.items():
        if key not in seen_ids:
            out.append({"ids": [key], "names": [common], "common": common, "ra": ra, "dec": dec, "type": None,
                        "size_arcmin": None})
    for row in out:
        row["_ids"] = [_norm(i).replace(" ", "") for i in row["ids"]]
        row["_names"] = [_norm(n) for n in row["names"] + ([row["common"]] if row["common"] else [])]
    return out


def _card(row: dict) -> dict:
    designation = row["ids"][0]
    label = designation.replace("M ", "M", 1) if designation.startswith("M ") else designation
    return {
        "name": f"{label} · {row['common']}" if row["common"] else label,
        "designation": label,
        "aliases": [i.replace("M ", "M", 1) if i.startswith("M ") else i for i in row["ids"][1:]],
        "common_name": row["common"],
        "ra": row["ra"],
        "dec": row["dec"],
        "type": row["type"],
        "size_arcmin": row["size_arcmin"],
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


def search(query: str, limit: int = 20) -> list[dict]:
    q = (query or "").strip()
    if not q:
        return []
    coords = parse_coordinates(q)
    if coords:
        from .naming import resolve_name

        name, source = resolve_name(coords[0], coords[1], simbad=False)
        return [{"name": name if source == "bundled catalog" else f"RA {coords[0]:.3f} Dec {coords[1]:+.3f}",
                 "designation": None, "aliases": [], "common_name": None, "ra": coords[0], "dec": coords[1],
                 "type": None, "size_arcmin": None, "source": "coordinates"}]
    m = _CAT.match(q)
    rows = _rows()
    scored: list[tuple[int, int, dict]] = []
    if m:
        cat = {"messier": "m"}.get(m.group(1).lower(), m.group(1).lower())
        want = f"{cat}{int(m.group(2))}{m.group(3).lower()}"
        for row in rows:
            if want in row["_ids"]:
                scored.append((0 if row["_ids"][0] == want else 1, 0, row))
        if not scored:  # "NGC 70" → NGC 70, NGC 700..., NGC 7000 as you type
            for row in rows:
                for ident in row["_ids"]:
                    if ident.startswith(want):
                        scored.append((2, len(ident), row))
                        break
    else:
        key = _norm(q)
        compact = key.replace(" ", "")
        for row in rows:
            best = None
            for n in row["_names"]:
                if n == key:
                    best = 0
                elif n.startswith(key):
                    best = min(best if best is not None else 9, 1)
                elif f" {key}" in f" {n}":
                    best = min(best if best is not None else 9, 2)
                elif key in n:
                    best = min(best if best is not None else 9, 3)
            if best is None and any(i.startswith(compact) for i in row["_ids"]):
                best = 4
            if best is not None:
                scored.append((best, 0 if row["common"] else 1, row))
    # Messier first, then NGC, then IC, then by number, within a score.
    def order(item):
        score, tie, row = item
        first = row["ids"][0]
        cat = {"M": 0, "NGC": 1, "IC": 2}.get(first.split()[0], 3)
        num = int(re.sub(r"\D", "", first.split()[-1]) or 0)
        return (score, tie, cat, num)

    scored.sort(key=order)
    return [_card(row) for _, _, row in scored[: max(1, min(limit, 50))]]


def resolve(query: str) -> dict | None:
    """The single best match for a name, or None."""
    found = search(query, limit=1)
    return found[0] if found else None


def guess_from_text(*texts: str | None) -> dict | None:
    """A FITS OBJECT header, ASIAIR plan name or folder name → a catalog object, if one is named in it."""
    for text in texts:
        if not text:
            continue
        t = str(text).strip()
        # Exact first ("M45", "NGC 7000", "Pleiades"), then catalog ids embedded in longer text
        # ("Light_M45_300s", "Autorun/Light/NGC7000-mosaic").
        hit = search(t, limit=1) if len(t) <= 40 else []
        if hit and hit[0]["source"] == "catalog" and (_CAT.match(t) or _norm(t) in (_norm(x) for x in [hit[0]["common_name"] or ""])):
            return hit[0]
        for m in re.finditer(r"(?<![a-z])(m|messier|ngc|ic)[\s_-]?(\d{1,4})(?!\d)", t, re.I):
            card = resolve(f"{m.group(1)} {m.group(2)}")
            if card:
                return card
        if hit and hit[0]["source"] == "catalog":
            return hit[0]
    return None
