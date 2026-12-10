"""Standalone calibration, background extraction and deconvolution CLI."""
import argparse
import importlib
import json
from pathlib import Path

import numpy as np

from research.background_extraction.model import auto_crop, extract
from research.deconvolution.model import deconvolve
from .demo import generate
from .harness import run
from .io import read, star_mask, write
from .models import calibrate, synth_bias, synth_dark, synth_dark_flat, synth_flat


def box_value(args):
    if args.crop_json:
        return json.loads(args.crop_json.read_text())
    return args.crop


def add_crop(parser):
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--crop", type=int, nargs=4, metavar=("X0", "Y0", "X1", "Y1"))
    choice.add_argument("--crop-json", type=Path, help="JSON array [x0,y0,x1,y1]")
    parser.add_argument("--coverage", type=Path, help="FITS or NPY coverage map")


def coverage_value(args):
    return read(args.coverage)[0] if args.coverage else None


def add_method(parser):
    parser.add_argument("--method", choices=["rbf", "spline", "kriging"], default="rbf")


def add_deconvolution(parser):
    parser.add_argument("--correct-only", action="store_true")
    parser.add_argument("--sharpen-stars", type=float, default=0.25)
    parser.add_argument("--adjust-star-halos", type=float, default=0)
    parser.add_argument("--sharpen-nonstellar", type=float, default=0.1)
    parser.add_argument("--psf-diameter", type=float)
    parser.add_argument("--per-channel", action="store_true")
    parser.add_argument("--tile", type=int, default=128)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo")
    demo.add_argument("folder", type=Path)
    harness = commands.add_parser("compare")
    harness.add_argument("folder", type=Path)
    harness.add_argument("output", type=Path)
    harness.add_argument("--stack", type=Path)
    graxpert = harness.add_mutually_exclusive_group()
    graxpert.add_argument("--graxpert-output", type=Path)
    graxpert.add_argument("--run-graxpert", action="store_true")
    harness.add_argument("--bias-adu", type=float)
    harness.add_argument("--adu-per-offset", type=float)
    harness.add_argument("--dark-rate", type=float, default=0)
    harness.add_argument("--combine", choices=["median", "sigma"], default="median")
    add_crop(harness)
    add_method(harness)
    flat = commands.add_parser("synth_flat")
    flat.add_argument("output", type=Path)
    flat.add_argument("lights", nargs="*", type=Path)
    flat.add_argument("--dark", type=Path)
    flat.add_argument("--sky-models", nargs="+", type=Path)
    flat.add_argument("--shape", nargs=2, type=int)
    flat.add_argument("--method", choices=["cos4", "polynomial"], default="cos4")
    flat.add_argument("--fit-reference", type=Path)
    flat.add_argument("--mote", nargs=5, type=float, action="append", default=[])
    flat.add_argument("--combine", choices=["median", "sigma"], default="median")
    bias = commands.add_parser("synth_bias")
    bias.add_argument("reference", type=Path)
    bias.add_argument("output", type=Path)
    bias.add_argument("--library", nargs="+", type=Path)
    bias.add_argument("--overscan", type=Path)
    bias.add_argument("--adu-per-offset", type=float)
    for name in ("synth_dark", "synth_dark_flat"):
        dark = commands.add_parser(name)
        dark.add_argument("bias", type=Path)
        dark.add_argument("output", type=Path)
        dark.add_argument("--exposure", type=float, required=True)
        dark.add_argument("--rate", type=float, default=0)
        dark.add_argument("--temperature", type=float, default=0)
        dark.add_argument("--reference-temperature", type=float, default=0)
        dark.add_argument("--doubling", type=float, default=6)
        dark.add_argument("--glow", type=Path)
        dark.add_argument("--hot-rate", type=Path)
        if name == "synth_dark_flat":
            dark.add_argument("--matched-dark", type=Path)
            dark.add_argument("--dark-exposure", type=float)
    calibration = commands.add_parser("calibrate")
    for name in ("light", "dark", "flat", "dark_flat", "output"):
        calibration.add_argument(name, type=Path)
    background = commands.add_parser("background")
    background.add_argument("input", type=Path)
    background.add_argument("output", type=Path)
    background.add_argument("--preview", type=Path)
    background.add_argument("--ai-plugin", metavar="MODULE:CLASS")
    background.add_argument("--exclude-mask", type=Path)
    background.add_argument("--grid", type=int, default=10)
    background.add_argument("--smoothing", type=float, default=0.01)
    background.add_argument("--correction", choices=["subtract", "divide"], default="subtract")
    background.add_argument("--no-crop", action="store_true")
    add_crop(background)
    add_method(background)
    blur = commands.add_parser("deconvolve")
    blur.add_argument("input", type=Path)
    blur.add_argument("output", type=Path)
    add_deconvolution(blur)
    args = parser.parse_args()
    command = args.command
    if command == "demo":
        generate(args.folder)
        return
    if command == "compare":
        run(args.folder, args.output, box=box_value(args), coverage=coverage_value(args),
            method=args.method, stack=args.stack, graxpert_output=args.graxpert_output,
            run_graxpert=args.run_graxpert,
            bias_adu=args.bias_adu, adu_per_offset=args.adu_per_offset, dark_rate=args.dark_rate,
            combine=args.combine)
        return
    if command == "synth_flat":
        if args.lights:
            lights = [read(path)[0] for path in args.lights]
            sky = [read(path)[0] for path in args.sky_models] if args.sky_models else None
            result = synth_flat(lights, dark=read(args.dark)[0] if args.dark else 0,
                                mask=np.stack([star_mask(light) for light in lights]),
                                sky_models=sky, combine=args.combine)
        elif args.fit_reference:
            from .models import fit_optical
            result = fit_optical(read(args.fit_reference)[0], args.method)
        elif args.shape:
            result = synth_flat(shape=tuple(args.shape), method=args.method, motes=args.mote)
        else:
            parser.error("synth_flat needs lights, --fit-reference or --shape")
    elif command == "synth_bias":
        image, header = read(args.reference)
        library = [read(item)[0] for item in args.library] if args.library else None
        result = synth_bias(image.shape, library=library,
                            overscan=read(args.overscan)[0] if args.overscan else None,
                            offset=header.get("OFFSET"), adu_per_offset=args.adu_per_offset,
                            floor_frame=image)
    elif command in {"synth_dark", "synth_dark_flat"}:
        options = dict(rate=args.rate, temperature=args.temperature,
                       reference_temperature=args.reference_temperature, doubling=args.doubling,
                       glow=read(args.glow)[0] if args.glow else 0,
                       hot_rate=read(args.hot_rate)[0] if args.hot_rate else 0)
        if command == "synth_dark_flat":
            result = synth_dark_flat(read(args.bias)[0], args.exposure, **options,
                                     matched_dark=read(args.matched_dark)[0] if args.matched_dark else None,
                                     dark_exposure=args.dark_exposure)
        else:
            result = synth_dark(read(args.bias)[0], args.exposure, **options)
    elif command == "calibrate":
        result = calibrate(*(read(path)[0] for path in [args.light, args.dark, args.flat, args.dark_flat]))
    elif command == "background":
        image, _ = read(args.input)
        box = box_value(args)
        if box is None and not args.no_crop:
            box = auto_crop(image, coverage_value(args))
        ai = None
        if args.ai_plugin:
            module, name = args.ai_plugin.split(":", 1)
            ai = getattr(importlib.import_module(module), name)()
        result, _, _ = extract(image, box=box, method=args.method, ai=ai,
                               correction=args.correction, grid=args.grid, smoothing=args.smoothing,
                               exclude=read(args.exclude_mask)[0] if args.exclude_mask else None)
        if args.preview:
            from PIL import ImageDraw
            from .io import display
            pixels = result[np.isfinite(result)]
            preview = display(image, np.percentile(pixels, [1, 99.8]))
            if box:
                x0, y0, x1, y1 = box
                ImageDraw.Draw(preview).rectangle((x0, y0, x1-1, y1-1), outline="red", width=2)
            preview.save(args.preview)
    else:
        options = vars(args).copy()
        for key in ("command", "input", "output"):
            del options[key]
        result = deconvolve(read(args.input)[0], **options)
    write(args.output, result)


if __name__ == "__main__":
    main()
