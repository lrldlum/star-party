"""A small Gaia DR3 cone, cached on the host.

The catalog is ESA's public Gaia DR3 release (free to use; cite Gaia DR3).
This module copies no catalog files into the repo. The first request for a
field uses the ESA TAP service. Later requests read the npz cache and do not
use the network. The standard library does the HTTP call. There is no new
package.
"""

from __future__ import annotations
from ..atomic_io import atomic_replace

import json
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

TAP_URL = "https://gea.esac.esa.int/tap-server/tap/sync"
_TIMEOUT_S = 8.0


def cache_path(cache_dir: Path, ra: float, dec: float, radius_deg: float) -> Path:
    name = f"gaia_{ra:.3f}_{dec:.3f}_{radius_deg:.3f}.npz"
    return Path(cache_dir) / name


def load_cached(cache_dir: Path, ra: float, dec: float, radius_deg: float) -> dict | None:
    path = cache_path(cache_dir, ra, dec, radius_deg)
    if not path.is_file():
        return None
    try:
        with np.load(path) as z:
            return {"ra": np.array(z["ra"], dtype=np.float64, copy=True),
                    "dec": np.array(z["dec"], dtype=np.float64, copy=True),
                    "bp_rp": np.array(z["bp_rp"], dtype=np.float64, copy=True)}
    except (OSError, ValueError, KeyError):
        return None


def _save(cache_dir: Path, ra: float, dec: float, radius_deg: float, rows: dict) -> dict:
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_path(cache_dir, ra, dec, radius_deg)
    tmp = path.with_suffix(".tmp.npz")
    np.savez(tmp, ra=rows["ra"], dec=rows["dec"], bp_rp=rows["bp_rp"])
    atomic_replace(tmp, path)
    return rows


def _query(ra: float, dec: float, radius_deg: float) -> dict | None:
    radius_deg = float(np.clip(radius_deg, 0.02, 1.5))
    adql = (
        "SELECT TOP 400 ra, dec, bp_rp FROM gaiadr3.gaia_source "
        f"WHERE CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', {ra:.6f}, {dec:.6f}, {radius_deg:.4f})) = 1 "
        "AND bp_rp IS NOT NULL AND phot_g_mean_mag < 18"
    )
    body = urllib.parse.urlencode({
        "REQUEST": "doQuery",
        "LANG": "ADQL",
        "FORMAT": "json",
        "QUERY": adql,
    }).encode()
    req = urllib.request.Request(TAP_URL, data=body, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT_S) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None
    data = payload.get("data") if isinstance(payload, dict) else None
    if not data:
        return {"ra": np.zeros(0), "dec": np.zeros(0), "bp_rp": np.zeros(0)}
    ra_v, dec_v, colour = [], [], []
    for row in data:
        try:
            ra_v.append(float(row[0]))
            dec_v.append(float(row[1]))
            colour.append(float(row[2]))
        except (TypeError, ValueError, IndexError):
            continue
    return {"ra": np.asarray(ra_v), "dec": np.asarray(dec_v), "bp_rp": np.asarray(colour)}


def cone(ra: float, dec: float, radius_deg: float, cache_dir: Path, *, network: bool = True) -> dict | None:
    """Stars in a cone. Cache first. Network only on a miss, and only when allowed."""
    cached = load_cached(cache_dir, ra, dec, radius_deg)
    if cached is not None:
        return cached
    if not network:
        return None
    fresh = _query(ra, dec, radius_deg)
    if fresh is None:
        return None
    return _save(cache_dir, ra, dec, radius_deg, fresh)
