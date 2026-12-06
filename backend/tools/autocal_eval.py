"""Stack a folder of lights with and without synthetic calibration, and report the difference.

QA runs this on a folder of real lights (IC 342, about 89 ASI2600MC frames)::

    cd backend && python3 tools/autocal_eval.py /path/to/lights

The work directories are temporary and removed before the script returns, including on failure.
Nothing is written next to the lights. The live path waits for 16 frames; this script builds from
every light in the folder so a partial set can be compared too.

Amp glow is not removed. It needs real darks. See docs/autocal.md.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

# Allow `python3 tools/autocal_eval.py` from backend/ without an installed package.
_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def metrics(image: np.ndarray) -> dict:
    """Background flatness, dust-donut amplitude, hot pixels, sky noise, and star FWHM of one master."""
    from scipy.ndimage import gaussian_filter, median_filter

    from app.engine.stars import detect_stars

    lum = np.asarray(image.mean(axis=2) if image.ndim == 3 else image, np.float32)
    finite = np.isfinite(lum)
    if int(finite.sum()) < 32:
        return {"background_flatness_rms": None, "dust_donut_amplitude": None, "hot_pixel_count": 0,
                "background_noise": None, "star_fwhm_px": None}
    filled = np.where(finite, lum, float(np.median(lum[finite]))).astype(np.float32)
    h, w = filled.shape
    ys = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
    xs = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
    step = max(1, int(max(h, w) / 48))
    vv = filled[::step, ::step].ravel()
    YY, XX = np.meshgrid(ys[::step, 0], xs[0, ::step], indexing="ij")
    common = min(vv.size, XX.size)
    A = np.column_stack([np.ones(common), XX.ravel()[:common], YY.ravel()[:common]])
    coef = np.linalg.lstsq(A, vv[:common], rcond=None)[0]
    plane = coef[0] + coef[1] * xs + coef[2] * ys
    resid = filled - plane.astype(np.float32)
    sky = finite & (filled <= np.percentile(filled[finite], 60))
    sigma = max(h, w) / 16.0
    smooth = gaussian_filter(resid, sigma)
    flatness = float(np.sqrt(np.mean((smooth[sky] - np.mean(smooth[sky])) ** 2))) if sky.any() else None
    band = gaussian_filter(resid, 2.0) - gaussian_filter(resid, 8.0)
    dust = float(np.sqrt(np.mean(band[sky] ** 2))) if sky.any() else None
    med = float(np.median(filled[finite]))
    mad = 1.4826 * float(np.median(np.abs(filled[finite] - med))) or 1e-6
    local = median_filter(filled, size=3)
    hot = (filled > med + 8.0 * mad) & (local < med + 3.0 * mad) & finite
    hp = filled - median_filter(filled, size=9)
    noise_pix = sky & np.isfinite(hp)
    noise = float(1.4826 * np.median(np.abs(hp[noise_pix] - np.median(hp[noise_pix])))) if noise_pix.any() else None
    try:
        stars = detect_stars(filled)
        fwhm = float(np.median(stars.fwhm)) if len(stars) else None
    except Exception:
        fwhm = None
    return {
        "background_flatness_rms": None if flatness is None else round(flatness, 4),
        "dust_donut_amplitude": None if dust is None else round(dust, 4),
        "hot_pixel_count": int(hot.sum()),
        "background_noise": None if noise is None else round(noise, 4),
        "star_fwhm_px": None if fwhm is None else round(fwhm, 3),
    }


def _lights(folder: Path, max_frames: int | None) -> list[Path]:
    paths = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in {".fits", ".fit", ".fts"})
    if max_frames:
        paths = paths[:max_frames]
    if not paths:
        raise SystemExit(f"no FITS lights in {folder}")
    return paths


def _master(root: Path) -> np.ndarray:
    for rel in ("outputs/master_linear.npy", "outputs/channels/color/master_linear.npy"):
        path = root / rel
        if path.is_file():
            return np.load(path)
    raise FileNotFoundError(f"no master under {root}")


def _stack(lights: list[Path], enabled: bool, work: Path) -> np.ndarray:
    from app.engine.session import StackSession

    root = work / ("with" if enabled else "without")
    session = StackSession.create(root, name="autocal eval", session_id=("a" if enabled else "b") + "c0ffee1234")
    session.join("1", "qa", host=True)
    if not enabled:
        session.set_autocal("1", "default", False)
    accepted = 0
    for path in lights:
        rec = session.add_sub("1", path, rig="default", integrate_now=False)
        if rec.get("status") == "accepted":
            accepted += 1
    if accepted < 2:
        raise RuntimeError(f"only {accepted} lights were accepted")
    if enabled:
        session.build_autocal("1", "default")
        session.recalibrate("1", "default", integrate_now=True)
    else:
        session.integrate()
    return _master(session.root)


def evaluate(folder: Path, max_frames: int | None = None) -> dict:
    """Stack ``folder`` twice. The temporary sessions are deleted before this returns."""
    lights = _lights(Path(folder), max_frames)
    with tempfile.TemporaryDirectory(prefix="autocal-eval-") as tmp:
        work = Path(tmp)
        without = metrics(_stack(lights, False, work))
        with_cal = metrics(_stack(lights, True, work))
    return {"frames": len(lights), "without": without, "with": with_cal}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare a stack of lights with and without synthetic calibration.")
    parser.add_argument("folder", type=Path, help="directory of light FITS files")
    parser.add_argument("--max-frames", type=int, default=0, help="use only the first N lights (0 = all)")
    args = parser.parse_args(argv)
    report = evaluate(args.folder, args.max_frames or None)
    print(json.dumps(report, indent=2))
    w, o = report["with"], report["without"]
    print(f"frames {report['frames']}")
    print(f"background flatness RMS  without {o['background_flatness_rms']}  with {w['background_flatness_rms']}")
    print(f"dust-donut amplitude     without {o['dust_donut_amplitude']}  with {w['dust_donut_amplitude']}")
    print(f"hot pixels               without {o['hot_pixel_count']}  with {w['hot_pixel_count']}")
    print(f"background noise         without {o['background_noise']}  with {w['background_noise']}")
    print(f"star FWHM px             without {o['star_fwhm_px']}  with {w['star_fwhm_px']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
