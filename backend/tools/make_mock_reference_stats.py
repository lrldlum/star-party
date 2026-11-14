"""Regenerate app/engine/data/reference_stats_mock.json.

MOCK DATA. These are NOT statistics of AstroBin images. They are look statistics of the Star Party
sample masters (procedural M42 render, design/assets/make_channels.py) processed the way community
images in each palette usually look (HaRGB, HOO, SHO; a small sky pedestal and a saturation boost).
They let the Auto flow be built and tested without an AstroBin API key. With ASTROBIN_API_KEY and
ASTROBIN_API_SECRET set, the real provider is used instead.

    python tools/make_mock_reference_stats.py [/path/to/sample/masters]
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.engine import auto  # noqa: E402

SAMPLES = Path(sys.argv[1] if len(sys.argv) > 1 else "/workspace/astro/design/_proto/hosted/master")


def lin(name):
    return (np.asarray(Image.open(SAMPLES / f"{name}.jpg"), np.float32) / 255.0) ** 2.2


def look(img, pedestal, sat):
    """Typical finishing: lift the sky a little, boost saturation around the luminance."""
    lum = img.mean(axis=2, keepdims=True)
    out = lum + (img - lum) * sat
    return np.clip(pedestal + (1 - pedestal) * out, 0, 1)


def main():
    color, ha, o3 = lin("color"), lin("Ha"), lin("OIII")
    sii = np.asarray(Image.fromarray((ha ** (1 / 2.2) * 255).astype(np.uint8)).resize((350, 200)).resize((700, 400)),
                     np.float32) / 255.0
    sii = (sii * 0.6) ** 2.2  # stand-in SII: softer, fainter Ha structure
    rows = []
    for i, (scale, ped, sat) in enumerate([(0.8, 0.04, 1.25), (1.0, 0.06, 1.35), (1.25, 0.05, 1.15)]):
        img = np.array(color, np.float32, copy=True)
        img[..., 0] = auto.add_line(img[..., 0], auto.continuum_subtract(ha, img[..., 0]), scale)
        sp = auto.stretch_params(color, headroom=auto.AUTO_HEADROOM)  # finished like a careful imager: base stretch, Ha core rolled off, not clipped
        rows.append(("HaRGB", look(auto.auto_render(auto.apply_stretch(color, sp), auto.apply_stretch(img, sp, clip=False)), ped, sat)))
    # one HaRGB made from a mono RGB set blended with OSC color (the "full data" party), finished the same way
    from app.engine.channels import blend_rgb_into_color
    rgb = blend_rgb_into_color(color, auto.combine_rgb(lin("R"), lin("G"), lin("B")), 0.5)
    img = np.array(rgb, np.float32, copy=True)
    img[..., 0] = auto.add_line(img[..., 0], auto.continuum_subtract(ha, img[..., 0]), 1.2)
    sp = auto.stretch_params(rgb, headroom=auto.AUTO_HEADROOM)
    rows.append(("HaRGB", look(auto.auto_render(auto.apply_stretch(rgb, sp), auto.apply_stretch(img, sp, clip=False)), 0.05, 1.25)))
    for g, ped, sat in [(0.2, 0.05, 1.2), (0.35, 0.04, 1.3)]:
        rows.append(("HOO", look(auto.hoo(ha, o3, g), ped, sat)))
    for ped, sat in [(0.05, 1.2), (0.04, 1.1)]:
        rows.append(("SHO", look(auto.sho(sii, ha, o3), ped, sat)))
    out = {"_note": "MOCK reference statistics (Star Party sample masters in typical palettes), not AstroBin data",
           "M42": [{"title": f"Sample reference {i + 1} ({p}, mock)", "url": f"mock://reference/M42/{i + 1}",
                    "palette": p, "source": "mock", "stats": auto.image_stats(im)} for i, (p, im) in enumerate(rows)]}
    p = Path(__file__).resolve().parents[1] / "app/engine/data/reference_stats_mock.json"
    p.write_text(json.dumps(out, indent=1))
    print(p, len(out["M42"]))


if __name__ == "__main__":
    main()
