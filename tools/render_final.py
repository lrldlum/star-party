#!/usr/bin/env python3
"""Stack a folder of lights and run the Live View post-process chain.

The raw stack is built in a temporary session with the host engine, then
discarded. Two pictures are written:

* ``final_16bit.png`` and ``final.jpg`` — the full chain (and auto-calibration
  when that module is on this build and ``--calibrate`` is set)
* ``control_16bit.png`` and ``control.jpg`` — the same lights with no
  calibration and no post-processing, only the current Live stretch

Example, for the IC 342 acceptance set::

    python3 tools/render_final.py /path/to/lights --out /path/to/out --calibrate

Auto-calibration is optional. If ``app.engine.autocal.calibrate_session`` or
``StackSession.auto_calibrate`` is not there yet, ``--calibrate`` is reported
and the stack continues without it.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

LIGHT_SUFFIXES = {".fit", ".fits", ".fts"}


def light_paths(folder: Path) -> list[Path]:
    found = []
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.suffix.lower() not in LIGHT_SUFFIXES:
            continue
        stem = path.name.lower()
        if stem.startswith(("dark", "flat", "bias", "master")):
            continue
        found.append(path)
    return found


def maybe_autocalibrate(session, folder: Path, enabled: bool) -> dict:
    """Use the parallel auto-calibration work when it is importable. Otherwise say so."""
    if not enabled:
        return {"applied": False, "reason": "not requested"}
    hook = None
    try:
        from app.engine import autocal
        hook = getattr(autocal, "calibrate_session", None)
    except ImportError:
        hook = None
    if not callable(hook):
        hook = getattr(session, "auto_calibrate", None)
    if not callable(hook):
        return {"applied": False, "reason": "auto-calibration is not on this build"}
    try:
        detail = hook(session, folder)
    except TypeError:
        detail = hook(session)
    return {"applied": True, "detail": detail}


def _acceptance_settings() -> dict:
    from app.engine.postprocess.settings import defaults
    settings = defaults()
    settings["view"] = "processed"
    for step in settings["steps"].values():
        step["enabled"] = True
    settings["steps"]["stretch"]["saturation"] = 1.15
    settings["steps"]["deconv"]["strength"] = 0.6
    settings["steps"]["deconv"]["iterations"] = 6
    settings["steps"]["star_reduction"]["strength"] = 0.45
    settings["steps"]["noise"]["strength"] = 0.25
    return settings


def _stack(paths: list[Path], work: Path, *, calibrate: bool):
    from app.engine.session import StackSession
    session = StackSession.create(work / "session", name="render-final")
    session.join("host", "Host", host=True)
    note = maybe_autocalibrate(session, paths[0].parent, calibrate)
    accepted = 0
    rejected = []
    for path in paths:
        rec = session.add_sub("host", path, filename=path.name)
        if rec.get("status") == "accepted":
            accepted += 1
        elif not rec.get("duplicate"):
            rejected.append({"file": path.name, "reason": rec.get("reason")})
    if accepted < 1:
        raise SystemExit("no light was accepted: " + json.dumps(rejected[:8]))
    session.integrate()
    return session.linear_master(), {"accepted": accepted, "rejected": rejected, "calibration": note}


def render(folder: Path, out: Path, *, calibrate: bool = False, settings: dict | None = None) -> dict:
    from app.engine.outputs import write_jpeg, write_png16
    from app.engine.postprocess.runner import run_chain
    from app.engine.stretch import live_autostretch

    folder = Path(folder)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    paths = light_paths(folder)
    if not paths:
        raise SystemExit(f"no lights in {folder}")
    cfg = settings if settings is not None else _acceptance_settings()
    with tempfile.TemporaryDirectory(prefix="render-final-") as tmp:
        work = Path(tmp)
        final_linear, stats = _stack(paths, work / "final", calibrate=calibrate)
        control_linear, _control_stats = _stack(paths, work / "control", calibrate=False)
        processed, report = run_chain(
            final_linear, cfg,
            context={"root": str(work), "cache_dir": str(work / "gaia"), "solve": True, "network": False},
        )
        control, _live = live_autostretch(control_linear, flatten=False)
    write_png16(out / "final_16bit.png", processed)
    write_jpeg(out / "final.jpg", processed, quality=92)
    write_png16(out / "control_16bit.png", control)
    write_jpeg(out / "control.jpg", control, quality=92)
    summary = {
        "lights": len(paths),
        "accepted": stats["accepted"],
        "rejected": stats["rejected"],
        "calibration": stats["calibration"],
        "postprocess": report,
        "outputs": {
            "final_png": str(out / "final_16bit.png"),
            "final_jpeg": str(out / "final.jpg"),
            "control_png": str(out / "control_16bit.png"),
            "control_jpeg": str(out / "control.jpg"),
        },
    }
    (out / "render_final.json").write_text(json.dumps(summary, indent=2, default=str) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stack lights and render the post-process chain.")
    parser.add_argument("folder", type=Path, help="Folder of light FITS files")
    parser.add_argument("--out", type=Path, required=True, help="Where to write the PNG, JPEG and control")
    parser.add_argument("--calibrate", action="store_true", help="Use auto-calibration when that module exists")
    parser.add_argument("--settings", type=Path, help="JSON settings. Default turns every step on.")
    args = parser.parse_args(argv)
    settings = None
    if args.settings is not None:
        from app.engine.postprocess.settings import normalize
        settings = normalize(json.loads(args.settings.read_text(encoding="utf-8")))
    summary = render(args.folder, args.out, calibrate=args.calibrate, settings=settings)
    print(json.dumps({
        "lights": summary["lights"],
        "accepted": summary["accepted"],
        "calibration": summary["calibration"],
        "seconds": (summary["postprocess"] or {}).get("seconds"),
        "outputs": summary["outputs"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
