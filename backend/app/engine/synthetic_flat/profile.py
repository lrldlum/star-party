"""Reusable throughput profiles and float32 FITS masters.

Profiles are keyed by camera and optical train. They are not library masters:
the FITS name starts with ``master_synth_`` so ``master_library.find_masters``
leaves them alone. Sky coordinates and network addresses are not stored.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from astropy.io import fits
from scipy import ndimage

from . import ALGORITHM_VERSION, SCHEMA_VERSION
from .cfa import normalize_pattern, split_planes
from .estimate import ALGORITHM, SyntheticFlatResult

FITS_NAME = "master_synth_flat.fits"
PROFILE_NAME = "synthetic_flat_profile.json"
RAW_FITS_NAME = "master_synth_flat_raw.fits"
ADDITIVE_FITS_NAME = "master_synth_flat_additive.fits"

_FORBIDDEN = {
    "RA", "DEC", "OBJCTRA", "OBJCTDEC", "OBJECT", "SITELAT", "SITELONG",
    "LATITUDE", "LONGITUDE", "LAT", "LON",
}
_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def scrub(meta: dict | None) -> dict:
    """Drop coordinates and anything that looks like a LAN address."""
    clean = {}
    for key, value in (meta or {}).items():
        if str(key).upper() in _FORBIDDEN:
            continue
        if isinstance(value, str) and _IP.search(value):
            continue
        clean[str(key)] = value
    return clean


def dust_features(flat: np.ndarray, pattern: str, min_depth: float = 0.04) -> list[dict]:
    """Compact dips relative to a heavy smooth of each CFA plane."""
    features = []
    for name, plane in split_planes(np.asarray(flat, dtype=np.float32), pattern).items():
        sigma = max(3.0, min(plane.shape) / 8.0)
        smooth = ndimage.gaussian_filter(plane.astype(np.float64), sigma)
        resid = plane / np.maximum(smooth, 1e-3) - 1.0
        mask = resid < -min_depth
        labeled, nlab = ndimage.label(mask)
        if not nlab:
            continue
        counts = np.bincount(labeled.ravel())
        for lab in range(1, nlab + 1):
            if counts[lab] < 8:
                continue
            comp = labeled == lab
            ys, xs = np.nonzero(comp)
            features.append({
                "plane": name,
                "cy": round(float(np.mean(ys)), 2),
                "cx": round(float(np.mean(xs)), 2),
                "depth": round(float(-np.median(resid[comp])), 4),
                "area": int(comp.sum()),
            })
    return features


def build_profile(result: SyntheticFlatResult, meta: dict | None = None) -> dict:
    meta = scrub(meta)
    features = result.dust_features or (dust_features(result.flat, result.pattern) if result.flat is not None else [])
    return {
        "schema": SCHEMA_VERSION,
        "algorithm": ALGORITHM,
        "version": ALGORITHM_VERSION,
        "confidence": result.confidence,
        "high_confidence": bool(result.high_confidence),
        "dimensionless": True,
        "darkflat_subtracted": False,
        "camera": meta.get("camera") or meta.get("instrument"),
        "telescope": meta.get("telescope"),
        "filter": meta.get("filter") or meta.get("filter_name"),
        "focus": meta.get("focus"),
        "binning": meta.get("binning", 1),
        "gain": meta.get("gain"),
        "offset_card": meta.get("offset"),
        "bayerpat": result.pattern,
        "shape": list(result.flat.shape) if result.flat is not None else None,
        "coverage": result.coverage,
        "additive": {"kind": result.additive_kind, "notes": [n for n in result.notes if "bias" in n.lower() or "dark" in n.lower()]},
        "dust_features": features,
        "device": result.device,
        "notes": list(result.notes),
        "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "fits": FITS_NAME,
        "source": "synthetic",
    }


def _flat_header(profile: dict, *, kind: str) -> fits.Header:
    header = fits.Header()
    header["IMAGETYP"] = "Master Flat"
    header["CREATOR"] = "StarParty synthetic_flat"
    header["SYNFLAT"] = True
    header["SYNVER"] = profile.get("version", ALGORITHM_VERSION)
    header["SYNALG"] = str(profile.get("algorithm", ALGORITHM))[:68]
    header["BAYERPAT"] = profile.get("bayerpat") or "RGGB"
    header["FLATSTAT"] = kind
    if profile.get("camera"):
        header["INSTRUME"] = str(profile["camera"])[:68]
    if profile.get("telescope"):
        header["TELESCOP"] = str(profile["telescope"])[:68]
    if profile.get("filter"):
        header["FILTER"] = str(profile["filter"])[:68]
    if profile.get("gain") is not None:
        header["GAIN"] = float(profile["gain"])
    if profile.get("offset_card") is not None:
        header["OFFSET"] = float(profile["offset_card"])
    header["COMMENT"] = "Dimensionless synthetic throughput" if kind == "normalized-dimensionless" else kind
    header["COMMENT"] = "Do not subtract a dark flat from normalized-dimensionless throughput"
    return header


def write_master(path: str | Path, flat: np.ndarray, profile: dict) -> Path:
    """32-bit float FITS. Already a throughput: no dark-flat subtraction on read-back."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fits.writeto(path, np.asarray(flat, dtype=np.float32), _flat_header(profile, kind="normalized-dimensionless"), overwrite=True)
    return path


def write_simulated_raw(directory: str | Path, flat: np.ndarray, additive: np.ndarray, scale: float, profile: dict) -> tuple[Path, Path]:
    """``F_raw = K * F_hat + A_flat``. The paired subtraction recovers ``F_hat``.

    ``scale`` is an exposure level in ADU, not a guessed conversion of the OFFSET card.
    """
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    raw = np.asarray(scale, dtype=np.float64) * np.asarray(flat, dtype=np.float64) + np.asarray(additive, dtype=np.float64)
    raw_path = directory / RAW_FITS_NAME
    add_path = directory / ADDITIVE_FITS_NAME
    raw_header = _flat_header(profile, kind="simulated-raw")
    raw_header["SYNRAW"] = True
    raw_header["SYNKSCL"] = float(scale)
    fits.writeto(raw_path, raw.astype(np.float32), raw_header, overwrite=True)
    add_header = fits.Header()
    add_header["IMAGETYP"] = "Master Dark"
    add_header["SYNFLAT"] = True
    add_header["FLATSTAT"] = "matching-additive"
    add_header["COMMENT"] = "Additive term paired with master_synth_flat_raw. Not a light percentile."
    fits.writeto(add_path, np.asarray(additive, dtype=np.float32), add_header, overwrite=True)
    return raw_path, add_path


def recover_throughput(raw: np.ndarray, additive: np.ndarray, pattern: str) -> np.ndarray:
    """Subtract the paired additive image and restore each CFA median to 1."""
    residual = np.asarray(raw, dtype=np.float64) - np.asarray(additive, dtype=np.float64)
    planes = split_planes(residual, pattern)
    out = np.empty(np.asarray(raw).shape, dtype=np.float32)
    from .cfa import PLANE_OFFSETS, normalize_pattern
    key = normalize_pattern(pattern)
    for name, y, x in PLANE_OFFSETS[key]:
        plane = planes[name]
        level = float(np.nanmedian(plane))
        if not np.isfinite(level) or level == 0:
            raise ValueError("simulated raw flat has no positive throughput")
        if key == "MONO":
            out[:, :] = plane / level
        else:
            out[y::2, x::2] = plane / level
    return out


def save_profile(directory: str | Path, result: SyntheticFlatResult, meta: dict | None = None) -> dict:
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    profile = build_profile(result, meta)
    if result.flat is None:
        profile["fits"] = None
    else:
        write_master(directory / FITS_NAME, result.flat, profile)
    path = directory / PROFILE_NAME
    path.write_text(json.dumps(profile, indent=2, sort_keys=True))
    return profile


def load_profile(path: str | Path) -> dict:
    path = Path(path)
    if path.is_dir():
        path = path / PROFILE_NAME
    return json.loads(path.read_text())


def detect_drift(previous: dict, current: dict, *, tol_px: float = 3.0, tol_depth: float = 0.03) -> dict:
    """Dust that moves between profiles invalidates reuse of the old throughput."""
    if previous.get("version") != current.get("version"):
        return {"drifted": True, "invalidate": True, "reason": "algorithm version changed"}
    if previous.get("camera") != current.get("camera") or previous.get("telescope") != current.get("telescope"):
        return {"drifted": True, "invalidate": True, "reason": "different camera or optical train"}
    if previous.get("bayerpat") != current.get("bayerpat") or previous.get("shape") != current.get("shape"):
        return {"drifted": True, "invalidate": True, "reason": "detector geometry changed"}
    old = list(previous.get("dust_features") or [])
    new = list(current.get("dust_features") or [])
    moves = []
    used = set()
    for feat in old:
        best = None
        for i, other in enumerate(new):
            if i in used or other.get("plane") != feat.get("plane"):
                continue
            dist = float(np.hypot(other["cy"] - feat["cy"], other["cx"] - feat["cx"]))
            if best is None or dist < best[0]:
                best = (dist, i, other)
        if best is None:
            moves.append({"plane": feat.get("plane"), "missing": True})
            continue
        used.add(best[1])
        depth_delta = abs(float(best[2]["depth"]) - float(feat["depth"]))
        if best[0] > tol_px or depth_delta > tol_depth:
            moves.append({
                "plane": feat.get("plane"), "shift_px": round(best[0], 2),
                "depth_delta": round(depth_delta, 4),
            })
    drifted = bool(moves) or abs(len(new) - len(old)) > 0 and not old
    if moves:
        return {"drifted": True, "invalidate": True, "reason": "dust feature moved or changed depth", "features": moves}
    return {"drifted": False, "invalidate": False, "reason": "dust features match", "features": []}
