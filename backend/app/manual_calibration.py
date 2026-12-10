"""Private rig calibration selections. Only uploaded bytes enter the rig library."""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import tempfile
from contextlib import ExitStack
from pathlib import Path

import numpy as np
from astropy.io import fits

from .config import get_settings
from .engine.calibration import CalibrationError, CalibrationSet, combine, hot_pixel_map, load_master, normalize_flat
from .engine.master_library import KINDS, TEMP_TOL_C, frame_meta, match, provenance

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
        elif abs(a - b) > max(0.0005 if kind == "darkflat" else 0.01, b * 0.005):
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
                if image_type.startswith("master"):
                    image_type = image_type[6:].removesuffix("frame")
                    if not master:
                        raise ValueError("Choose the master frame option for a prepared master.")
                if image_type.removesuffix("frame") not in {"", kind} and not (
                    kind == "darkflat" and image_type.removesuffix("frame") in {"dark", "bias", "flatdark"}
                ):
                    raise ValueError(f"Image type is {header.get('IMAGETYP')}, expected {kind}.")
                if kind == "flat" and m["filter"] and filter_key(m["filter"]) != filter_key(filter_name):
                    raise ValueError(f"Flat filter {m['filter']} differs from the selected filter.")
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
        record = {"kind": kind, "filter": filter_key(filter_name), "source": source, "master": master,
                  "files": names, "metadata": meta, "warnings": warnings}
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


def apply_selections(cal, root: Path, light: dict, auto_folder: Path) -> tuple[set, set, list[str]]:
    selected, applied, warnings, images, metas = set(), set(), [], {}, {}
    if not root.is_dir() or len(filter_key(light.get("filter"))) > 100:
        return selected, applied, warnings
    raw_flats = sorted((auto_folder / "raw" / "flat").glob("*.fits"))
    for kind in KINDS:
        path = selection_path(root, kind, filter_key(light.get("filter")))
        try:
            with path.open("rb") as stream, fits.open(stream) as hdus:
                record = json.loads(hdus[0].header["SPSELECT"])
                selected.add(kind)
                ref = light
                if kind == "darkflat":
                    ref = metas.get("flat")
                    if ref is None and raw_flats and "flat" not in selected:
                        ref = metadata(fits.getheader(raw_flats[0]))
                    if ref is None:
                        warnings.append("Selected dark flats need matching flat frames at the same exposure.")
                        continue
                checks = [differences(kind, m, ref) for m in record["metadata"]]
                for name, (errors, unknown) in zip(record["files"], checks):
                    warnings.extend(f"{name}: {message}" for message in errors + unknown)
                if not any(errors for errors, _ in checks):
                    images[kind] = hdus[0].data.astype(np.float32)
                    metas[kind] = {**record["metadata"][0], "master": record["master"]}
        except FileNotFoundError:
            continue
    for kind in ("bias", "dark", "flat"):
        if kind in selected:
            setattr(cal, kind, images.get(kind))
            if kind in images:
                applied.add(kind)
    if "dark" in selected:
        cal.dark_exptime = metas.get("dark", {}).get("exptime") or 0
    if selected.intersection({"bias", "dark"}):
        bias = cal.bias if cal.bias is not None and cal.dark is not None and cal.bias.shape == cal.dark.shape else None
        cal.hot_pixels = hot_pixel_map(cal.dark, bias) if cal.dark is not None else None
    if "flat" in applied:
        flat = images["flat"]
        darkflat = images.get("darkflat")
        if darkflat is None and "darkflat" not in selected:
            meta = (provenance(auto_folder).get("darkflat") or {}).get("meta")
            candidate = auto_folder / "master_darkflat.fits"
            if meta and match("darkflat", meta, metas["flat"]) is None and candidate.exists():
                darkflat = load_master(candidate)
        cal.darkflat = darkflat
        if not metas["flat"]["master"]:
            if darkflat is not None and darkflat.shape == flat.shape:
                flat = flat - darkflat
            elif cal.dark is not None and cal.dark.shape == flat.shape and match(
                "darkflat", metas.get("dark") or (provenance(auto_folder).get("dark") or {}).get("meta") or {},
                metas["flat"],
            ) is None:
                flat = flat - cal.dark
            elif (cal.bias is not None and cal.bias.shape == flat.shape and
                  ("bias" in applied or (auto_folder / "master_bias.fits").exists())):
                flat = flat - cal.bias
        try:
            cal.flat = normalize_flat(flat, bayer=bool(light.get("bayer")))
        except CalibrationError:
            cal.flat = None
            applied.discard("flat")
            warnings.append("The selected flat has no usable signal after subtracting calibration.")
    elif "flat" not in selected and "darkflat" in images and raw_flats:
        flat_meta = metadata(fits.getheader(raw_flats[0]))
        if not differences("flat", flat_meta, light)[0]:
            try:
                built = CalibrationSet.build(flats=raw_flats, darkflat_master=images["darkflat"], bayer=bool(light.get("bayer")))
                cal.flat, cal.darkflat = built.flat, built.darkflat
                applied.add("flat")
            except CalibrationError:
                warnings.append("The automatic flat could not be rebuilt with the selected dark flat.")
    if selected:
        cal.offset_frame = None
        cal.offset_source = None
        cal.fit_pedestal = cal.needs_offset
        if cal.needs_offset and "darkflat" in images and not differences("bias", metas["darkflat"], light)[0]:
            cal.offset_frame = images["darkflat"]
            cal.offset_source = "selected dark flat"
    return selected, applied, warnings
