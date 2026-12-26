"""Plain-language target facts for the public spectator watch page.

Lookup is offline from the bundled catalog extract. Coordinates never leave
this module: the public payload only gets name, type, constellation, size,
distance, and a short blurb.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

CATALOG_PATH = Path(__file__).resolve().parent / "pipeline" / "spectator_catalog.json"

CONSTELLATIONS = {
    "And": "Andromeda", "Ant": "Antlia", "Aps": "Apus", "Aql": "Aquila", "Aqr": "Aquarius", "Ara": "Ara",
    "Ari": "Aries", "Aur": "Auriga", "Boo": "Boötes", "CMa": "Canis Major", "CMi": "Canis Minor",
    "CVn": "Canes Venatici", "Cae": "Caelum", "Cam": "Camelopardalis", "Cap": "Capricornus",
    "Car": "Carina", "Cas": "Cassiopeia", "Cen": "Centaurus", "Cep": "Cepheus", "Cet": "Cetus",
    "Cha": "Chamaeleon", "Cir": "Circinus", "Cnc": "Cancer", "Col": "Columba", "Com": "Coma Berenices",
    "CrA": "Corona Australis", "CrB": "Corona Borealis", "Crt": "Crater", "Cru": "Crux", "Crv": "Corvus",
    "Cyg": "Cygnus", "Del": "Delphinus", "Dor": "Dorado", "Dra": "Draco", "Equ": "Equuleus", "Eri": "Eridanus",
    "For": "Fornax", "Gem": "Gemini", "Gru": "Grus", "Her": "Hercules", "Hor": "Horologium", "Hya": "Hydra",
    "Hyi": "Hydrus", "Ind": "Indus", "LMi": "Leo Minor", "Lac": "Lacerta", "Leo": "Leo", "Lep": "Lepus",
    "Lib": "Libra", "Lup": "Lupus", "Lyn": "Lynx", "Lyr": "Lyra", "Men": "Mensa", "Mic": "Microscopium",
    "Mon": "Monoceros", "Mus": "Musca", "Nor": "Norma", "Oct": "Octans", "Oph": "Ophiuchus", "Ori": "Orion",
    "Pav": "Pavo", "Peg": "Pegasus", "Per": "Perseus", "Phe": "Phoenix", "Pic": "Pictor", "PsA": "Piscis Austrinus",
    "Psc": "Pisces", "Pup": "Puppis", "Pyx": "Pyxis", "Ret": "Reticulum", "Scl": "Sculptor", "Sco": "Scorpius",
    "Sct": "Scutum", "Ser": "Serpens", "Sex": "Sextans", "Sge": "Sagitta", "Sgr": "Sagittarius", "Tau": "Taurus",
    "Tel": "Telescopium", "TrA": "Triangulum Australe", "Tri": "Triangulum", "Tuc": "Tucana", "UMa": "Ursa Major",
    "UMi": "Ursa Minor", "Vel": "Vela", "Vir": "Virgo", "Vol": "Volans", "Vul": "Vulpecula",
}

TYPE_PHRASE = {
    "galaxy": "a galaxy",
    "galaxy pair": "a pair of galaxies",
    "galaxy trio": "a small group of galaxies",
    "galaxy group": "a group of galaxies",
    "galaxy cluster": "a cluster of galaxies",
    "open cluster": "a group of young stars",
    "globular cluster": "a ball of ancient stars",
    "cluster": "a star cluster",
    "cluster with nebulosity": "a star-forming cloud",
    "emission nebula": "a glowing cloud of gas",
    "reflection nebula": "a dust cloud lit by nearby stars",
    "planetary nebula": "a shell of gas from a dying star",
    "dark nebula": "a dark dust cloud",
    "nebula": "a cloud of gas and dust",
    "supernova remnant": "the leftover cloud from an exploded star",
    "molecular cloud": "a cold cloud where new stars form",
    "association": "a loose group of young stars",
    "asterism": "a familiar pattern of stars",
    "star": "a star",
    "double star": "a pair of stars",
}

CUSTOM_BLURB = (
    "This is a custom sky target the party chose. Watch the live picture as more frames come in."
)
LIVE_EXPLAINER = "The image gets clearer as more frames arrive."


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _tokens(name: str) -> list[str]:
    raw = (name or "").strip()
    if not raw:
        return []
    parts = [part.strip() for part in re.split(r"[·|,/]", raw) if part.strip()]
    return [raw, *parts]


@lru_cache(maxsize=1)
def _objects() -> list[dict]:
    try:
        payload = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []
    return list(payload.get("objects") or [])


def lookup_catalog(name: str | None) -> dict | None:
    keys = [_compact(token) for token in _tokens(name or "") if _compact(token)]
    if not keys:
        return None
    for obj in _objects():
        hay = [_compact(obj.get("id") or ""), _compact(obj.get("name") or "")]
        hay.extend(_compact(alias) for alias in obj.get("aliases") or [])
        if any(key in hay for key in keys):
            return obj
    return None


def constellation_name(code: str | None) -> str | None:
    if not code:
        return None
    return CONSTELLATIONS.get(code, code)


def format_distance(ly: float | int | None) -> str | None:
    if ly is None:
        return None
    try:
        value = float(ly)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    if value >= 1_000_000:
        millions = value / 1_000_000
        shown = str(round(millions)) if millions >= 10 else f"{millions:.1f}".replace(".0", "")
        return f"about {shown} million light-years away"
    if value >= 10000:
        rounded = round(value / 100) * 100
    elif value >= 1000:
        rounded = round(value / 10) * 10
    else:
        rounded = round(value)
    return f"about {rounded:,} light-years away"


def format_size(major: float | int | None, minor: float | int | None = None) -> str | None:
    if major is None:
        return None
    try:
        major_v = float(major)
    except (TypeError, ValueError):
        return None
    if major_v <= 0:
        return None
    shown = f"{major_v:.0f}" if major_v >= 10 else f"{major_v:.1f}".replace(".0", "")
    if minor:
        try:
            minor_v = float(minor)
        except (TypeError, ValueError):
            minor_v = 0
        if minor_v > 0 and abs(minor_v - major_v) >= 0.5:
            minor_shown = f"{minor_v:.0f}" if minor_v >= 10 else f"{minor_v:.1f}".replace(".0", "")
            return f"about {shown} by {minor_shown} arcminutes across"
    return f"about {shown} arcminutes across"


def _deep_sky_card(name: str | None) -> dict | None:
    if not name:
        return None
    try:
        from .pipeline import targets
    except Exception:
        return None
    try:
        return targets.resolve(name) or targets.guess_from_text(name)
    except Exception:
        return None


def target_facts(target_name: str | None, frame_count: int = 0, integration_label: str | None = None) -> dict:
    label = (target_name or "").strip() or "This target"
    extract = lookup_catalog(label)
    card = _deep_sky_card(label)
    object_name = (
        (extract or {}).get("name")
        or (card or {}).get("common_name")
        or (card or {}).get("name")
        or label
    )
    kind = (extract or {}).get("type") or (card or {}).get("type")
    const_code = (extract or {}).get("constellation") or (card or {}).get("constellation")
    constellation = constellation_name(const_code)
    distance_ly = (extract or {}).get("distance_ly")
    size_arcmin = (card or {}).get("size_arcmin") or (card or {}).get("major_arcmin")
    minor = (card or {}).get("minor_arcmin")
    distance_label = format_distance(distance_ly)
    size_label = format_size(size_arcmin, minor)
    if extract or (card and card.get("source") == "catalog"):
        phrase = TYPE_PHRASE.get(kind or "", f"a {kind}" if kind else "a deep-sky object")
        where = f" in {constellation}" if constellation else ""
        far = f", {distance_label}" if distance_label else ""
        blurb = f"{object_name} is {phrase}{where}{far}."
        matched = True
    else:
        blurb = CUSTOM_BLURB
        matched = False
    facts = {
        "object_name": object_name,
        "designation": (extract or {}).get("id") or (card or {}).get("designation"),
        "type": kind,
        "type_label": TYPE_PHRASE.get(kind or "", kind),
        "constellation": constellation,
        "distance_ly": distance_ly,
        "distance_label": distance_label,
        "size_arcmin": size_arcmin,
        "size_label": size_label,
        "blurb": blurb,
        "explainer": LIVE_EXPLAINER,
        "matched": matched,
        "sub_count": int(frame_count or 0),
        "integration_label": integration_label,
    }
    return {key: value for key, value in facts.items() if value is not None}
