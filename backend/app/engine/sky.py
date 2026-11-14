"""Sky view: each member's field of view on the sky around the party target.

A frame is (center RA/Dec, position angle, width x height in degrees). Sources, best first:
  solved     a plate solve: WCS in the sub header (CRVAL/CD) or a solve posted by the app (astrometry)
  estimated  mount pointing (RA/DEC header) + image scale (rig or header) + rotation from star registration
  pending    the member joined but has no accepted sub yet (drawn from their rig size at the target, dashed)

Geometry: gnomonic (tangent-plane) projection. Position angle (PA) is the direction of the image "up" axis,
degrees east of north. Overlap / coverage are computed on the tangent plane at the target: pairwise overlaps
by convex polygon clipping (Sutherland-Hodgman), coverage (area seen by 1, 2, ... members) by sampling.
"""

from __future__ import annotations

import gzip
import json
from functools import lru_cache
from pathlib import Path

import math

import numpy as np


def fov_deg(scale_arcsec_px: float, width_px: int, height_px: int) -> tuple[float, float]:
    return scale_arcsec_px * width_px / 3600.0, scale_arcsec_px * height_px / 3600.0


def fov_from_optics(pixel_um: float, width_px: int, height_px: int, focal_mm: float, binning: int = 1,
                    reducer: float = 1.0) -> tuple[float, float]:
    """FOV of a rig: image scale 206.265 * pixel * bin / EFL, times the binned sensor size."""
    efl = focal_mm * reducer
    scale = 206.265 * pixel_um * binning / efl
    return fov_deg(scale, width_px // binning, height_px // binning)


def project(ra: float, dec: float, ra0: float, dec0: float) -> tuple[float, float]:
    """Gnomonic projection of (ra, dec) about (ra0, dec0) -> (xi east, eta north) in degrees."""
    a, d, a0, d0 = map(math.radians, (ra, dec, ra0, dec0))
    cosc = math.sin(d0) * math.sin(d) + math.cos(d0) * math.cos(d) * math.cos(a - a0)
    xi = math.cos(d) * math.sin(a - a0) / cosc
    eta = (math.cos(d0) * math.sin(d) - math.sin(d0) * math.cos(d) * math.cos(a - a0)) / cosc
    return math.degrees(xi), math.degrees(eta)


def deproject(xi: float, eta: float, ra0: float, dec0: float) -> tuple[float, float]:
    x, y, a0, d0 = math.radians(xi), math.radians(eta), math.radians(ra0), math.radians(dec0)
    rho = math.hypot(x, y)
    if rho == 0:
        return ra0 % 360.0, dec0
    c = math.atan(rho)
    dec = math.asin(math.cos(c) * math.sin(d0) + y * math.sin(c) * math.cos(d0) / rho)
    ra = a0 + math.atan2(x * math.sin(c), rho * math.cos(d0) * math.cos(c) - y * math.sin(d0) * math.sin(c))
    return math.degrees(ra) % 360.0, math.degrees(dec)


def corners(ra: float, dec: float, pa_deg: float, w_deg: float, h_deg: float) -> list[tuple[float, float]]:
    """RA/Dec of the four corners (top-left, top-right, bottom-right, bottom-left), "up" at PA east of north,
    image "right" toward west (sky as seen, east left)."""
    t = math.radians(pa_deg)
    up = (math.sin(t), math.cos(t))
    right = (-math.cos(t), math.sin(t))
    out = []
    for sx, sy in ((-1, 1), (1, 1), (1, -1), (-1, -1)):
        xi = sx * w_deg / 2 * right[0] + sy * h_deg / 2 * up[0]
        eta = sx * w_deg / 2 * right[1] + sy * h_deg / 2 * up[1]
        out.append(deproject(xi, eta, ra, dec))
    return out


def from_wcs(crval1: float, crval2: float, cd: list[list[float]], width: int, height: int) -> dict:
    """Frame from a FITS WCS (CD matrix in degrees/px)."""
    (c11, c12), (c21, c22) = cd
    scale = math.sqrt(abs(c11 * c22 - c12 * c21)) * 3600.0
    pa = math.degrees(math.atan2(c12, c22)) % 360.0  # +y pixel axis on the sky: (xi, eta) = (CD1_2, CD2_2)
    w, h = fov_deg(scale, width, height)
    return {"ra": crval1 % 360.0, "dec": crval2, "pa_deg": round(pa, 3), "scale_arcsec_px": round(scale, 4),
            "width_deg": w, "height_deg": h, "flipped": (c11 * c22 - c12 * c21) > 0}


def polygon_area(pts: list[tuple[float, float]]) -> float:
    a = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        a += x1 * y2 - x2 * y1
    return abs(a) / 2.0


def _ccw(pts):
    a = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        a += x1 * y2 - x2 * y1
    return pts if a > 0 else pts[::-1]


def clip(subject: list[tuple[float, float]], clipper: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Sutherland-Hodgman: intersection of a polygon with a convex polygon."""
    out = _ccw(list(subject))
    cl = _ccw(list(clipper))

    def inside(p, a, b):
        return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) >= -1e-15

    def cross(p, q, a, b):
        x1, y1, x2, y2 = p[0], p[1], q[0], q[1]
        x3, y3, x4, y4 = a[0], a[1], b[0], b[1]
        den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        if den == 0:
            return q
        t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))

    for a, b in zip(cl, cl[1:] + cl[:1]):
        if not out:
            break
        inp, out = out, []
        for i, p in enumerate(inp):
            q = inp[i - 1]
            if inside(p, a, b):
                if not inside(q, a, b):
                    out.append(cross(q, p, a, b))
                out.append(p)
            elif inside(q, a, b):
                out.append(cross(q, p, a, b))
    return out


def _point_in(poly, x, y):
    inside = np.zeros_like(x, dtype=bool)
    n = len(poly)
    for i in range(n):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
        cond = ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-300) + x1)
        inside ^= cond
    return inside


def analyse(frames: list[dict], ra0: float, dec0: float, samples: int = 240) -> dict:
    """Tangent-plane polygons, pairwise overlaps (% of the smaller frame) and coverage by member count."""
    polys = {f.get("key", f["member"]): [project(r, d, ra0, dec0) for r, d in f["corners"]] for f in frames}
    pairs = []
    keys = list(polys)
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            inter = clip(polys[a], polys[b])
            area = polygon_area(inter) if len(inter) >= 3 else 0.0
            small = min(polygon_area(polys[a]), polygon_area(polys[b])) or 1.0
            pairs.append({"a": a, "b": b, "overlap_sq_deg": round(area, 5), "overlap_pct": round(100 * area / small, 1)})
    coverage = {"union_sq_deg": 0.0, "by_count": {}, "all_members_sq_deg": 0.0}
    if polys:
        allpts = np.array([p for poly in polys.values() for p in poly])
        (x0, y0), (x1, y1) = allpts.min(0), allpts.max(0)
        xs, ys = np.meshgrid(np.linspace(x0, x1, samples), np.linspace(y0, y1, samples))
        cell = (x1 - x0) * (y1 - y0) / (samples * samples)
        count = sum(_point_in(p, xs, ys).astype(int) for p in polys.values())
        coverage["union_sq_deg"] = round(float((count > 0).sum() * cell), 5)
        coverage["by_count"] = {str(k): round(float((count == k).sum() * cell), 5) for k in range(1, len(polys) + 1)}
        coverage["all_members_sq_deg"] = round(float((count == len(polys)).sum() * cell), 5)
    return {"pairs": pairs, "coverage": coverage,
            "tangent": {m: [[round(x, 5), round(y, 5)] for x, y in p] for m, p in polys.items()}}


# ---------------------------------------------------------------- background stars for the Sky view
_CATALOG = Path(__file__).with_name("bsc5_v65.json.gz")
CATALOG_CREDIT = ("Stars: Yale Bright Star Catalogue, 5th Revised Ed. (Hoffleit & Warren 1991), "
                  "via CDS/VizieR V/50 (doi:10.26093/cds/vizier). Free for scientific use with citation.")


@lru_cache(maxsize=1)
def _bsc() -> list:
    with gzip.open(_CATALOG, "rt") as f:
        return json.load(f)["stars"]


_GREEK = {"Alp": "α", "Bet": "β", "Gam": "γ", "Del": "δ", "Eps": "ε", "Zet": "ζ", "Eta": "η", "The": "θ", "Iot": "ι",
          "Kap": "κ", "Lam": "λ", "Mu": "μ", "Nu": "ν", "Xi": "ξ", "Omi": "ο", "Pi": "π", "Rho": "ρ", "Sig": "σ", "Tau": "τ",
          "Ups": "υ", "Phi": "φ", "Chi": "χ", "Psi": "ψ", "Ome": "ω"}


def pretty_name(raw: str) -> str:
    """BSC "44Iot Ori" -> "ι Ori", "41The1Ori" -> "θ¹ Ori", "42 Ori" -> "42 Ori"."""
    import re

    m = re.match(r"^(\d*)\s*([A-Z][a-z]{1,2})?(\d?)\s*([A-Z][a-z]{2})$", raw.strip())
    if not m:
        return raw.strip()
    num, bayer, sup, con = m.groups()
    if bayer and bayer in _GREEK:
        return f"{_GREEK[bayer]}{'¹²³⁴⁵⁶⁷⁸⁹'[int(sup) - 1] if sup else ''} {con}"
    return f"{num} {con}" if num else raw.strip()


def stars_near(ra0: float, dec0: float, radius_deg: float, limit: int = 400) -> list[dict]:
    """Catalog stars within radius of the center, brightest first: {ra, dec, vmag, name?}."""
    c0 = math.cos(math.radians(dec0))
    out = []
    for row in _bsc():
        ra, dec, v = row[0], row[1], row[2]
        if abs(dec - dec0) > radius_deg:
            continue
        dra = (ra - ra0 + 180) % 360 - 180
        if abs(dra * c0) > radius_deg * 1.5 + 1e-9 and abs(dec0) < 80:
            continue
        sd = math.degrees(math.acos(max(-1.0, min(1.0, math.sin(math.radians(dec)) * math.sin(math.radians(dec0))
                                                + math.cos(math.radians(dec)) * c0 * math.cos(math.radians(dra))))))
        if sd <= radius_deg:
            s = {"ra": ra, "dec": dec, "vmag": v}
            if len(row) > 3 and pretty_name(row[3]):
                s["name"] = pretty_name(row[3])
            out.append(s)
    out.sort(key=lambda s: s["vmag"])
    return out[:limit]
