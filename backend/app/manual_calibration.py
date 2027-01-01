"""Private rig calibration selections. Only uploaded bytes enter the rig library."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import shutil
import tempfile
from contextlib import ExitStack
from pathlib import Path

import numpy as np
from astropy.io import fits

from .config import get_settings
from .engine.calibration import CalibrationError, CalibrationSet, combine
from .engine.master_library import KINDS, TEMP_TOL_C, frame_meta

log = logging.getLogger(__name__)

# ASIAIR stores one exposure at two precisions (a dark flat at 0.1917 s and its flat at
# 0.191666 s). A dark or dark flat matches when the difference is within 1 ms or 1% of the
# longer exposure, whichever is larger. A clearly different exposure is skipped, not scaled.
EXPOSURE_ABS_TOL_S = 0.001
EXPOSURE_REL_TOL = 0.01
EXTENSIONS = {".fit", ".fits", ".fts", ".xisf", ".tif", ".tiff"}
MAX_FILE = 128 * 1024 * 1024
MAX_FILES = 32
MAX_BATCH = 512 * 1024 * 1024
MAX_PIXELS = 64_000_000
SYSTEM_NAMES = {"windows", "system32", "syswow64", "program files", "program files (x86)",
                "programdata", "appdata", "system volume information", "$recycle.bin", "proc", "sys", "etc", "dev"}


def relative_parts(path: str) -> list[str]:
    parts = path.split("/")
    if any(not p or p.startswith(".") or p != p.strip().rstrip(".") or p.casefold() in SYSTEM_NAMES
           or any(c in '\\:%\x00' or ord(c) < 32 for c in p) for p in parts):
        raise ValueError("Path is outside the allowed calibration folders.")
    return parts


def require_under(path: str, root: str) -> str:
    parts, base = relative_parts(path), relative_parts(root)
    if len(parts) <= len(base) or parts[:len(base)] != base:
        raise ValueError("Path is outside the selected calibration folder.")
    return parts[-1]


def filter_key(value: str | None) -> str:
    normalized = (value or "").strip().upper()
    return "" if normalized in {"NONE", "NO FILTER", "UNFILTERED", "N/A"} else normalized


def rig_root(member_id: int | str, rig_id: int, created_at: str) -> Path:
    # SQLite can reuse a deleted rig's numeric ID.
    key = hashlib.sha256(created_at.encode()).hexdigest()
    return get_settings().data_dir / "rig-calibration" / str(int(member_id)) / str(int(rig_id)) / key


def root_for_profile(member_id: str, profile: dict | None) -> Path | None:
    profile = profile or {}
    if str(member_id).isdigit() and profile.get("rig_id") and profile.get("rig_created_at"):
        return rig_root(member_id, profile["rig_id"], profile["rig_created_at"])
    return None


def selection_path(root: Path, kind: str, filter_name: str) -> Path:
    if kind not in KINDS or len(filter_name) > 100:
        raise ValueError("Choose a calibration frame type and a filter of up to 100 characters.")
    return root / f"{kind}-{hashlib.sha256(filter_key(filter_name).encode()).hexdigest()}.fits"


def metadata(header) -> dict:
    meta = frame_meta(header)
    for key, card in (("xbin", "XBINNING"), ("ybin", "YBINNING")):
        value = header.get(card, header.get("XBINNING"))
        try:
            meta[key] = int(value) if value is not None else None
        except (ValueError, OverflowError, TypeError):
            meta[key] = None
    return {key: None if isinstance(value, float) and not math.isfinite(value) else value for key, value in meta.items()}


def exposures_match(a: float, b: float) -> bool:
    """True when two header exposures are the same shot within rounding."""
    scale = max(abs(float(a)), abs(float(b)))
    return abs(float(a) - float(b)) <= max(EXPOSURE_ABS_TOL_S, EXPOSURE_REL_TOL * scale)


def differences(kind: str, frame: dict, light: dict, *, compare_filter: bool = True) -> tuple[list[str], list[str]]:
    errors, unknown = [], []
    for key, label in (("shape", "dimensions"), ("xbin", "horizontal binning"), ("ybin", "vertical binning"),
                       ("camera", "camera"), ("gain", "gain"), ("offset", "offset"), ("temp", "sensor temperature")):
        a, b = frame.get(key), light.get(key)
        if a is None or b is None:
            unknown.append(f"{label} unavailable")
        elif (abs(a - b) > TEMP_TOL_C if key == "temp" else a != b):
            errors.append(f"{label} differs ({a} vs {b})")
    if frame.get("bayer") and light.get("bayer") and frame["bayer"] != light["bayer"]:
        errors.append("Bayer pattern differs")
    if kind == "flat" and compare_filter and frame.get("filter") and filter_key(frame["filter"]) != filter_key(light.get("filter")):
        errors.append(f"filter differs ({frame['filter']} vs {light.get('filter') or 'no filter'})")
    if kind in ("dark", "darkflat"):
        a, b = frame.get("exptime"), light.get("exptime")
        if not a or not b:
            unknown.append("exposure unavailable")
        elif not exposures_match(a, b):
            errors.append(f"exposure differs ({a:g}s vs {b:g}s)")
    return errors, unknown


def _read_frame(file, name: str):
    ext = Path(name).suffix.lower()
    file.seek(0, os.SEEK_END)
    size = file.tell()
    file.seek(0)
    if ext not in EXTENSIONS or size <= 0 or size > MAX_FILE:
        raise ValueError("Choose a FITS, XISF or TIFF file of up to 128 MiB.")
    if ext == ".xisf":
        from xisf import XISF
        # The decoder takes a filename. Each request owns its copy.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "frame.xisf"
            with path.open("wb") as stream:
                shutil.copyfileobj(file, stream)
            reader = XISF(str(path))
            images = reader.get_images_metadata()
            if len(images) != 1:
                raise ValueError("Expected one sensor image in the XISF file.")
            image = images[0]
            width, height, channels = image["geometry"]
            if channels != 1 or width * height > MAX_PIXELS:
                raise ValueError("Expected a single-channel sensor image of up to 64 million pixels.")
            header = fits.Header()
            for key in ("INSTRUME", "GAIN", "OFFSET", "XBINNING", "YBINNING", "BAYERPAT", "EXPTIME",
                        "EXPOSURE", "CCD-TEMP", "SET-TEMP", "FILTER", "DATE-OBS", "IMAGETYP"):
                values = image.get("FITSKeywords", {}).get(key, [])
                if values:
                    header[key] = values[0]["value"].strip().strip("'").strip()
            header["NAXIS1"], header["NAXIS2"] = width, height
            return reader.read_image(0).reshape(height, width), header
    if ext in {".tif", ".tiff"}:
        import tifffile
        with tifffile.TiffFile(file) as tif:
            page = tif.pages[0]
            if len(tif.pages) != 1 or len(page.shape) != 2 or np.prod(page.shape) > MAX_PIXELS:
                raise ValueError("Expected a single-channel TIFF sensor image of up to 64 million pixels.")
            try:
                data = page.asarray()
            except (ValueError, NotImplementedError) as exc:
                if "imagecodecs" not in str(exc).lower():
                    raise
                from PIL import Image
                file.seek(0)
                with Image.open(file) as image:
                    data = np.array(image)
            header = fits.Header({"NAXIS1": data.shape[1], "NAXIS2": data.shape[0]})
            if page.description and page.description.startswith("{"):
                values = json.loads(page.description)
                for key in ("GAIN", "OFFSET", "XBINNING", "YBINNING", "EXPTIME", "CCD-TEMP", "FILTER",
                            "BAYERPAT", "INSTRUME", "DATE-OBS", "IMAGETYP"):
                    if key in values:
                        header[key] = values[key]
            return data, header
    from .engine.fitsio import truncation_problem
    head = file.read(2880 * 36)
    file.seek(0)
    if not head.startswith(b"SIMPLE  ="):
        raise ValueError("The file is missing a FITS primary header.")
    why = truncation_problem(head, size, name)
    if why:
        raise ValueError(why)
    with fits.open(file) as hdus:
        hdu = hdus[0]
        if len(hdu.shape) != 2 or np.prod(hdu.shape) > MAX_PIXELS:
            raise ValueError("Expected a single-channel FITS sensor image of up to 64 million pixels.")
        return hdu.data, hdu.header


def save_selection(root: Path, kind: str, filter_name: str, source: str, master: bool, files) -> dict:
    target = selection_path(root, kind, filter_name)
    if source not in {"local", "asiair"} or not 1 <= len(files) <= MAX_FILES or (master and len(files) != 1):
        raise ValueError("Choose one master or 1–32 individual frames.")
    if sum(file.size or 0 for file in files) > MAX_BATCH:
        raise ValueError("Choose no more than 512 MiB of calibration files at a time.")
    names, meta, warnings = [], [], []
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp, ExitStack() as cleanup:
        frames = []
        cleanup.callback(frames.clear)  # release memory-mapped scratch files before Windows deletes them
        for file in files:
            name = file.filename or ""
            if len(relative_parts(name)) != 1:
                raise ValueError("Only filenames may be uploaded.")
            try:
                image, header = _read_frame(file.file, name)
                image = np.asarray(image, dtype=np.float32)
                m = metadata(header)
                if not np.isfinite(image).all():
                    raise ValueError("Image contains non-finite pixels.")
                image_type = str(header.get("IMAGETYP", "")).strip().lower().replace(" ", "").replace("_", "")
                if image_type == "flatfield":
                    image_type = "flat"
                if image_type.startswith("master"):
                    image_type = image_type[6:].removesuffix("frame")
                    if not master:
                        raise ValueError("Choose the master frame option for a prepared master.")
                if image_type.removesuffix("frame") not in {"", kind} and not (
                    kind == "darkflat" and image_type.removesuffix("frame") in {"dark", "bias", "flatdark"}
                ):
                    raise ValueError(f"Image type is {header.get('IMAGETYP')}, expected {kind}.")
                # The picker chooses the set. A FILTER card such as L does not block the save.
                if meta:
                    bad, _ = differences(kind, m, meta[0], compare_filter=False)
                    if bad:
                        raise ValueError("; ".join(bad))
                missing = [key for key in ("gain", "offset", "xbin", "ybin", "temp") if m[key] is None]
                if missing:
                    warnings.append(f"{name} is missing metadata for {', '.join(missing)}.")
                scratch = Path(tmp) / f"{len(frames)}.npy"
                np.save(scratch, image)
                frames.append(np.load(scratch, mmap_mode="r"))
                names.append(name)
                meta.append(m)
            except Exception as exc:
                detail = str(exc) if isinstance(exc, ValueError) else "Could not decode the image."
                raise ValueError(f"{name}: {detail}") from exc
        combined = combine(frames)
        if kind == "flat" and float(np.median(combined)) <= 0:
            raise ValueError("The selected flat frames have no usable signal.")
        from datetime import datetime, timezone
        record = {"kind": kind, "filter": filter_key(filter_name), "source": source, "master": master,
                  "files": names, "metadata": meta, "warnings": warnings,
                  "saved_at": datetime.now(timezone.utc).isoformat()}
        staged = Path(tmp) / "selection.fits"
        fits.writeto(staged, combined, fits.Header({"SPSELECT": json.dumps(record, ensure_ascii=True)}))
        from .engine.session import _replace
        _replace(staged, target)
    return record


def selections(root: Path) -> list[dict]:
    result = []
    for path in sorted(root.glob("*.fits")):
        try:
            result.append(json.loads(fits.getheader(path)["SPSELECT"]))
        except FileNotFoundError:
            continue
    return result


def _set_label(name: str) -> str:
    return name or "No filter"


def choose_set(saved: set[str], light_filter: str) -> tuple[str | None, str]:
    """The light's own filter when that set exists, otherwise the No filter set."""
    if light_filter in saved:
        return light_filter, f"Calibration set: {_set_label(light_filter)}."
    if "" in saved:
        if light_filter:
            return "", f"Calibration set: No filter (no set saved for {light_filter})."
        return "", "Calibration set: No filter."
    names = ", ".join(_set_label(name) for name in sorted(saved)) or "none"
    return None, f"No calibration set for {_set_label(light_filter)}. Saved sets: {names}."


def apply_selections(cal, root: Path, light: dict) -> tuple[set, set, list[str]]:
    selected, warnings, images, metas = set(), [], {}, {}
    light_filter = filter_key(light.get("filter"))
    if not root.is_dir() or len(light_filter) > 100:
        return selected, set(), warnings
    saved = {row["filter"] for row in selections(root)}
    chosen, note = choose_set(saved, light_filter)
    log.info("rig calibration %s", note)
    warnings.append(note)
    if chosen is None:
        return selected, set(), warnings
    for kind in KINDS:
        path = selection_path(root, kind, chosen)
        try:
            with path.open("rb") as stream, fits.open(stream) as hdus:
                record = json.loads(hdus[0].header["SPSELECT"])
                selected.add(kind)
                ref = light
                if kind == "darkflat":
                    ref = metas.get("flat")
                    if ref is None:
                        continue
                checks = [differences(kind, m, ref, compare_filter=False) for m in record["metadata"]]
                for name, (errors, unknown) in zip(record["files"], checks):
                    warnings.extend(f"{name}: {message}" for message in errors + unknown)
                if not any(errors for errors, _ in checks):
                    images[kind] = hdus[0].data.astype(np.float32)
                    metas[kind] = record["metadata"][0]
        except FileNotFoundError:
            continue
    if not images:
        warnings.append(f"No saved frames in the {_set_label(chosen)} set could be applied.")
    try:
        built = CalibrationSet.build(picked=images)
    except CalibrationError:
        warnings.append("The selected flat has no usable signal after subtraction.")
        images.pop("flat", None)
        images.pop("darkflat", None)
        built = CalibrationSet.build(picked=images)
    for attr in ("bias", "dark", "flat", "darkflat", "manual", "hot_pixels",
                 "offset_frame", "offset_source", "fit_pedestal", "dark_exptime"):
        setattr(cal, attr, getattr(built, attr))
    return selected, set(images), warnings
