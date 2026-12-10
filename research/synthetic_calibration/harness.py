"""Comparisons on one detector light and a separate optional linear stack."""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import ImageDraw
from scipy.ndimage import median_filter

from research.background_extraction.model import auto_crop, crop, extract
from research.deconvolution.model import deconvolve, stars
from .io import comparison, display, frames, luminance, read, report_directory, star_mask, write
from .models import (calibrate, dust_residual, fit_optical, hot_pixel_rate, radius,
                     synth_bias, synth_dark, synth_dark_flat, synth_flat)


def robust_sigma(values):
    return float(1.4826*np.nanmedian(np.abs(values-np.nanmedian(values))))


def flat_metrics(image, mask, dust=None):
    plane = np.where(mask, np.nan, luminance(image))
    r = radius(plane.shape)
    center = float(np.nanmedian(plane[r < 0.2]))
    edges = np.linspace(0, r.max(), 17)
    profile = [np.nanmedian(plane[(r >= a) & (r < b)])
               for a, b in zip(edges[:-1], edges[1:])]
    h, w = plane.shape
    ys = min(h-1, max(1, h//10))
    xs = min(w-1, max(1, w//10))
    corners = np.concatenate([p.ravel() for p in
                              (plane[:ys, :xs], plane[:ys, -xs:],
                               plane[-ys:, :xs], plane[-ys:, -xs:])])
    residual = plane/(fit_optical(plane)*center)-1 if center > 0 else plane*np.nan
    return {
        "radial_profile_residual": float(np.sqrt(np.nanmean((np.asarray(profile)/center-1)**2))),
        "corner_to_center": float(np.nanmedian(corners)/center),
        "background_rms_adu": float(np.sqrt(np.nanmean((plane-np.nanmedian(plane))**2))),
        "dust_mote_fractional_residual": float(np.nanmedian(residual[dust]))
        if dust is not None and dust.any() else None,
    }


def master(dataset):
    return np.nanmedian([data for data, _ in dataset], axis=0) if dataset else None


def temperature(header, default=0):
    return float(header.get("CCD-TEMP", header.get("SENSORT", default)))


def same_setting(left, right):
    return all(left.get(key) == right.get(key) for key in ("GAIN", "OFFSET", "XBINNING", "YBINNING"))


def calibration_cases(folder, *, dark_rate=0, adu_per_offset=None, bias_adu=None,
                      combine="median"):
    lights = frames(folder/"lights")
    if not lights:
        raise ValueError("Expected raw detector-coordinate frames in lights/")
    light, header = lights[0]
    flats = frames(folder/"flats")
    flat = master(flats)
    flat_header = flats[0][1] if flats else header
    exposure = float(header.get("EXPTIME", 1))
    flat_exposure = float(flat_header.get("EXPTIME", 0))
    light_temperature = temperature(header)
    flat_temperature = temperature(flat_header)
    darks = [item for item in frames(folder/"darks") if same_setting(header, item[1])
             and np.isclose(exposure, float(item[1].get("EXPTIME", 1)))
             and abs(light_temperature-temperature(item[1])) <= 1]
    real_dark = master(darks)
    flat_darks = [item for item in frames(folder/"darkflats") if same_setting(flat_header, item[1])
                  and np.isclose(flat_exposure, float(item[1].get("EXPTIME", 0)))
                  and abs(flat_temperature-temperature(item[1])) <= 1]
    real_dark_flat = master(flat_darks)
    bias_frames = frames(folder/"bias")

    def estimate_bias(settings, floor):
        library = [data for data, bias_header in bias_frames if same_setting(settings, bias_header)]
        if bias_adu is not None:
            return synth_bias(light.shape, offset=bias_adu, adu_per_offset=1), "explicit ADU"
        if library:
            return synth_bias(light.shape, library=library), "matched bias library"
        if settings.get("OFFSET") is not None and adu_per_offset is not None:
            return synth_bias(light.shape, offset=float(settings["OFFSET"]),
                              adu_per_offset=adu_per_offset), "converted header OFFSET"
        return synth_bias(light.shape, floor_frame=floor), "image floor proxy"

    # A light-frame quantile is scene-contaminated. In the absence of any
    # pedestal evidence, retain the sky and assume zero bias explicitly.
    light_bias, source = estimate_bias(header, None) if (
        bias_adu is not None or any(same_setting(header, h) for _, h in bias_frames)
        or (header.get("OFFSET") is not None and adu_per_offset is not None)
    ) else (np.zeros(light.shape), "zero assumption")
    flat_bias, flat_source = estimate_bias(flat_header, flat) if flat is not None else (light_bias, source)
    matching_lights = [image for image, h in lights if same_setting(h, header)
                       and np.isclose(float(h.get("EXPTIME", 1)), exposure)
                       and abs(temperature(h)-light_temperature) <= 1]
    data = np.stack(matching_lights)
    hot = hot_pixel_rate(matching_lights, exposure) if len(matching_lights) >= 3 and exposure > 0 else 0
    predicted_dark = synth_dark(light_bias, exposure, rate=dark_rate, hot_rate=hot)
    synthetic_flat = synth_flat(data, dark=predicted_dark,
                               mask=np.stack([star_mask(image) for image in data]),
                               combine=combine) if len(data) >= 5 else synth_flat(shape=light.shape)
    if real_dark is not None and same_setting(header, flat_header) and (
        abs(light_temperature-flat_temperature) <= 1 and exposure > 0
    ) and flat_source != "image floor proxy":
        predicted_dark_flat = synth_dark_flat(flat_bias, flat_exposure,
                                              matched_dark=real_dark, dark_exposure=exposure)
        dark_flat_source = "bias plus scaled dark signal"
    else:
        predicted_dark_flat = synth_dark_flat(flat_bias, flat_exposure, rate=dark_rate)
        dark_flat_source = "bias plus modeled dark signal"
    cases = {"none": light,
             "fully_synthetic": calibrate(light, predicted_dark, synthetic_flat, 0)}
    if flat is not None:
        dark = predicted_dark if real_dark is None else real_dark
        cases["real_flat_no_dark_flat"] = calibrate(light, dark, flat, 0)
        cases["real_flat_synthetic_dark_flat"] = calibrate(light, dark, flat, predicted_dark_flat)
        if real_dark is not None and real_dark_flat is not None:
            cases["real_full"] = calibrate(light, real_dark, flat, real_dark_flat)
    _, dust = dust_residual(synthetic_flat, fit_optical(synthetic_flat))
    if dust.ndim == 3:
        dust = np.any(dust, axis=-1)
    return light, cases, dust, {
        "light_bias_source": source, "flat_bias_source": flat_source,
        "synthetic_dark_flat_source": dark_flat_source,
        "synthetic_flat_source": combine + " of detector lights" if len(data) >= 5 else "cosine-fourth prior",
    }


def background_metrics(image, mask):
    plane = np.where(mask, np.nan, luminance(image))
    cells = [np.nanmedian(chunk) for rows in np.array_split(plane, 8)
             for chunk in np.array_split(rows, 8, axis=1) if np.isfinite(chunk).any()]
    return {"gradient_residual_adu": float(np.std(cells)),
            "background_flatness_mad_adu": robust_sigma(plane)}


def deconvolution_report(before, after, tile=128, border=7):
    before, after = luminance(before), luminance(after)
    initial = stars(before)
    final = {(y, x): cov for y, x, cov, _ in
             stars(after, [(y, x) for y, x, _, _ in initial])}
    h, w = before.shape
    tiles = []
    for y0 in range(0, h, tile):
        for x0 in range(0, w, tile):
            pairs = [(cov, final[y, x]) for y, x, cov, _ in initial
                     if y0 <= y < y0+tile and x0 <= x < x0+tile and (y, x) in final]
            measures = []
            if pairs:
                axes = np.linalg.eigvalsh(pairs)
                widths = 2.355*np.prod(axes, axis=-1)**0.25
                eccentricity = np.sqrt(1-axes[..., 0]/axes[..., 1])
                measures = np.median(np.stack((widths, eccentricity), axis=-1), axis=0).tolist()
            tiles.append({"tile_xy": [x0, y0], "matched_stars": len(pairs),
                          "before_fwhm_eccentricity": measures[0] if pairs else None,
                          "after_fwhm_eccentricity": measures[1] if pairs else None})
    sky = ~star_mask(before)
    yy, xx = np.ogrid[-border:border+1, -border:border+1]
    annulus = (yy**2+xx**2 >= 16) & (yy**2+xx**2 <= border**2)
    rings = []
    difference = after-before
    for y, x, _, _ in initial:
        patch = difference[y-border:y+border+1, x-border:x+border+1]
        rings.extend(np.maximum(-patch[annulus], 0))
    noise_before = robust_sigma((before-median_filter(before, 3))[sky])
    noise_after = robust_sigma((after-median_filter(after, 3))[sky])
    return {"tiles": tiles, "detected_before": len(initial),
            "ringing_negative_annulus_adu": float(np.sqrt(np.mean(np.square(rings)))) if rings else None,
            "noise_amplification": noise_after/noise_before if noise_before > 0 else None}


def background_and_deconvolution(stack, output, *, box=None, coverage=None,
                                 method="rbf", graxpert_output=None, run_graxpert=False):
    box = auto_crop(stack, coverage) if box is None else box
    selected = crop(stack, box)
    full, _, _ = extract(stack, method=method)
    fixed, _, _ = extract(stack, method=method, box=box)
    limits = np.percentile(selected[np.isfinite(selected)], [1, 99.8])
    preview = display(stack, limits)
    x0, y0, x1, y1 = box
    ImageDraw.Draw(preview).rectangle((x0, y0, x1-1, y1-1), outline="#ff675c", width=2)
    preview.save(output/"crop-preview.png")
    comparison(output/"background.png", [("Before", stack), ("No crop", full),
                                        ("Crop first", fixed)], limits=limits)
    sky = star_mask(selected)
    executable = next((path for name in ("graxpert", "GraXpert", "GraXpert-win64.exe",
                                          "GraXpert-linux") if (path := shutil.which(name))), None)
    output_metrics = {
        "crop": [int(v) for v in box],
        "background_before": background_metrics(selected, sky),
        "background_no_crop": background_metrics(crop(full, box), sky),
        "background_crop_first": background_metrics(fixed, sky),
        "graxpert_executable_found": bool(executable),
    }
    reference = None
    if graxpert_output is not None:
        reference, _ = read(graxpert_output)
    elif run_graxpert and executable:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root/"cropped.fits", selected)
            completed = subprocess.run(
                [executable, str(root/"cropped.fits"), "-cli", "-output",
                 str(root/"reference"), "-correction", "Subtraction", "-gpu", "false"],
                capture_output=True, timeout=300, check=False,
            )
            candidates = sorted(root.glob("reference.f*"))
            if completed.returncode == 0 and candidates:
                reference, _ = read(candidates[0])
            else:
                output_metrics["graxpert_status"] = "Local GraXpert CLI produced no readable output"
    elif run_graxpert:
        output_metrics["graxpert_status"] = "Executable not on PATH"
    if reference is not None:
        if reference.shape != fixed.shape:
            raise ValueError("GraXpert reference must use the same crop and channel shape")
        comparison(output/"graxpert.png", [("Prototype", fixed), ("GraXpert", reference)],
                   limits=limits)
        output_metrics["graxpert"] = background_metrics(reference, sky)
    sharp = deconvolve(fixed, tile=96)
    h, w = fixed.shape[:2]
    size = min(h, w, 68)
    panels = []
    for label, x, y in [("TL", 0, 0), ("TR", w-size, 0), ("Center", (w-size)//2, (h-size)//2),
                        ("BL", 0, h-size), ("BR", w-size, h-size)]:
        for stage, image in [("pre", fixed), ("post", sharp)]:
            panels.append((f"{label} {stage}", image[y:y+size, x:x+size]))
    comparison(output/"deconvolution.png", panels, limits=limits, zoom=2)
    output_metrics["deconvolution"] = deconvolution_report(fixed, sharp, tile=96)
    return output_metrics


def run(folder, output, **options):
    report_directory(output)
    light, cases, dust, sources = calibration_cases(
        folder, **{key: options.pop(key) for key in ("dark_rate", "adu_per_offset", "bias_adu", "combine")
                   if key in options})
    mask = star_mask(light)
    metrics = {"calibration_sources": sources, "calibration": {}}
    for label, frame in cases.items():
        comparison(output/f"{label}.png", [("Before", light), (label.replace("_", " "), frame)])
        metrics["calibration"][label] = flat_metrics(frame, mask, dust)
    stack_file = options.pop("stack", None)
    stack = read(stack_file)[0] if stack_file else cases.get("real_full", cases["fully_synthetic"])
    metrics.update(background_and_deconvolution(stack, output, **options))
    write_report(output/"metrics.json", metrics)
    return metrics


def write_report(path, report):
    def clean(value):
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items()}
        if isinstance(value, (tuple, list)):
            return [clean(item) for item in value]
        if isinstance(value, (float, np.floating)) and not np.isfinite(value):
            return None
        if isinstance(value, np.generic):
            return value.item()
        return value
    Path(path).write_text(json.dumps(clean(report), indent=2, allow_nan=False)+"\n")
