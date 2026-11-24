"""PSF accuracy gate, part 1 (runs in the api image): for each raw light, write the 2x2 superpixel frame that
measure_psf() measures (for Siril to measure the very same pixels), and record measure_psf() and the old assess()
FWHM. Usage: python measure.py <lights dir> <work dir>"""
import json
import sys
import time
from pathlib import Path

import numpy as np
from astropy.io import fits

sys.path.insert(0, "/srv")
from app.engine.debayer import debayer  # noqa: E402
from app.engine.fitsio import load_fits  # noqa: E402
from app.engine.stars import assess, detect_stars, luminance, measure_psf, superpixel  # noqa: E402

src, work = Path(sys.argv[1]), Path(sys.argv[2])
work.mkdir(parents=True, exist_ok=True)
out = {}
for f in sorted(src.glob("*.fit*")):
    data, _, info = load_fits(f)
    cfa = data.ndim == 2 and bool(info.bayerpat)
    sp = superpixel(data) if cfa else np.asarray(data, np.float32)
    fits.PrimaryHDU(sp.astype(np.float32)).writeto(work / f"{f.stem}_sp.fit", overwrite=True)
    t0 = time.time()
    new = measure_psf(data, cfa=cfa, saturation=65535.0)
    dt = time.time() - t0
    rgb = debayer(data, info.bayerpat) if cfa else np.repeat(data[..., None], 3, axis=2)
    old = assess(detect_stars(luminance(rgb)))
    out[f.stem] = {"new": new.to_dict(info.pixscale), "seconds": round(dt, 3), "old_fwhm_px": round(old.fwhm, 3),
                   "pixscale": info.pixscale, "cfa": cfa, "shape": list(data.shape)}
    print(f.stem, out[f.stem], flush=True)
(work / "ours.json").write_text(json.dumps(out, indent=1))
