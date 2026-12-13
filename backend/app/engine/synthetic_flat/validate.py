"""Compare a synthetic throughput with a real dark-flat-calibrated master.

Real flats are reduced by ``CalibrationSet.build`` after ``master_library.match``
accepts the dark flat (exposure, gain, offset, temperature, camera, geometry).
This module does not reimplement that subtraction. A folder with no frames
reports ``needs_real_data``. Nothing here is labeled as proof on the owner's
sky until a real folder is supplied and the metrics are read as such.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from astropy.io import fits

from ..calibration import CalibrationSet, combine
from ..master_library import frame_meta, match
from .additive import AdditiveModel, from_master_dark
from .cfa import split_planes
from .estimate import Frame, estimate
from .profile import scrub

# Experimental goals from issue #86. They are gates for generated data, not a claim about real sky.
GOAL_MEDIAN_ABS_REL = 0.01
GOAL_CORNER_DELTA = 0.02
GOAL_DUST_DELTA = 0.02
GOAL_PHOTOMETRY = 0.02
GOAL_DIFFUSE = 0.05


class SyntheticFlatError(ValueError):
    """Raised when a dimensionless throughput would be dark-flat subtracted."""


def apply_throughput(light: np.ndarray, additive, flat: np.ndarray, *, dimensionless: bool = True) -> np.ndarray:
    """``(L - A) / F``. Negative results are kept. ``F`` is not clipped into a fake bias."""
    if not dimensionless:
        raise SyntheticFlatError("only a dimensionless throughput can be applied without a paired dark flat")
    image = np.asarray(light, dtype=np.float64) - np.asarray(additive, dtype=np.float64)
    throughput = np.asarray(flat, dtype=np.float64)
    if throughput.shape != image.shape:
        raise SyntheticFlatError(f"throughput is {throughput.shape}, light is {image.shape}")
    return (image / throughput).astype(np.float32)


def refuse_darkflat_on_throughput(flat_meta: dict) -> None:
    """Synthetic ``F_hat`` must not take a dark-flat subtraction."""
    status = str(flat_meta.get("FLATSTAT") or flat_meta.get("flatstat") or "")
    dimensionless = bool(flat_meta.get("dimensionless") or flat_meta.get("SYNFLAT") or status == "normalized-dimensionless")
    if dimensionless and flat_meta.get("subtract_darkflat"):
        raise SyntheticFlatError(
            "refusing to subtract a dark flat from dimensionless synthetic throughput"
        )
    if dimensionless and status == "normalized-dimensionless" and flat_meta.get("subtract_darkflat"):
        raise SyntheticFlatError(
            "refusing to subtract a dark flat from dimensionless synthetic throughput"
        )


def corner_center_ratio(flat: np.ndarray, pattern: str = "RGGB") -> float:
    planes = split_planes(flat, pattern)
    name = "G1" if "G1" in planes else next(iter(planes))
    plane = np.asarray(planes[name], dtype=np.float64)
    h, w = plane.shape
    k = max(2, min(h, w) // 10)
    cy, cx = h // 2, w // 2
    center = float(np.median(plane[cy - k:cy + k, cx - k:cx + k]))
    corners = np.concatenate([
        plane[:k, :k].ravel(), plane[:k, -k:].ravel(),
        plane[-k:, :k].ravel(), plane[-k:, -k:].ravel(),
    ])
    return float(np.median(corners) / center) if center else float("nan")


def median_abs_rel(estimate_flat: np.ndarray, truth: np.ndarray) -> float:
    est = np.asarray(estimate_flat, dtype=np.float64)
    ref = np.asarray(truth, dtype=np.float64)
    return float(np.median(np.abs(est - ref) / np.maximum(np.abs(ref), 1e-3)))


def dust_depth(flat: np.ndarray, center_xy: tuple[float, float], radius: float, width: float) -> float:
    """Fractional dip of the donut against the local continuum, not against 1.

    Vignetting already moves the local level, so a depth measured from unity
    mixes the two. The annulus just outside the ring is the continuum.
    """
    h, w = flat.shape
    yy, xx = np.mgrid[0:h, 0:w]
    dist = np.hypot(xx - center_xy[0], yy - center_xy[1])
    half = max(width, 1.0)
    ring = np.abs(dist - radius) <= half
    outer = (np.abs(dist - radius) > half * 2.5) & (np.abs(dist - radius) < half * 6.0)
    if not np.any(ring) or not np.any(outer):
        return float("nan")
    continuum = float(np.median(np.asarray(flat)[outer]))
    if continuum <= 0:
        return float("nan")
    return float(1.0 - np.median(np.asarray(flat)[ring]) / continuum)


def score_against_truth(estimated: np.ndarray, truth: np.ndarray, *, dust=None, pattern: str = "RGGB") -> dict:
    out = {
        "data_origin": "synthetic",
        "median_abs_rel": median_abs_rel(estimated, truth),
        "corner_ratio_estimate": corner_center_ratio(estimated, pattern),
        "corner_ratio_truth": corner_center_ratio(truth, pattern),
    }
    out["vignetting_residual"] = abs(out["corner_ratio_estimate"] - out["corner_ratio_truth"])
    out["corner_within_2pp"] = out["vignetting_residual"] <= GOAL_CORNER_DELTA
    out["median_abs_rel_within_1pct"] = out["median_abs_rel"] <= GOAL_MEDIAN_ABS_REL
    if dust is not None:
        cx, cy, radius, width = dust[:4]
        out["dust_depth_estimate"] = dust_depth(estimated, (cx, cy), radius, width)
        out["dust_depth_truth"] = dust_depth(truth, (cx, cy), radius, width)
        out["donut_residual"] = abs(out["dust_depth_estimate"] - out["dust_depth_truth"])
        out["dust_within_2pp"] = out["donut_residual"] <= GOAL_DUST_DELTA
    return out


def color_ratios(image: np.ndarray, pattern: str = "RGGB") -> dict:
    planes = {name: float(np.nanmedian(plane)) for name, plane in split_planes(image, pattern).items()}
    green = planes.get("G1", 0.0) + planes.get("G2", 0.0)
    green = green / (2.0 if "G1" in planes and "G2" in planes else 1.0)
    return {
        "planes": planes,
        "R_over_G": planes.get("R", float("nan")) / green if green else float("nan"),
        "B_over_G": planes.get("B", float("nan")) / green if green else float("nan"),
    }


def _read(path: Path) -> tuple[np.ndarray, fits.Header]:
    with fits.open(path) as hdul:
        data = np.asarray(hdul[0].data, dtype=np.float32)
        header = hdul[0].header.copy()
    return data, header


def _collect(folder: Path, names: tuple[str, ...]) -> list[Path]:
    files = []
    for name in names:
        direct = folder / name
        if direct.is_dir():
            files.extend(sorted(p for p in direct.iterdir() if p.suffix.lower() in {".fits", ".fit"}))
    if files:
        return files
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in {".fits", ".fit"})


def darkflats_match_flats(flat_headers, darkflat_headers) -> tuple[bool, str]:
    """Same rule the library uses to subtract a flat dark from a flat."""
    if not flat_headers or not darkflat_headers:
        return False, "missing flat or dark flat"
    light = frame_meta(flat_headers[0])
    for header in darkflat_headers:
        reason = match("darkflat", frame_meta(header), light)
        if reason:
            return False, reason
    return True, ""


def reference_master(flat_paths: list[Path], darkflat_paths: list[Path]) -> dict:
    """Real reference ``F_ref`` via the production dark-flat calibration path."""
    flat_headers = [fits.getheader(p) for p in flat_paths]
    dark_headers = [fits.getheader(p) for p in darkflat_paths]
    ok, reason = darkflats_match_flats(flat_headers, dark_headers)
    if not ok:
        return {"flat": None, "matched": False, "reason": reason, "notes": [f"dark flat not applied: {reason}"]}
    cal = CalibrationSet.build(flats=[str(p) for p in flat_paths], dark_flats=[str(p) for p in darkflat_paths], bayer=True)
    return {
        "flat": cal.flat,
        "matched": True,
        "reason": "",
        "notes": list(cal.notes),
        "darkflat": cal.darkflat,
    }


def _matching_dark(light_header, dark_paths: list[Path]) -> AdditiveModel | None:
    if not dark_paths:
        return None
    light = frame_meta(light_header)
    accepted = []
    for path in dark_paths:
        header = fits.getheader(path)
        if match("dark", frame_meta(header), light) is None:
            accepted.append(path)
    if not accepted:
        return None
    images = [fits.getdata(p).astype(np.float32) for p in accepted]
    return from_master_dark(combine(images), note=f"measured master dark from {len(images)} matched frames")


def _dithers(folder: Path, n: int) -> list[tuple[float, float]] | None:
    path = folder / "dithers.json"
    if not path.exists():
        return None
    payload = json.loads(path.read_text())
    rows = payload.get("dithers", payload if isinstance(payload, list) else None)
    if not isinstance(rows, list) or len(rows) != n:
        return None
    out = []
    for row in rows:
        if "dy" not in row or "dx" not in row:
            return None
        out.append((float(row["dy"]), float(row["dx"])))
    return out


def validate_directory(folder: str | Path, *, confirm_real: bool = False) -> dict:
    """Run the comparison the issue asks for. Missing inputs are ``needs_real_data``.

    ``confirm_real`` does not invent a pass. It only records that the caller
    says the folder is on-sky data. Targets are still reported as numbers.
    """
    folder = Path(folder)
    report = {
        "status": "needs_real_data",
        "data_origin": "missing",
        "real_data_passed": False,
        "claim": "not validated on real data",
        "blocked": [],
        "metrics": {},
        "notes": [],
    }
    if not folder.is_dir():
        report["blocked"].append("folder does not exist")
        report["notes"].append("acceptance items that need the owner's lights, flats and dark flats are blocked")
        return report
    lights = _collect(folder / "lights", ("lights",)) if (folder / "lights").is_dir() else []
    flats = _collect(folder / "flats", ("flats",)) if (folder / "flats").is_dir() else []
    darkflats = _collect(folder / "darkflats", ("darkflats",)) if (folder / "darkflats").is_dir() else []
    darks = _collect(folder / "darks", ("darks",)) if (folder / "darks").is_dir() else []
    if not lights or not flats or not darkflats:
        report["blocked"].append("need lights/, flats/ and darkflats/ FITS")
        report["notes"].append("no real ASIAIR set was mounted; metrics were not invented")
        return report
    origin_marker = (folder / "SYNTHETIC_ORIGIN").exists()
    report["data_origin"] = "synthetic" if origin_marker else ("real_unconfirmed" if not confirm_real else "real")
    if report["data_origin"] != "real":
        report["claim"] = "synthetic or unconfirmed folder; not a claim that the algorithm works on real sky"
    dithers = _dithers(folder, len(lights))
    if dithers is None:
        report["status"] = "blocked"
        report["blocked"].append("dithers.json with per-light dy, dx pixel offsets is required; RA/Dec are not read")
        return report
    light_arrays = [_read(p) for p in lights]
    additive = _matching_dark(light_arrays[0][1], darks)
    if additive is None:
        report["notes"].append("no exposure-matched light dark; additive term left to the lights-only rules")
    pattern = str(light_arrays[0][1].get("BAYERPAT") or "RGGB")
    frames = []
    for (data, header), shift in zip(light_arrays, dithers):
        frames.append(Frame(
            data=data,
            dither_yx=shift,
            exptime=float(header.get("EXPTIME") or header.get("EXPOSURE") or 0.0),
            gain=_num(header, "GAIN"),
            offset=_num(header, "OFFSET"),
            temperature=_num(header, "CCD-TEMP"),
            instrument=header.get("INSTRUME"),
            telescope=header.get("TELESCOP"),
            filter_name=header.get("FILTER"),
            focus=_num(header, "FOCUSPOS") or _num(header, "FOCPOS"),
            binning=int(header.get("XBINNING") or 1),
            pattern=pattern,
        ))
    result = estimate(frames, pattern=pattern, additive=additive)
    reference = reference_master(flats, darkflats)
    report["status"] = "compared" if result.flat is not None and reference.get("flat") is not None else "blocked"
    report["confidence"] = result.confidence
    report["notes"].extend(result.notes)
    report["notes"].extend(reference.get("notes") or [])
    if reference.get("flat") is None:
        report["blocked"].append(reference.get("reason") or "reference flat unavailable")
    metrics = {}
    if result.flat is not None and reference.get("flat") is not None:
        metrics = score_against_truth(result.flat, reference["flat"], pattern=pattern)
        metrics["color_ratios_synthetic"] = color_ratios(result.flat, pattern)
        metrics["color_ratios_reference"] = color_ratios(reference["flat"], pattern)
        # Star leakage and nebulosity need a known scene. A real folder does not carry one.
        metrics["star_leakage"] = None
        metrics["nebulosity_preservation"] = None
        report["blocked"].append("star leakage needs a source mask that was not in the folder")
        report["blocked"].append("nebulosity preservation needs an injected extended source; not measured on this folder")
    report["metrics"] = metrics
    report["real_data_passed"] = False
    if report["data_origin"] == "synthetic":
        report["claim"] = "generated-data comparison only"
    scrub({"ignored": "ok"})  # keep the scrubber referenced for callers that pass headers
    return report


def _num(header, key):
    if key not in header:
        return None
    try:
        value = float(header[key])
    except (TypeError, ValueError):
        return None
    return value if np.isfinite(value) else None


def acceptance_rows(synthetic_results: dict, *, real_folder_ran: bool) -> list[dict]:
    """One row per issue #86 acceptance item. ``real_folder_ran`` is never implied."""
    rows = []
    for key, label in (
        ("known_offset_dark", "known offset and dark current"),
        ("matched_darkflat_exposure", "different flat exposure requires a matched dark flat"),
        ("illumination_gradients", "illumination gradients versus unconditional plane subtraction"),
        ("cfa_planes", "four Bayer planes independently"),
        ("off_center_vignetting", "off-center vignetting within 2 percentage points"),
        ("dust", "dust depth within 2 percentage points"),
        ("no_dither", "no dither fails closed"),
        ("small_dither", "small dither is provisional vignetting only"),
        ("large_dither", "large dither median |dF|/F < 1%"),
        ("nebulosity", "injected large-scale nebulosity survives within 5%"),
        ("full_field", "full-field nebulosity abstains"),
        ("gain_offset_mismatch", "gain or offset mismatch is refused"),
        ("double_subtraction", "no dark-flat subtraction from dimensionless F; negatives kept"),
        ("fits_roundtrip", "float32 FITS roundtrip and simulated raw recovery"),
        ("synthetic_plus_dark", "synthetic flat allowed beside a real dark"),
        ("insufficient_coverage", "insufficient coverage fails closed"),
        ("profile_drift", "profile versioning and dust-drift invalidation"),
        ("color_ratios", "per-channel color ratios within 2%"),
        ("photometry_leakage", "stellar flux bias < 2% and limited star leakage"),
        ("gpu_memory", "CPU fallback and tiled memory bound"),
        ("flag_off", "disabled by default and not on the live stack path"),
    ):
        row = synthetic_results.get(key) or {"result": "failed", "detail": "not run"}
        rows.append({"id": key, "test": label, "result": row["result"], "detail": row.get("detail", ""), "data": "synthetic"})
    rows.append({
        "id": "real_asiair_folder",
        "test": "real ASIAIR lights, flats and matched dark flats",
        "result": "passed" if real_folder_ran else "needs_real_data",
        "detail": "owner frames were not in this environment" if not real_folder_ran else "see harness report",
        "data": "real" if real_folder_ran else "missing",
    })
    return rows
