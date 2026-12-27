"""Project offline catalog objects onto a live stack using WCS or a pointing fallback.

Coordinates in the response are normalized ``(x, y)`` in ``[0, 1]`` on the
displayed stack image: ``(0, 0)`` is the top-left of the preview JPEG, which
is written from the master array with row 0 at the top (FITS pixel y = 1).

WCS status:
  plate-solved  master FITS, reference-sub FITS, stored header WCS, or a posted solve
  approximate   target / mount RA-Dec + pixel scale + rotation, no full WCS yet
  unavailable   not enough geometry to place objects

The catalog is the bundled OpenNGC/SIMBAD deep-sky list plus named Yale BSC
stars. Nothing here talks to the network.
"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from astropy.io import fits
from astropy.wcs import WCS

from .sky import project as tangent_project
from .sky import stars_near

# Notable groups the live overlay should find when they fall in frame.
MARKARIAN_CHAIN = (
    "M84", "M86", "NGC 4435", "NGC 4438", "NGC 4458", "NGC 4461",
    "NGC 4473", "NGC 4477", "NGC 4479",
)
ANDROMEDA_GROUP = ("M31", "M32", "M110")
BODE_GROUP = ("M81", "M82")

_GALAXY_TYPES = {
    "galaxy", "galaxy pair", "galaxy triplet", "galaxy group",
    "interacting galaxies",
}
_SKIP_TYPES = {"duplicate", "non-existent", "not found"}


def _finite(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def make_tan_wcs(
    ra: float,
    dec: float,
    *,
    width: int,
    height: int,
    scale_arcsec_px: float,
    pa_deg: float = 0.0,
    crpix: tuple[float, float] | None = None,
    flipped: bool = False,
) -> WCS:
    """North-up TAN WCS. ``pa_deg`` is the +Y pixel axis, degrees east of north.

    Default CD matches ``sky.from_wcs`` / ``sky.corners``: east is left, north is
    up when PA is 0. ``flipped`` mirrors the X axis (east right).
    """
    if width <= 0 or height <= 0:
        raise ValueError("image size must be positive")
    scale = float(scale_arcsec_px) / 3600.0
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("pixel scale must be positive")
    theta = math.radians(float(pa_deg) % 360.0)
    sign = 1.0 if flipped else -1.0
    cd11 = sign * scale * math.cos(theta)
    cd12 = scale * math.sin(theta)
    cd21 = -sign * scale * math.sin(theta)
    cd22 = scale * math.cos(theta)
    wcs = WCS(naxis=2)
    wcs.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    wcs.wcs.crval = [float(ra) % 360.0, float(dec)]
    wcs.wcs.crpix = list(crpix) if crpix else [(width + 1) / 2.0, (height + 1) / 2.0]
    wcs.wcs.cd = [[cd11, cd12], [cd21, cd22]]
    return wcs


def wcs_from_header_dict(payload: dict | None, width: int, height: int) -> WCS | None:
    """Build a TAN WCS from the engine's stored header ``wcs`` dict."""
    if not isinstance(payload, dict):
        return None
    ra = _finite(payload.get("crval1"))
    dec = _finite(payload.get("crval2"))
    cd = payload.get("cd")
    if ra is None or dec is None or not cd:
        return None
    try:
        cd11, cd12 = float(cd[0][0]), float(cd[0][1])
        cd21, cd22 = float(cd[1][0]), float(cd[1][1])
    except (TypeError, ValueError, IndexError):
        return None
    if not all(math.isfinite(v) for v in (cd11, cd12, cd21, cd22)):
        return None
    if abs(cd11 * cd22 - cd12 * cd21) < 1e-20:
        return None
    crpix1 = _finite(payload.get("crpix1")) or (width + 1) / 2.0
    crpix2 = _finite(payload.get("crpix2")) or (height + 1) / 2.0
    wcs = WCS(naxis=2)
    wcs.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    wcs.wcs.crval = [ra % 360.0, dec]
    wcs.wcs.crpix = [crpix1, crpix2]
    wcs.wcs.cd = [[cd11, cd12], [cd21, cd22]]
    return wcs


def wcs_from_fits(path: str | Path) -> tuple[WCS, int, int] | None:
    """Read a celestial TAN WCS and image size from a FITS file, or None."""
    try:
        header = fits.getheader(path)
    except (OSError, ValueError, fits.verify.VerifyError):
        return None
    width = int(header.get("NAXIS1") or 0)
    height = int(header.get("NAXIS2") or 0)
    if width <= 0 or height <= 0:
        return None
    if not all(key in header for key in ("CRVAL1", "CRVAL2")):
        return None
    if "CD1_1" not in header and "CDELT1" not in header:
        return None
    try:
        wcs = WCS(header).celestial
        if not wcs.has_celestial:
            return None
        return wcs, width, height
    except Exception:
        stored = None
        try:
            from .fitsio import _wcs
            stored = _wcs(header)
        except Exception:
            stored = None
        if stored:
            stored["crpix1"] = float(header.get("CRPIX1") or (width + 1) / 2.0)
            stored["crpix2"] = float(header.get("CRPIX2") or (height + 1) / 2.0)
            built = wcs_from_header_dict(stored, width, height)
            if built is not None:
                return built, width, height
        return None


def world_to_pixel(wcs: WCS, ra: float, dec: float) -> tuple[float, float] | None:
    """Sky -> 0-indexed pixel (x right, y down the array / preview)."""
    try:
        x, y = wcs.world_to_pixel_values(float(ra), float(dec))
        x, y = float(x), float(y)
    except Exception:
        return None
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    return x, y


def pixel_to_normalized(x: float, y: float, width: int, height: int) -> tuple[float, float]:
    """0-indexed pixel center -> normalized preview coordinates in about [0, 1]."""
    return (float(x) + 0.5) / float(width), (float(y) + 0.5) / float(height)


def tangent_plane_pixel(
    ra: float,
    dec: float,
    *,
    ra0: float,
    dec0: float,
    width: int,
    height: int,
    scale_arcsec_px: float,
    pa_deg: float = 0.0,
    flipped: bool = False,
) -> tuple[float, float] | None:
    """Gnomonic fallback: RA/Dec -> 0-indexed pixel using center, scale, PA."""
    try:
        wcs = make_tan_wcs(
            ra0, dec0, width=width, height=height,
            scale_arcsec_px=scale_arcsec_px, pa_deg=pa_deg, flipped=flipped,
        )
    except ValueError:
        return None
    # Keep the documented tangent-plane helper in the path so tests can
    # compare against sky.project independently of astropy internals.
    xi, eta = tangent_project(ra, dec, ra0, dec0)
    if not (math.isfinite(xi) and math.isfinite(eta)):
        return None
    cd = wcs.wcs.cd
    det = float(cd[0][0] * cd[1][1] - cd[0][1] * cd[1][0])
    if abs(det) < 1e-20:
        return None
    dx = (cd[1][1] * xi - cd[0][1] * eta) / det
    dy = (-cd[1][0] * xi + cd[0][0] * eta) / det
    crpix1, crpix2 = float(wcs.wcs.crpix[0]), float(wcs.wcs.crpix[1])
    # FITS 1-indexed -> 0-indexed numpy / preview pixels.
    return (crpix1 + dx) - 1.0, (crpix2 + dy) - 1.0


def _pixel_scale_arcsec(wcs: WCS) -> float:
    cd = wcs.pixel_scale_matrix
    sx = math.hypot(float(cd[0][0]), float(cd[1][0]))
    sy = math.hypot(float(cd[0][1]), float(cd[1][1]))
    return 0.5 * (sx + sy) * 3600.0


def _fov_radius_deg(wcs: WCS, width: int, height: int) -> float:
    scale = _pixel_scale_arcsec(wcs) / 3600.0
    return 0.5 * math.hypot(width, height) * scale + 0.15


def _in_bounds(x: float, y: float, width: int, height: int, pad_px: float = 0.0) -> bool:
    return (-pad_px <= x <= width - 1 + pad_px) and (-pad_px <= y <= height - 1 + pad_px)


def _designation(row: dict) -> str:
    ids = [str(i).strip() for i in (row.get("ids") or []) if str(i).strip()]
    messier = next((i for i in ids if i.upper().startswith("M ") or (i.upper().startswith("M") and i[1:2].isdigit())), None)
    if messier:
        return messier.replace("M ", "M", 1) if messier.startswith("M ") else messier
    return ids[0] if ids else "object"


def _catalog_kind(row: dict) -> str:
    ids = " ".join(str(i) for i in (row.get("ids") or []))
    compact = ids.upper().replace(" ", "")
    if compact.startswith("M") and any(ch.isdigit() for ch in compact[:4]):
        return "messier"
    if "NGC" in compact:
        return "ngc"
    if compact.startswith("IC") or " IC" in ids.upper():
        return "ic"
    return "deep-sky"


def _is_galaxy(row: dict) -> bool:
    kind = str(row.get("type") or "").strip().lower()
    return kind in _GALAXY_TYPES or "galaxy" in kind


def _prominence(kind: str, magnitude: float | None, major_arcmin: float | None, named: bool) -> float:
    mag = 12.0 if magnitude is None else float(magnitude)
    size = 0.0 if not major_arcmin else float(major_arcmin)
    base = {"messier": 1000.0, "ngc": 620.0, "ic": 540.0, "deep-sky": 480.0, "star": 360.0}.get(kind, 400.0)
    if named:
        base += 80.0
    return base + max(0.0, 18.0 - mag) * 8.0 + min(size, 180.0) * 0.6


@lru_cache(maxsize=1)
def _deep_sky_rows() -> list[dict]:
    from ..pipeline.targets import _rows
    return list(_rows())


def lookup_catalog(query: str) -> dict | None:
    """Offline catalog card for tests and callers (M31, NGC 224, Andromeda, ...)."""
    from ..pipeline.targets import resolve
    return resolve(query)


def catalog_objects_near(ra: float, dec: float, radius_deg: float) -> list[dict]:
    """Deep-sky rows within ``radius_deg``, skipping duplicates and empty positions."""
    out = []
    cos_dec = math.cos(math.radians(dec))
    for row in _deep_sky_rows():
        kind = str(row.get("type") or "").strip().lower()
        if kind in _SKIP_TYPES:
            continue
        obj_ra, obj_dec = _finite(row.get("ra")), _finite(row.get("dec"))
        if obj_ra is None or obj_dec is None:
            continue
        if abs(obj_dec - dec) > radius_deg:
            continue
        dra = (obj_ra - ra + 180.0) % 360.0 - 180.0
        if abs(dra * cos_dec) > radius_deg * 1.6 + 1e-9 and abs(dec) < 80:
            continue
        sep = math.degrees(math.acos(max(-1.0, min(1.0,
            math.sin(math.radians(obj_dec)) * math.sin(math.radians(dec))
            + math.cos(math.radians(obj_dec)) * math.cos(math.radians(dec)) * math.cos(math.radians(dra))))))
        if sep <= radius_deg:
            out.append(row)
    return out


def _keep_deep_sky(row: dict) -> bool:
    kind = _catalog_kind(row)
    if kind in {"messier", "ngc", "ic"}:
        mag = _finite(row.get("magnitude"))
        size = _finite(row.get("major_arcmin")) or 0.0
        if kind == "messier":
            return True
        if mag is None:
            return size >= 1.0 or bool(row.get("common") or row.get("names"))
        if _is_galaxy(row):
            return mag <= 14.0 or size >= 1.2
        return mag <= 12.5 or size >= 2.0
    return bool(row.get("common") or row.get("names"))


def _ellipse_norm(major_arcmin, minor_arcmin, scale_arcsec_px: float, width: int, height: int) -> dict | None:
    major = _finite(major_arcmin)
    if not major or major <= 0 or scale_arcsec_px <= 0:
        return None
    minor = _finite(minor_arcmin) or major
    rx = (major * 60.0 / scale_arcsec_px) / (2.0 * width)
    ry = (minor * 60.0 / scale_arcsec_px) / (2.0 * height)
    if rx <= 0 or ry <= 0:
        return None
    return {"rx": round(rx, 6), "ry": round(ry, 6), "pa_deg": 0.0}


def _label_for(designation: str, common: str | None) -> str:
    if common and common.lower() not in designation.lower():
        return f"{designation}  {common}"
    return designation


def project_objects(
    wcs: WCS,
    width: int,
    height: int,
    *,
    include_stars: bool = True,
    limit: int = 80,
) -> list[dict]:
    """Catalog objects whose projected position falls in the frame, ranked."""
    ra0, dec0 = [float(v) for v in wcs.wcs.crval]
    radius = _fov_radius_deg(wcs, width, height)
    scale = _pixel_scale_arcsec(wcs)
    ranked: list[dict] = []

    for row in catalog_objects_near(ra0, dec0, radius):
        if not _keep_deep_sky(row):
            continue
        pix = world_to_pixel(wcs, float(row["ra"]), float(row["dec"]))
        if pix is None:
            continue
        x, y = pix
        ellipse = _ellipse_norm(row.get("major_arcmin"), row.get("minor_arcmin"), scale, width, height)
        pad = 0.0
        if ellipse:
            pad = max(ellipse["rx"] * width, ellipse["ry"] * height)
        if not _in_bounds(x, y, width, height, pad_px=pad):
            continue
        nx, ny = pixel_to_normalized(x, y, width, height)
        designation = _designation(row)
        common = row.get("common")
        kind = _catalog_kind(row)
        mag = _finite(row.get("magnitude"))
        item = {
            "id": designation,
            "catalog_id": designation,
            "name": common or designation,
            "common_name": common,
            "type": row.get("type") or kind,
            "kind": kind,
            "ra": round(float(row["ra"]), 6),
            "dec": round(float(row["dec"]), 6),
            "x": round(nx, 6),
            "y": round(ny, 6),
            "magnitude": None if mag is None else round(mag, 2),
            "major_arcmin": _finite(row.get("major_arcmin")),
            "minor_arcmin": _finite(row.get("minor_arcmin")),
            "ellipse": ellipse,
            "label": _label_for(designation, common),
            "prominence": round(_prominence(kind, mag, _finite(row.get("major_arcmin")), bool(common)), 2),
        }
        ranked.append(item)

    if include_stars:
        for star in stars_near(ra0, dec0, min(radius, 8.0), limit=80):
            name = star.get("name")
            if not name or float(star.get("vmag") or 99) > 6.2:
                continue
            pix = world_to_pixel(wcs, float(star["ra"]), float(star["dec"]))
            if pix is None:
                continue
            x, y = pix
            if not _in_bounds(x, y, width, height, pad_px=2):
                continue
            nx, ny = pixel_to_normalized(x, y, width, height)
            mag = float(star["vmag"])
            ranked.append({
                "id": name,
                "catalog_id": name,
                "name": name,
                "common_name": name,
                "type": "star",
                "kind": "star",
                "ra": round(float(star["ra"]), 6),
                "dec": round(float(star["dec"]), 6),
                "x": round(nx, 6),
                "y": round(ny, 6),
                "magnitude": round(mag, 2),
                "major_arcmin": None,
                "minor_arcmin": None,
                "ellipse": None,
                "label": name,
                "prominence": round(_prominence("star", mag, None, True), 2),
            })

    ranked.sort(key=lambda item: (-item["prominence"], item["catalog_id"]))
    return _declutter(ranked[: max(limit * 2, limit)], width, height)[:limit]


def _declutter(objects: list[dict], width: int, height: int) -> list[dict]:
    """Keep higher-prominence labels; flag collisions so the client can hide text."""
    placed: list[tuple[float, float, float]] = []
    out = []
    for index, item in enumerate(objects):
        x_px = item["x"] * width
        y_px = item["y"] * height
        radius = 18.0
        if item.get("ellipse"):
            radius = max(radius, item["ellipse"]["rx"] * width, item["ellipse"]["ry"] * height)
        collide = None
        show = True
        for px, py, pr in placed:
            if math.hypot(x_px - px, y_px - py) < max(22.0, 0.55 * (radius + pr)):
                show = False
                collide = True
                break
        if show:
            placed.append((x_px, y_px, radius))
        hinted = dict(item)
        hinted["rank"] = index + 1
        hinted["show_label"] = show
        hinted["declutter"] = {
            "priority": index + 1,
            "collision": bool(collide),
            "min_sep_px": 22,
        }
        out.append(hinted)
    return out


def _scale_from_session(session) -> tuple[float | None, str]:
    from .quality_weights import pixel_scale_arcsec

    ref = session.m.get("reference") or {}
    sub = (session.m.get("subs") or {}).get(ref.get("sub") or "")
    if sub:
        scale, source = pixel_scale_arcsec(sub)
        if scale:
            return scale, source
    for rec in (session.m.get("subs") or {}).values():
        if rec.get("status") == "accepted":
            scale, source = pixel_scale_arcsec(rec)
            if scale:
                return scale, source
    return None, "none"


def _pointing_from_session(session) -> tuple[float, float] | None:
    guard = session.m.get("target_guard") or {}
    ra, dec = _finite(guard.get("ra")), _finite(guard.get("dec"))
    if ra is not None and dec is not None:
        return ra % 360.0, dec
    sky = None
    try:
        sky = session.sky()
    except Exception:
        sky = None
    center = (sky or {}).get("center") if isinstance(sky, dict) else None
    if center and _finite(center.get("ra")) is not None and _finite(center.get("dec")) is not None:
        return float(center["ra"]) % 360.0, float(center["dec"])
    for rec in (session.m.get("subs") or {}).values():
        header = rec.get("header") or {}
        ra, dec = _finite(header.get("ra")), _finite(header.get("dec"))
        if ra is not None and dec is not None:
            return ra % 360.0, dec
    return None


def resolve_stack_wcs(session) -> dict:
    """Pick the best WCS / fallback for the live stack and report its status."""
    ref = session.m.get("reference") or {}
    shape = ref.get("shape") or []
    height = int(shape[0]) if len(shape) >= 2 else 0
    width = int(shape[1]) if len(shape) >= 2 else 0
    ref_sub_id = ref.get("sub")
    rec = (session.m.get("subs") or {}).get(ref_sub_id or "") or {}
    header = rec.get("header") or {}
    if width <= 0 or height <= 0:
        width = int(header.get("width") or 0)
        height = int(header.get("height") or 0)

    master = Path(session.root) / "outputs" / "master.fits"
    if master.is_file():
        found = wcs_from_fits(master)
        if found:
            wcs, mw, mh = found
            return {
                "wcs": wcs, "width": mw, "height": mh,
                "status": "plate-solved", "approximate": False,
                "source": "master-wcs",
            }

    if ref_sub_id:
        raw = Path(session.root) / "raw" / f"{ref_sub_id}.fits"
        if raw.is_file():
            found = wcs_from_fits(raw)
            if found:
                wcs, rw, rh = found
                return {
                    "wcs": wcs, "width": width or rw, "height": height or rh,
                    "status": "plate-solved", "approximate": False,
                    "source": "reference-wcs",
                }

    stored = header.get("wcs") if isinstance(header, dict) else None
    if stored and width > 0 and height > 0:
        built = wcs_from_header_dict(stored, width, height)
        if built is not None:
            return {
                "wcs": built, "width": width, "height": height,
                "status": "plate-solved", "approximate": False,
                "source": "header-wcs",
            }

    solves = session.m.get("solves") or {}
    solved = next((frame for frame in solves.values() if frame.get("source") == "solved"), None)
    scale, scale_src = _scale_from_session(session)
    pointing = _pointing_from_session(session)

    if solved and width > 0 and height > 0:
        sol_scale = _finite(solved.get("scale_arcsec_px")) or scale
        if sol_scale:
            wcs = make_tan_wcs(
                float(solved["ra"]), float(solved["dec"]),
                width=width, height=height,
                scale_arcsec_px=float(sol_scale),
                pa_deg=float(solved.get("pa_deg") or 0.0),
            )
            return {
                "wcs": wcs, "width": width, "height": height,
                "status": "plate-solved", "approximate": False,
                "source": "posted-solve",
            }

    if pointing and scale and width > 0 and height > 0:
        pa = 0.0
        estimated = next((frame for frame in solves.values() if frame.get("pa_deg") is not None), None)
        if estimated:
            pa = float(estimated.get("pa_deg") or 0.0)
        wcs = make_tan_wcs(
            pointing[0], pointing[1],
            width=width, height=height,
            scale_arcsec_px=float(scale),
            pa_deg=pa,
        )
        return {
            "wcs": wcs, "width": width, "height": height,
            "status": "approximate", "approximate": True,
            "source": f"pointing+{scale_src}",
        }

    return {
        "wcs": None, "width": width, "height": height,
        "status": "unavailable", "approximate": True,
        "source": "none",
    }


def annotations_for_stack(session, *, limit: int = 80) -> dict:
    """Projected catalog annotations for one stack session."""
    resolved = resolve_stack_wcs(session)
    wcs = resolved["wcs"]
    width, height = int(resolved["width"] or 0), int(resolved["height"] or 0)
    objects = project_objects(wcs, width, height, limit=limit) if wcs is not None and width > 0 and height > 0 else []
    scale = _pixel_scale_arcsec(wcs) if wcs is not None else None
    center = None
    if wcs is not None:
        center = {"ra": float(wcs.wcs.crval[0]) % 360.0, "dec": float(wcs.wcs.crval[1])}
    return {
        "stack_id": session.m.get("id"),
        "version": session.m.get("version"),
        "wcs": {
            "status": resolved["status"],
            "approximate": bool(resolved["approximate"]),
            "plate_solved": resolved["status"] == "plate-solved",
            "source": resolved["source"],
            "width": width or None,
            "height": height or None,
            "scale_arcsec_px": None if scale is None else round(scale, 4),
            "center": center,
        },
        "count": len(objects),
        "objects": objects,
        "offline": True,
        "catalog": "deep_sky.json.gz + bsc5 named stars",
    }
