"""Build sample outputs for the core stacking engine (synthetic two-rig party).

    PYTHONPATH=backend python scripts/engine_demo.py OUT_DIR

Writes the linear master FITS, the stretched 16-bit TIFF/PNG and share JPEG,
plus before/after comparison images. Nothing is uploaded anywhere.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from app.engine import synth
from app.engine.debayer import debayer
from app.engine.outputs import to_uint8
from app.engine.session import StackSession
from app.engine.stretch import StretchParams, apply_stretch, channel_balance


def linear_view(img):
    lo, hi = np.nanmin(img), np.nanmax(img)
    return np.nan_to_num(np.clip((img - lo) / (hi - lo), 0, 1))


def label(arr, text):
    im = Image.fromarray(to_uint8(arr))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, im.width, 22], fill=(0, 0, 0))
    d.text((6, 5), text, fill=(255, 255, 255))
    return im


def montage(images, cols, path):
    w, h = images[0].size
    rows = (len(images) + cols - 1) // cols
    canvas = Image.new("RGB", (w * cols, h * rows), (20, 20, 20))
    for i, im in enumerate(images):
        canvas.paste(im, ((i % cols) * w, (i // cols) * h))
    canvas.save(path)
    return path


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    sky = synth.make_sky(seed=7, n_stars=900, extent_arcsec=1800)
    sky.nebula = [(60.0, -40.0, 220.0, 5.0, (1.0, 0.25, 0.35)), (-150.0, 120.0, 120.0, 2.5, (0.35, 0.8, 1.0))]
    justin = synth.Rig(name="justin", width=900, height=640, scale=1.29, seed=11, vignetting=0.3)
    friend = synth.Rig(name="amy", width=640, height=480, scale=1.94, rotation_deg=37, flip=True, seed=22,
                       focallen=400, instrument="ZWO ASI533MC Pro", telescope="80mm refractor",
                       response=(0.8, 1.0, 0.7), aperture_factor=0.45, fwhm_arcsec=3.6, vignetting=0.2)
    raw = out / "raw"
    rng = np.random.default_rng(3)
    files = {"justin": [], "amy": []}
    for rig, n, exp in ((justin, 8, 120.0), (friend, 6, 180.0)):
        for i in range(n):
            data = synth.make_light(sky, rig, exp, tuple(rng.uniform(-15, 15, 2)), index=i, satellite=(rig is justin and i == 4))
            files[rig.name].append(synth.write_asiair_fits(raw / f"{rig.name}_Light_{i:03d}.fits", data, rig, exptime=exp, sky=sky, index=i))
    cal = {}
    for rig in (justin, friend):
        exp = 120.0 if rig is justin else 180.0
        cal[rig.name] = {
            "bias": [synth.write_asiair_fits(raw / f"{rig.name}_bias_{i}.fits", synth.make_bias(rig, i), rig, "Bias", 0) for i in range(5)],
            "darks": [synth.write_asiair_fits(raw / f"{rig.name}_dark_{i}.fits", synth.make_dark(rig, exp, i), rig, "Dark", exp) for i in range(5)],
            "flats": [synth.write_asiair_fits(raw / f"{rig.name}_flat_{i}.fits", synth.make_flat(rig, index=i), rig, "Flat", 1) for i in range(5)],
        }
    s = StackSession.create(out / "stack", name="M42 Star Party demo")
    s.join("justin", "Justin", host=True)
    s.join("amy", "Amy")
    for who in ("justin", "amy"):
        s.set_calibration(who, **cal[who])
    order = [x for pair in zip(files["justin"], files["amy"] + [None] * 2) for x in pair if x]
    for p in order:
        who = "justin" if p.name.startswith("justin") else "amy"
        rec = s.add_sub(who, p)
        print(f"{p.name}: {rec['status']} {rec.get('reason') or ''}")
    linear = s.linear_master()
    single = debayer(synth.make_light(sky, justin, 120.0, index=99), "RGGB")
    views = {
        "before_single_raw_sub_linear.png": label(linear_view(single), "BEFORE: one raw 120s sub, linear"),
        "before_master_linear.png": label(linear_view(linear), "BEFORE: linear master (unstretched)"),
    }
    variants = [
        ("before_stf_no_color.png", "STF linked, no BN / no color cal (green cast)",
         StretchParams(background_neutralization=False, color_calibration="none")),
        ("after_stf_default.png", "AFTER: STF linked + BN + star color cal (default)", StretchParams()),
        ("after_stf_unlinked.png", "STF unlinked", StretchParams(linked=False)),
        ("after_arcsinh.png", "arcsinh (auto, color-preserving)", StretchParams(mode="arcsinh")),
        ("after_ghs.png", "GHS (auto D, b=6)", StretchParams(mode="ghs")),
    ]
    stats = {}
    for name, text, p in variants:
        disp, rep = apply_stretch(linear, p)
        views[name] = label(disp, text)
        stats[name] = {"balance": channel_balance(disp), "gains": rep.color_gains, "median": float(np.median(disp))}
    for name, im in views.items():
        im.save(out / name)
    montage([views["before_master_linear.png"], views["before_stf_no_color.png"], views["after_stf_default.png"],
             views["after_stf_unlinked.png"], views["after_arcsinh.png"], views["after_ghs.png"]], 3,
            out / "before_after_montage.png")
    summary = {"seconds": round(time.time() - t0, 1), "status": {k: v for k, v in s.status().items() if k in ("counts", "outputs", "last_integration", "last_render")},
               "contributions": s.contributions(), "stretch_variants": stats}
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    print(json.dumps(summary["stretch_variants"], indent=1))
    print("outputs in", out)


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "engine_demo_out"))
