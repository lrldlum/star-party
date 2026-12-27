"""Imaging rigs: validation, computed optics (effective focal length, f-ratio, image scale, field of view)
and searchable gear presets. Pure functions, no database.

Formulas (standard): EFL = focal length x reducer factor; f-ratio = EFL / aperture;
image scale = 206.265 x pixel size (um) x binning / EFL (mm) arcsec/px; FOV = 2 atan(sensor / (2 EFL)).
Preset specs are from the manufacturers' published data sheets.
"""

from __future__ import annotations

import math
from copy import deepcopy

BINNINGS = (1, 2, 3, 4)
COLORS = ("osc", "mono")


class RigError(ValueError):
    pass


def _num(d: dict, key: str, lo: float, hi: float, what: str, required: bool = True) -> float | None:
    v = d.get(key)
    if v is None or v == "":
        if required:
            raise RigError(f"{what} is required")
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise RigError(f"{what} must be a number")
    if not (lo <= v <= hi) or not math.isfinite(v):
        raise RigError(f"{what} must be between {lo:g} and {hi:g}")
    return v


def _text(d: dict, key: str, what: str, limit: int = 80, required: bool = False) -> str:
    v = str(d.get(key) or "").strip()
    if required and not v:
        raise RigError(f"{what} is required")
    if len(v) > limit:
        raise RigError(f"{what} is too long (max {limit} characters)")
    return v


def validate(spec: dict) -> dict:
    """Clean a rig spec; raises RigError with a message for the form. Sensor size and resolution fill each other."""
    if not isinstance(spec, dict):
        raise RigError("rig must be an object")
    name = _text(spec, "name", "Rig name", 80, required=True)
    cam_in = spec.get("camera") or {}
    tel_in = spec.get("telescope") or {}
    if not isinstance(cam_in, dict):
        raise RigError("camera must be an object")
    if not isinstance(tel_in, dict):
        raise RigError("telescope must be an object")
    color = str(cam_in.get("color") or "osc").lower()
    if color not in COLORS:
        raise RigError("camera type must be OSC (color) or mono")
    pixel = _num(cam_in, "pixel_um", 0.5, 30.0, "Pixel size (µm)")
    wpx = _num(cam_in, "width_px", 100, 20000, "Sensor width (px)", required=False)
    hpx = _num(cam_in, "height_px", 100, 20000, "Sensor height (px)", required=False)
    wmm = _num(cam_in, "sensor_w_mm", 1.0, 80.0, "Sensor width (mm)", required=False)
    hmm = _num(cam_in, "sensor_h_mm", 1.0, 80.0, "Sensor height (mm)", required=False)
    if wmm is None and wpx is None or hmm is None and hpx is None:
        raise RigError("Give the sensor size in mm or in pixels")
    wmm = wmm if wmm is not None else wpx * pixel / 1000.0
    hmm = hmm if hmm is not None else hpx * pixel / 1000.0
    wpx = int(round(wpx if wpx is not None else wmm * 1000.0 / pixel))
    hpx = int(round(hpx if hpx is not None else hmm * 1000.0 / pixel))
    aperture = _num(tel_in, "aperture_mm", 10, 2000, "Aperture (mm)")
    focal = _num(tel_in, "focal_mm", 20, 20000, "Focal length (mm)")
    red_in = spec.get("reducer") or {}
    factor = _num(red_in, "factor", 0.3, 3.0, "Reducer / flattener factor", required=False) or 1.0
    binning = spec.get("binning", 1)
    try:
        binning = int(str(binning).lower().split("x")[0])
    except ValueError:
        raise RigError("Binning must be 1x1, 2x2, 3x3 or 4x4")
    if binning not in BINNINGS:
        raise RigError("Binning must be 1x1, 2x2, 3x3 or 4x4")
    return {
        "name": name,
        "camera": {"model": _text(cam_in, "model", "Camera model"), "color": color, "pixel_um": pixel,
                   "width_px": wpx, "height_px": hpx, "sensor_w_mm": round(wmm, 3), "sensor_h_mm": round(hmm, 3)},
        "telescope": {"model": _text(tel_in, "model", "Telescope model"), "aperture_mm": aperture, "focal_mm": focal},
        "mount": {"model": _text(spec.get("mount") or {}, "model", "Mount model")},
        "reducer": {"model": _text(red_in, "model", "Reducer model") or ("None" if factor == 1.0 else f"{factor:g}x"),
                    "factor": factor},
        "binning": binning,
        # Optional imaging filter (rig-avatars SPEC 1.5): {"model": "L-Pro"} or None. Flats are matched per filter.
        "filter": _filter(spec.get("filter")),
    }


def _filter(f) -> dict | None:
    if f is None or f == "":
        return None
    if isinstance(f, str):
        f = {"model": f}
    if not isinstance(f, dict):
        raise RigError("filter must be an object like {\"model\": \"L-Pro\"}")
    model = _text(f, "model", "Filter model")
    return {"model": model} if model else None


def computed(spec: dict) -> dict:
    """Optics of a validated spec."""
    cam, tel = spec["camera"], spec["telescope"]
    efl = tel["focal_mm"] * spec["reducer"]["factor"]
    b = spec["binning"]
    scale = 206.265 * cam["pixel_um"] * b / efl
    fov_w = math.degrees(2 * math.atan(cam["sensor_w_mm"] / (2 * efl)))
    fov_h = math.degrees(2 * math.atan(cam["sensor_h_mm"] / (2 * efl)))
    return {
        "effective_focal_mm": round(efl, 1),
        "f_ratio": round(efl / tel["aperture_mm"], 2),
        "image_scale_arcsec_px": round(scale, 3),
        "fov_deg": [round(fov_w, 4), round(fov_h, 4)],
        "fov_arcmin": [round(fov_w * 60, 1), round(fov_h * 60, 1)],
        "binned_px": [cam["width_px"] // b, cam["height_px"] // b],
        "label": f"{efl:.0f} mm f/{efl / tel['aperture_mm']:.1f} · {scale:.2f}\"/px · "
                 f"{fov_w * 60:.0f}'×{fov_h * 60:.0f}'",
    }


def snapshot(rig_id: int | None, spec: dict) -> dict:
    """What travels with a sub / master and what other members may see: no owner data beyond the gear."""
    c = computed(spec)
    return {"rig_id": rig_id, "name": spec["name"], "camera": spec["camera"]["model"], "color": spec["camera"]["color"],
            "telescope": spec["telescope"]["model"], "binning": spec["binning"],
            "image_scale_arcsec_px": c["image_scale_arcsec_px"], "fov_deg": c["fov_deg"],
            "effective_focal_mm": c["effective_focal_mm"], "binned_px": c["binned_px"],
            "sensor_w_mm": spec["camera"]["sensor_w_mm"], "sensor_h_mm": spec["camera"]["sensor_h_mm"],
            "pixel_um": spec["camera"]["pixel_um"], "width_px": spec["camera"]["width_px"],
            "height_px": spec["camera"]["height_px"], "focal_mm": spec["telescope"]["focal_mm"],
            "reducer_factor": spec["reducer"]["factor"]}


# ---------------------------------------------------------------- presets (manufacturer data)
CAMERAS = [
    {"model": "ZWO ASI2600MC Pro", "color": "osc", "pixel_um": 3.76, "width_px": 6248, "height_px": 4176},
    {"model": "ZWO ASI2600MM Pro", "color": "mono", "pixel_um": 3.76, "width_px": 6248, "height_px": 4176},
    {"model": "ZWO ASI533MC Pro", "color": "osc", "pixel_um": 3.76, "width_px": 3008, "height_px": 3008},
    {"model": "ZWO ASI533MM Pro", "color": "mono", "pixel_um": 3.76, "width_px": 3008, "height_px": 3008},
    {"model": "ZWO ASI294MC Pro", "color": "osc", "pixel_um": 4.63, "width_px": 4144, "height_px": 2822},
    {"model": "ZWO ASI294MM Pro", "color": "mono", "pixel_um": 2.315, "width_px": 8288, "height_px": 5644},
    {"model": "ZWO ASI183MM Pro", "color": "mono", "pixel_um": 2.4, "width_px": 5496, "height_px": 3672},
    {"model": "ZWO ASI183MC Pro", "color": "osc", "pixel_um": 2.4, "width_px": 5496, "height_px": 3672},
    {"model": "ZWO ASI1600MM Pro", "color": "mono", "pixel_um": 3.8, "width_px": 4656, "height_px": 3520},
    {"model": "ZWO ASI071MC Pro", "color": "osc", "pixel_um": 4.78, "width_px": 4944, "height_px": 3284},
    {"model": "ZWO ASI6200MM Pro", "color": "mono", "pixel_um": 3.76, "width_px": 9576, "height_px": 6388},
    {"model": "ZWO ASI6200MC Pro", "color": "osc", "pixel_um": 3.76, "width_px": 9576, "height_px": 6388},
    {"model": "ZWO ASI585MC Pro", "color": "osc", "pixel_um": 2.9, "width_px": 3840, "height_px": 2160},
    {"model": "ZWO ASI678MC", "color": "osc", "pixel_um": 2.0, "width_px": 3840, "height_px": 2160},
    {"model": "Seestar S50", "color": "osc", "pixel_um": 2.9, "width_px": 1920, "height_px": 1080},
    {"model": "Seestar S30", "color": "osc", "pixel_um": 2.9, "width_px": 1920, "height_px": 1080},
    {"model": "QHY268M", "color": "mono", "pixel_um": 3.76, "width_px": 6280, "height_px": 4210},
    {"model": "QHY268C", "color": "osc", "pixel_um": 3.76, "width_px": 6280, "height_px": 4210},
    {"model": "Player One Poseidon-C Pro", "color": "osc", "pixel_um": 3.76, "width_px": 6244, "height_px": 4168},
    {"model": "Canon EOS Ra", "color": "osc", "pixel_um": 5.36, "width_px": 6720, "height_px": 4480},
    {"model": "Nikon Z6 (astro modified)", "color": "osc", "pixel_um": 5.9, "width_px": 6048, "height_px": 4024},
]
TELESCOPES = [
    {"model": "Justin's 600 mm Newtonian (150 mm f/4)", "aperture_mm": 150, "focal_mm": 600},
    {"model": "Seestar S50", "aperture_mm": 50, "focal_mm": 250},
    {"model": "Seestar S30", "aperture_mm": 30, "focal_mm": 150},
    {"model": "80 mm f/5 refractor", "aperture_mm": 80, "focal_mm": 400},
    {"model": "William Optics RedCat 51", "aperture_mm": 51, "focal_mm": 250},
    {"model": "William Optics Zenithstar 61", "aperture_mm": 61, "focal_mm": 360},
    {"model": "William Optics Zenithstar 73", "aperture_mm": 73, "focal_mm": 430},
    {"model": "Askar FRA400", "aperture_mm": 72, "focal_mm": 400},
    {"model": "Askar 107PHQ", "aperture_mm": 107, "focal_mm": 749},
    {"model": "Sky-Watcher Esprit 100ED", "aperture_mm": 100, "focal_mm": 550},
    {"model": "Sky-Watcher Evostar 72ED", "aperture_mm": 72, "focal_mm": 420},
    {"model": "Sky-Watcher Quattro 200P", "aperture_mm": 200, "focal_mm": 800},
    {"model": "Sky-Watcher 200PDS", "aperture_mm": 200, "focal_mm": 1000},
    {"model": "Celestron EdgeHD 8", "aperture_mm": 203, "focal_mm": 2032},
    {"model": "Celestron EdgeHD 11", "aperture_mm": 280, "focal_mm": 2800},
    {"model": "Celestron RASA 8", "aperture_mm": 203, "focal_mm": 400},
    {"model": "Takahashi FSQ-106EDX4", "aperture_mm": 106, "focal_mm": 530},
    {"model": "Explore Scientific ED102", "aperture_mm": 102, "focal_mm": 714},
]
MOUNTS = [{"model": m} for m in ("ZWO AM5", "ZWO AM3", "Sky-Watcher EQ6-R Pro", "Sky-Watcher HEQ5 Pro",
                                  "Sky-Watcher Star Adventurer GTi", "iOptron CEM40", "iOptron CEM26",
                                  "iOptron GEM28", "Celestron CGEM II", "Celestron AVX", "Rainbow Astro RST-135",
                                  "Seestar alt-azimuth")]
REDUCERS = [{"model": "None", "factor": 1.0}, {"model": "0.8x reducer / flattener", "factor": 0.8},
            {"model": "0.79x reducer / flattener", "factor": 0.79}, {"model": "0.72x reducer", "factor": 0.72},
            {"model": "0.7x reducer", "factor": 0.7}, {"model": "Celestron 0.7x EdgeHD reducer", "factor": 0.7},
            {"model": "0.63x SCT reducer", "factor": 0.63}, {"model": "Coma corrector (1.0x)", "factor": 1.0},
            {"model": "Field flattener (1.0x)", "factor": 1.0}, {"model": "2x Barlow", "factor": 2.0}]
PRESETS = {"camera": CAMERAS, "telescope": TELESCOPES, "mount": MOUNTS, "reducer": REDUCERS}


def search_presets(q: str = "", kind: str | None = None, limit: int = 20) -> dict:
    words = [w for w in (q or "").lower().replace("-", " ").split() if w]
    out = {}
    for k, rows in PRESETS.items():
        if kind and k != kind:
            continue
        hits = [deepcopy(r) for r in rows if all(w in r["model"].lower().replace("-", " ") for w in words)]
        if k == "camera":
            for r in hits:
                r["sensor_w_mm"] = round(r["width_px"] * r["pixel_um"] / 1000, 2)
                r["sensor_h_mm"] = round(r["height_px"] * r["pixel_um"] / 1000, 2)
        out[k] = hits[:limit]
    return out
