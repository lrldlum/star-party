"""PSF accuracy gate, part 3 (host, stdlib only). Compares measure_psf() with Siril 1.2 findstar (Gaussian PSF):

  A (the gate) native FWHM: ours (superpixel fit + box correction, native px) vs Siril on the full-resolution
    debayered frame (green channel) = <native dir>/<frame>.native.lst
  B (same pixels) our raw grid fit vs Siril on the identical superpixel frame = <work dir>/<frame>_sp.lst

Gate (plan F5): every frame within 10 % on A. Usage: python3 compare.py <work dir> <native dir>"""
import json
import math
import statistics as st
import sys
from pathlib import Path


def siril_median(lst: Path) -> tuple[float, int] | None:
    if not lst.exists():
        return None
    hdr, fw = None, []
    for line in lst.read_text().splitlines():
        if line.startswith("#"):
            hdr = [c.strip() for c in line.lstrip("#").split("\t")]
            continue
        d = dict(zip(hdr or [], line.split("\t")))
        try:
            fx, fy = float(d["FWHMx [px]"]), float(d["FWHMy [px]"])
        except (KeyError, ValueError):
            continue
        if fx > 0 and fy > 0:
            fw.append(math.sqrt(fx * fy))
    return (st.median(fw), len(fw)) if fw else None


def pct(a, b):
    return round(100.0 * (a - b) / b, 2)


work, native = Path(sys.argv[1]), Path(sys.argv[2])
ours = json.loads((work / "ours.json").read_text())
rows = []
for stem, o in ours.items():
    new = o["new"]
    a = siril_median(native / f"{stem}.native.lst")
    b = siril_median(work / f"{stem}_sp.lst")
    r = {"frame": stem[-4:], "ours_native_px": new["fwhm_px"], "ours_native_as": new["fwhm_as"], "ours_stars": new["n"],
         "old_assess_px": o["old_fwhm_px"], "hfr_px": new["hfr_px"], "round_pct": new["round_pct"], "ecc": new["ecc"],
         "seconds": o["seconds"]}
    if a:
        r.update(siril_native_px=round(a[0], 3), siril_native_stars=a[1], A_pct=pct(new["fwhm_px"], a[0]),
                 old_vs_siril_native_pct=pct(o["old_fwhm_px"], a[0]))
    if b and new.get("fwhm_grid_px"):
        r.update(siril_grid_px=round(b[0], 3), ours_grid_px=new["fwhm_grid_px"], B_pct=pct(new["fwhm_grid_px"], b[0]))
    rows.append(r)
A = [r["A_pct"] for r in rows if "A_pct" in r]
B = [r["B_pct"] for r in rows if "B_pct" in r]
old = [r["old_vs_siril_native_pct"] for r in rows if "old_vs_siril_native_pct" in r]
summary = {"frames": len(rows), "A_compared": len(A), "A_median_pct": st.median(A) if A else None,
           "A_max_abs_pct": max(map(abs, A)) if A else None, "B_median_pct": st.median(B) if B else None,
           "B_max_abs_pct": max(map(abs, B)) if B else None, "old_assess_median_pct": st.median(old) if old else None,
           "median_seconds": st.median([r["seconds"] for r in rows]),
           "tolerance_pct": 10.0}
summary["pass"] = len(A) == len(rows) > 0 and summary["A_max_abs_pct"] <= 10.0
(work / "gate.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
for r in rows:
    print(r)
print(json.dumps(summary))
sys.exit(0 if summary["pass"] else 1)
