"""Peak RSS per step of recalibrating one real-size light (QA 44e5528 P3-6).

Run inside the api image with a docker memory cap, e.g.
  docker run --rm --network none --memory 4g --memory-swap 4g -v backend:/srv -v share:/share:ro -v out:/out \
      repo-api:latest python tools/mem_recal_probe.py /share /out/work [steps|whole|ingest]
Peak RSS per step = VmHWM after the step (VmHWM reset to the current RSS before it, /proc/self/clear_refs 5).
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _status(key: str) -> int:
    for line in open("/proc/self/status"):
        if line.startswith(key + ":"):
            return int(line.split()[1]) * 1024
    return 0


def rss() -> int:
    return _status("VmRSS")


def reset_peak() -> None:
    try:
        with open("/proc/self/clear_refs", "w") as fh:
            fh.write("5")
    except OSError:
        pass


def peak() -> int:
    return _status("VmHWM")


MB = 1024 * 1024


class AnonPeak:
    """RssAnon (private memory) sampled every 5 ms: VmHWM also counts mapped file pages, which the kernel can drop."""
    def __init__(self):
        import threading
        self.peak = 0
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _run(self):
        while not self._stop.is_set():
            self.peak = max(self.peak, _status("RssAnon"))
            self._stop.wait(0.005)

    def reset(self):
        self.peak = _status("RssAnon")


class Steps:
    def __init__(self):
        self.rows = []
        self.anon = AnonPeak()

    def run(self, name, fn, *a, **k):
        import gc
        gc.collect()
        base = rss()
        abase = _status("RssAnon")
        reset_peak()
        self.anon.reset()
        t0 = time.perf_counter()
        res = fn(*a, **k)
        dt = time.perf_counter() - t0
        p = peak()
        self.rows.append({"step": name, "base_mb": round(base / MB), "peak_mb": round(p / MB),
                          "over_base_mb": round((p - base) / MB), "after_mb": round(rss() / MB), "s": round(dt, 2),
                          "anon_base_mb": round(abase / MB), "anon_peak_mb": round(self.anon.peak / MB),
                          "anon_over_base_mb": round((self.anon.peak - abase) / MB)})
        print(json.dumps(self.rows[-1]), flush=True)
        return res


def main(share: str, work: str, mode: str = "both") -> None:
    from app.engine.session import StackSession, _bin
    from app.engine.fitsio import load_fits
    from app.engine.calibration import cosmetic_correct
    from app.engine.debayer import debayer
    from app.engine.align import warp, Transform
    from app.engine.stars import detect_stars
    from app.engine.stars import luminance

    share, work = Path(share), Path(work)
    shutil.rmtree(work, ignore_errors=True)
    lights = sorted((share / "Light").rglob("*.fit"))[:2]
    bias = sorted((share / "Bias").glob("*.fit"))
    darks = sorted((share / "Dark").glob("*.fit"))
    flats = sorted((share / "Flat").glob("*.fit"))
    s = StackSession.create(work, live={"write_outputs": False})
    s.join("1", "probe", host=True)
    for p in lights:
        r = s.add_sub("1", p, integrate_now=False)
        print("light", p.name, r["status"], r.get("process_s"), flush=True)
    st = Steps()
    st.run("set_calibration (masters 2+2+2)", s.set_calibration, "1", "default", bias=bias, darks=darks, flats=flats)
    sid = [k for k, v in s.m["subs"].items() if v["status"] == "accepted" and v["id"] != s.m["reference"]["sub"]][0]
    out = {"rss_start_mb": round(rss() / MB)}
    if mode in ("both", "steps"):
        cal = st.run("load masters (_load_calibration)", s._load_calibration, "1", "default")
        data, _, info = st.run("load_fits raw light", load_fits, s._raw_path(sid))
        is_cfa = bool(info.bayerpat)
        data = st.run("cal.apply", cal.apply, data, info.exptime, bayer=is_cfa)
        data, _ = st.run("cosmetic_correct", cosmetic_correct, data, cfa=is_cfa)
        rgb = st.run("debayer", debayer, data, info.bayerpat)
        del data
        rgb = _bin(rgb, 1)
        stars = st.run("detect_stars(luminance)", lambda: detect_stars(luminance(rgb)))
        tr = Transform.from_dict(s.m["subs"][sid]["transform"])
        aligned = st.run("warp", warp, rgb, tr, tuple(s.m["reference"]["shape"]))
        del rgb
        st.run("star_ratio", s._star_ratio, aligned, s.m["reference"])
        st.run("np.save cache", np.save, work / "probe_cache.npy", aligned.astype(np.float32))
        del aligned, cal
    if mode in ("both", "whole"):
        import gc
        gc.collect()
        # force a redo of every kept light (generation bump), measured as one call
        with s._locked():
            s.m["calibration"]["1"]["default"]["generation"] += 1
        res = st.run("recalibrate() whole call", s.recalibrate, "1", "default", integrate_now=False)
        out["recalibrated"] = len(res["recalibrated"])
        out["per_light_s"] = round(st.rows[-1]["s"] / max(1, len(res["recalibrated"])), 2)
    if mode == "ingest":  # a light calibrated on arrival (masters present): add_sub, as an ingest worker runs it
        extra = sorted((share / "Light").rglob("*.fit"))[2:4]
        s._load_calibration("1", "default")
        for p in extra:
            r = st.run(f"add_sub calibrated light {p.name[-8:-4]}", s.add_sub, "1", p, integrate_now=False)
            out.setdefault("ingest", []).append({"status": r["status"], "process_s": r.get("process_s")})
    out["steps"] = st.rows
    out["peak_overall_mb"] = max(r["peak_mb"] for r in st.rows)
    out["anon_peak_overall_mb"] = max(r["anon_peak_mb"] for r in st.rows)
    (work.parent / f"probe_{mode}.json").write_text(json.dumps(out, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != "steps"}))


if __name__ == "__main__":
    main(*sys.argv[1:])
