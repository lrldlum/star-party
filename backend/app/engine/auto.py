"""Auto blend: pick a recipe from the masters you have, then the candidate whose look is closest to
well-rated reference images of the same target.

Rule-based recipes plus a statistical match. No machine learning, no paid services. The math is
re-implemented here from the published formulas (no script code copied); sources:

* NBRGBCombination (PixInsight; obsolete script, now a process): continuum removal
  C = (N - q*Bb) / (1 - q), q = narrowband bandwidth / broadband bandwidth, then
  channel' = channel + s * (C - median(C)).
  https://docs.afternightastro.org/processes/color-composition/nbrgb-combination.html
  https://www.cloudynights.com/forums/topic/726488-adding-h-beta-oiii-h-alpha-and-sii-in-pixinsight/
* PixelMath HaRGB with continuum subtraction, (Ha*a - R*c)/(a - c) then R + (Ha - med(Ha))*k
  (Bill Blanshan / Mike Cranfield style; see https://cosmicphotons.com/scripts/ and the worked
  example https://smilingj.net/article/2024-01-11-new-technique-to-combine-rgb-and-ha-dat)
* HOO from OSC dual-band (e.g. L-eXtreme on an ASI2600MC): Ha = R, OIII = (G + B)/2;
  R = Ha, G = OIII (or 0.4 Ha + 0.6 OIII), B = OIII.  https://miklosoft.se/combining-channels-with-pixelmath/
* SHO / Hubble palette: R = SII, G = Ha, B = OIII.  https://chaoticnebula.com/pixinsight-channel-integration/
* Foraxx dynamic palette (The Coldest Nights, June 2020): o = OIII^~OIII, ho = (Ha*OIII)^~(Ha*OIII),
  R = o*SII + ~o*Ha, G = ho*Ha + ~ho*OIII, B = OIII (~x = 1 - x, on stretched 0..1 data).
  https://thecoldestnights.com/2020/06/pixinsight-dynamic-narrowband-combinations-with-pixelmath/
  https://theatr.us/software/astro/foraxx
"""

from __future__ import annotations

import io
import json
import math
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np

from .channels import COLOR, _robust, combine_rgb

DUALBAND = re.compile(r"l[\s_-]?extreme|l[\s_-]?enhance|l[\s_-]?ultimate|alp[\s_-]?t|nbz|duo|dual|tri[\s_-]?band|quad|antlia\s*alp|idas\s*nb", re.I)
BANDWIDTH_NM = {"Ha": 7.0, "OIII": 7.0, "SII": 7.0}
RGB_BANDWIDTH_NM = 100.0


# ---------------------------------------------------------------- helpers
def _plane(x) -> np.ndarray:
    a = np.asarray(x, np.float32)
    return a[..., 0] if a.ndim == 3 else a


def snr_of(img: np.ndarray) -> float:
    """Robust signal-to-noise of a master: (99.5th pct - sky) / sky noise (MAD)."""
    v = np.asarray(img, np.float64)
    if v.ndim == 3:
        v = v.mean(axis=2)
    v = v[np.isfinite(v)]
    if v.size < 16:
        return 0.0
    med = float(np.median(v))
    noise = float(np.median(np.abs(v - med))) * 1.4826
    return float((np.percentile(v, 99.5) - med) / max(noise, 1e-9))


def to_unit(img: np.ndarray, sky: float = 0.08, soft: float = 0.06, headroom: float = 1.35) -> np.ndarray:
    """Quick linked display stretch to 0..1: black point 2.8 sigma under the sky (as a screen
    transfer function does), asinh (``soft``), white ``headroom`` x above the 99.9th pct so bright cores
    keep their color instead of clipping to white, then a pedestal so the sky median lands
    near ``sky`` instead of being crushed to black."""
    a = np.asarray(img, np.float64)
    lum = a.mean(axis=2) if a.ndim == 3 else a
    fin = lum[np.isfinite(lum)]
    if fin.size == 0:
        return np.zeros_like(a)
    med = float(np.median(fin))
    sigma = float(np.median(np.abs(fin - med))) * 1.4826
    black = max(float(fin.min()), med - 2.8 * sigma)
    white = black + headroom * (float(np.percentile(fin, 99.9)) - black)
    x = np.clip((a - black) / max(white - black, 1e-9), 0, None)
    out = np.arcsinh(x / soft) / np.arcsinh(1 / soft)
    x_sky = np.arcsinh(max(med - black, 0) / max(white - black, 1e-9) / soft) / np.arcsinh(1 / soft)
    if x_sky < sky:  # lift with a pedestal; otherwise leave alone
        out = sky - x_sky + (1 - sky + x_sky) * out
    return np.nan_to_num(np.clip(out, 0, 1))


def continuum_subtract(nb: np.ndarray, broadband: np.ndarray, nb_bw: float = 7.0,
                       bb_bw: float = RGB_BANDWIDTH_NM) -> np.ndarray:
    """NBRGB equation (1): line-only signal C = (N - q*B)/(1 - q), q = nb_bw / bb_bw.

    ``broadband`` is first matched to the narrowband's sky and scale (so the q*B term removes the
    continuum, not the level difference between filters)."""
    n = _plane(nb).astype(np.float64)
    b = _plane(broadband).astype(np.float64)
    q = float(nb_bw) / float(bb_bw)
    if not 0 < q < 1:
        raise ValueError("narrowband bandwidth must be smaller than the broadband bandwidth")
    bg_n, s_n = _robust(n)
    bg_b, s_b = _robust(b)
    b_m = (b - bg_b) / s_b * s_n + bg_n
    return ((n - q * b_m) / (1.0 - q)).astype(np.float32)


def add_line(channel: np.ndarray, line: np.ndarray, scale: float) -> np.ndarray:
    """NBRGB equation (2) / PixelMath R + k*(C - med(C)), with C first matched to the channel's scale."""
    ch = np.asarray(channel, np.float64)
    c = _plane(line).astype(np.float64)
    bg_c, s_c = _robust(c)
    _, s_ch = _robust(ch)
    signal = np.maximum(c - bg_c, 0) / s_c * s_ch
    return (ch + scale * signal).astype(np.float32)


def _pip(x: np.ndarray) -> np.ndarray:
    """x^~x (power of inverted pixels) on 0..1 data, as in the Foraxx factors."""
    x = np.clip(x, 0, 1)
    return np.power(np.maximum(x, 1e-6), 1 - x)


def hoo(ha: np.ndarray, oiii: np.ndarray, ha_in_green: float = 0.0) -> np.ndarray:
    h, o = to_unit(_plane(ha)), to_unit(_plane(oiii))
    return np.stack([h, ha_in_green * h + (1 - ha_in_green) * o, o], axis=-1)


def sho(sii: np.ndarray, ha: np.ndarray, oiii: np.ndarray) -> np.ndarray:
    return np.stack([to_unit(_plane(sii)), to_unit(_plane(ha)), to_unit(_plane(oiii))], axis=-1)


def foraxx(ha: np.ndarray, oiii: np.ndarray, sii: np.ndarray | None = None) -> np.ndarray:
    """Foraxx dynamic palette on stretched data; without SII the red channel is Ha."""
    h, o = to_unit(_plane(ha)), to_unit(_plane(oiii))
    s = to_unit(_plane(sii)) if sii is not None else h
    fo = _pip(o)
    fho = _pip(h * o)
    return np.stack([fo * s + (1 - fo) * h, fho * h + (1 - fho) * o, o], axis=-1)


def extract_dualband(color: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """OSC through a dual-band filter: Ha = R, OIII = (G + B)/2."""
    c = np.asarray(color, np.float32)
    return c[..., 0], (c[..., 1] + c[..., 2]) / 2


def lrgb(rgb_unit: np.ndarray, lum_unit: np.ndarray) -> np.ndarray:
    """Replace the luminance of a stretched RGB with L (keeps hue/saturation)."""
    cur = rgb_unit.mean(axis=2)
    k = np.where(cur > 1e-4, lum_unit / np.maximum(cur, 1e-4), 1.0)
    out = rgb_unit * k[..., None]
    m = out.max(axis=2, keepdims=True)
    return np.where(m > 1, out / np.maximum(m, 1e-9), out)


# ---------------------------------------------------------------- statistics
def image_stats(rgb_unit: np.ndarray) -> dict:
    """Aggregate look statistics of a stretched 0..1 RGB image (no pixels are kept):
    18-bin hue histogram of saturated nebula pixels, saturation, per-channel 16-bin histograms,
    and the nebula / background brightness profile."""
    a = np.clip(np.nan_to_num(np.asarray(rgb_unit, np.float64)), 0, 1)
    if a.ndim == 2:
        a = np.repeat(a[..., None], 3, axis=2)
    if a.shape[0] * a.shape[1] > 400_000:  # stats are scale-free; subsample big images
        f = int(math.ceil(math.sqrt(a.shape[0] * a.shape[1] / 400_000)))
        a = a[::f, ::f]
    mx, mn = a.max(axis=2), a.min(axis=2)
    lum = a.mean(axis=2)
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    d = np.maximum(mx - mn, 1e-9)
    hue = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60.0
    p80, p50 = np.percentile(lum, 80), np.percentile(lum, 50)
    neb = lum >= p80
    bg = lum <= p50
    sel = neb & (sat > 0.08)
    hh, _ = np.histogram(hue[sel], bins=18, range=(0, 360), weights=sat[sel])
    hh = hh / hh.sum() if hh.sum() > 0 else np.full(18, 1 / 18)
    chans = []
    for c in range(3):
        h, _ = np.histogram(a[..., c], bins=16, range=(0, 1))
        chans.append((h / max(h.sum(), 1)).tolist())
    neb_med = float(np.median(lum[neb])) if neb.any() else 0.0
    bg_med = float(np.median(lum[bg])) if bg.any() else 0.0
    return {
        "hue_hist": hh.tolist(),
        "sat_mean": float(sat[neb].mean()) if neb.any() else 0.0,
        "sat_p90": float(np.percentile(sat[neb], 90)) if neb.any() else 0.0,
        "channel_hist": chans,
        "nebula_median": neb_med,
        "background_median": bg_med,
        "contrast": float((neb_med - bg_med) / max(neb_med + bg_med, 1e-6)),
        "nebula_p99": float(np.percentile(lum, 99)),
    }


def _circular_emd(p: list[float], q: list[float]) -> float:
    """Earth mover's distance between two circular histograms (in bins / n)."""
    c = np.cumsum(np.asarray(p) - np.asarray(q))
    return float(np.abs(c - np.median(c)).sum() / len(p))


def distance(a: dict, b: dict) -> dict:
    parts = {
        "hue": 4.0 * _circular_emd(a["hue_hist"], b["hue_hist"]),
        "saturation": 2.0 * abs(a["sat_mean"] - b["sat_mean"]) + abs(a["sat_p90"] - b["sat_p90"]),
        "channels": 2.0 * float(np.mean([np.abs(np.cumsum(np.asarray(x) - np.asarray(y))).sum() / len(x)
                                         for x, y in zip(a["channel_hist"], b["channel_hist"])])),
        "contrast": abs(a["contrast"] - b["contrast"]) + 0.5 * abs(a["background_median"] - b["background_median"]),
    }
    parts["total"] = float(sum(parts.values()))
    return parts


def match_score(d_total: float) -> int:
    """0..100, 100 = identical statistics."""
    return int(round(100.0 * math.exp(-1.2 * d_total)))


# ---------------------------------------------------------------- reference providers
@dataclass
class Reference:
    title: str
    url: str  # link to the source page (cited in the rationale); the image itself is never stored
    palette: str | None
    stats: dict
    source: str = "astrobin"


class ReferenceProvider(Protocol):
    name: str

    def references(self, target: str, palette: str | None = None, limit: int = 5) -> list[Reference]: ...


class FixtureProvider:
    """Reference statistics from a JSON fixture: {"M42": [{"title", "url", "palette", "stats"}...]}.
    Used in tests and whenever no AstroBin API key is configured (the numbers are mock data)."""

    name = "fixture"

    def __init__(self, path: str | Path | None = None, data: dict | None = None):
        if data is None:
            path = Path(path or Path(__file__).with_name("data") / "reference_stats_mock.json")
            data = json.loads(Path(path).read_text())
        self.data = data

    def references(self, target: str, palette: str | None = None, limit: int = 5) -> list[Reference]:
        rows = self.data.get(normalize_target(target), [])
        refs = [Reference(r["title"], r["url"], r.get("palette"), r["stats"], r.get("source", "mock")) for r in rows]
        same = [r for r in refs if palette and r.palette == palette]
        return (same or refs)[:limit]


PALETTE_WORDS = {"SHO": r"\bsho\b|hubble", "HOO": r"\bhoo\b|bicolou?r|dual[\s-]?band|l[\s-]?extreme",
                 "HaRGB": r"\bha\s*rgb\b|harg?b|ha\s*\+\s*rgb|rgb\s*\+\s*ha", "HaLRGB": r"ha\s*lrgb|lrgb\s*\+\s*ha",
                 "Foraxx": r"foraxx", "RGB": r"\brgb\b|\bosc\b|broadband"}


class AstroBinProvider:
    """Official AstroBin API v1 (read-only; needs a free API key + secret from AstroBin's API key
    request form). https://welcome.astrobin.com/application-programming-interface

    Terms (https://welcome.astrobin.com/terms-of-service, API section): respect each image's license,
    don't replicate AstroBin, don't display more than 30 images per page, no excessive bandwidth, and
    show "This product uses the AstroBin API but is not endorsed or certified by AstroBin."

    We only ever compute aggregate statistics: each reference image is downloaded at gallery size into
    memory, reduced to the numbers in ``image_stats`` and discarded. Only those numbers and the page link
    are cached (``cache_dir``). Nothing is stored, redistributed or displayed.
    """

    name = "astrobin"
    BASE = "https://www.astrobin.com/api/v1"

    def __init__(self, api_key: str, api_secret: str, cache_dir: str | Path | None = None, http=None,
                 cache_days: float = 30.0):
        self.key, self.secret = api_key, api_secret
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.cache_days = cache_days
        if http is None:
            import httpx
            http = httpx.Client(timeout=20.0, headers={"User-Agent": "StackTogether/0.1 (Star Party auto blend)"})
        self.http = http

    def _get(self, path: str, **params) -> dict:
        params.update(api_key=self.key, api_secret=self.secret, format="json")
        r = self.http.get(f"{self.BASE}/{path}", params=params)
        r.raise_for_status()
        return r.json()

    def _cache_file(self, target: str) -> Path | None:
        return self.cache_dir / f"astrobin_{re.sub(r'[^A-Za-z0-9]+', '_', target)}.json" if self.cache_dir else None

    def references(self, target: str, palette: str | None = None, limit: int = 5) -> list[Reference]:
        target = normalize_target(target)
        cf = self._cache_file(target)
        if cf and cf.exists() and time.time() - cf.stat().st_mtime < self.cache_days * 86400:
            rows = json.loads(cf.read_text())
        else:
            data = self._get("image/", subjects=target, limit=40)
            objs = sorted(data.get("objects", []), key=lambda o: -(o.get("likes") or 0))
            rows = []
            for o in objs:
                if len(rows) >= max(limit * 2, 8):
                    break
                url = o.get("url_regular") or o.get("url_gallery")
                if not url:
                    continue
                text = f"{o.get('title', '')} {o.get('description', '')}"
                pal = next((p for p, rx in PALETTE_WORDS.items() if re.search(rx, text, re.I)), None)
                try:
                    stats = image_stats(_fetch_unit(self.http, url))  # pixels live only inside this call
                except Exception:
                    continue
                page = f"https://www.astrobin.com/{o.get('hash') or o.get('id')}/"
                rows.append({"title": o.get("title") or target, "url": page, "palette": pal, "stats": stats})
            if cf:
                cf.parent.mkdir(parents=True, exist_ok=True)
                cf.write_text(json.dumps(rows))  # derived numbers + links only
        refs = [Reference(r["title"], r["url"], r.get("palette"), r["stats"]) for r in rows]
        same = [r for r in refs if palette and r.palette == palette]
        return (same if len(same) >= 2 else refs)[:limit]


def _fetch_unit(http, url: str) -> np.ndarray:
    from PIL import Image

    r = http.get(url)
    r.raise_for_status()
    with Image.open(io.BytesIO(r.content)) as im:
        im = im.convert("RGB")
        im.thumbnail((800, 800))
        return np.asarray(im, np.float32) / 255.0


def default_provider(cache_dir: str | Path | None = None) -> ReferenceProvider:
    key, secret = os.environ.get("ASTROBIN_API_KEY"), os.environ.get("ASTROBIN_API_SECRET")
    if key and secret:
        return AstroBinProvider(key, secret, cache_dir=cache_dir)
    return FixtureProvider()


_MESSIER = re.compile(r"^\s*(m|messier)\s*0*(\d{1,3})\s*$", re.I)
_NGC = re.compile(r"^\s*(ngc|ic|sh2|sh\s*2|b|lbn|ldn)\s*-?\s*0*(\d+)\s*$", re.I)
_COMMON = {"orion nebula": "M42", "great orion nebula": "M42", "lagoon nebula": "M8", "eagle nebula": "M16",
           "pillars of creation": "M16", "rosette nebula": "NGC2244", "north america nebula": "NGC7000",
           "heart nebula": "IC1805", "soul nebula": "IC1848", "veil nebula": "NGC6960", "horsehead nebula": "B33",
           "trifid nebula": "M20", "crescent nebula": "NGC6888", "dumbbell nebula": "M27", "ring nebula": "M57",
           "andromeda galaxy": "M31", "triangulum galaxy": "M33", "pleiades": "M45"}


def normalize_target(name: str | None) -> str:
    """'Messier 42' / 'm 042' / 'Orion Nebula' -> 'M42'; 'NGC 7000' -> 'NGC7000'."""
    s = (name or "").strip()
    m = _MESSIER.match(s)
    if m:
        return f"M{int(m.group(2))}"
    m = _NGC.match(s)
    if m:
        cat = m.group(1).upper().replace(" ", "")
        return f"{'Sh2-' if cat.startswith('SH') else cat}{int(m.group(2))}"
    return _COMMON.get(s.lower(), s)


_CAT_SEARCH = re.compile(r"\b(?:m|messier)\s*0*(\d{1,3})\b|\b(ngc|ic|sh\s*2|lbn|ldn)\s*-?\s*0*(\d+)\b", re.I)


def resolve_target(*names: str | None) -> str | None:
    """First catalog id (or known common name) found in the plate-solve object / OBJECT header / stack name."""
    for n in names:
        if not n:
            continue
        m = _CAT_SEARCH.search(n)
        if m:
            return f"M{int(m.group(1))}" if m.group(1) else normalize_target(f"{m.group(2)} {m.group(3)}")
        low = n.lower()
        for common, cat in _COMMON.items():
            if common in low:
                return cat
    return None


# ---------------------------------------------------------------- recipes
@dataclass
class Candidate:
    recipe: str  # HaRGB, HaLRGB, HOO, SHO, Foraxx, RGB+NB, Color
    label: str
    params: dict
    image: np.ndarray = field(repr=False)  # stretched 0..1 RGB
    stats: dict | None = None
    score: int | None = None
    distance: dict | None = None


def _strengths(nb_snr: float, base_snr: float, nb_exp: float, base_exp: float) -> list[float]:
    """Three NBRGB-style scales from the relative SNR and integration of the narrowband vs the base."""
    rel_snr = nb_snr / max(nb_snr + base_snr, 1e-9)
    rel_exp = nb_exp / max(nb_exp + base_exp, 1e-9)
    s0 = float(np.clip(1.6 * (0.7 * rel_snr + 0.3 * rel_exp), 0.25, 1.4))
    return [round(s0 * 0.6, 2), round(s0, 2), round(min(s0 * 1.5, 2.0), 2)]


def choose_recipe(available: set[str], color_filter: str | None = None) -> str:
    """Recipe family from the per-filter masters that exist (rules from the request)."""
    nb = {c for c in ("Ha", "OIII", "SII") if c in available}
    rgb = {"R", "G", "B"} <= available
    if COLOR in available and color_filter and DUALBAND.search(color_filter) and not nb:
        return "HOO"  # OSC dual-band: Ha + OIII live in the color master
    if {"Ha", "OIII", "SII"} <= available:
        return "SHO"  # SHO vs Foraxx decided by the match
    if {"Ha", "OIII"} <= available and not rgb and COLOR not in available:
        return "HOO"
    if rgb and "L" in available and "Ha" in nb:
        return "HaLRGB"
    if (rgb or COLOR in available) and nb:
        return "HaRGB" if nb == {"Ha"} else "RGB+NB"
    if {"Ha", "OIII"} <= available:
        return "HOO"
    return "Color" if COLOR in available else ("RGB" if rgb else "Color")


def build_candidates(masters: dict[str, np.ndarray], exposure: dict[str, float] | None = None,
                     color_filter: str | None = None) -> tuple[str, list[Candidate], str]:
    """Return (recipe family, candidates, plain-language reason)."""
    exposure = exposure or {}
    avail = {k for k, v in masters.items() if v is not None}
    fam = choose_recipe(avail, color_filter)
    snr = {k: snr_of(v) for k, v in masters.items() if v is not None}
    exp = lambda k: float(exposure.get(k, 0.0))  # noqa: E731
    out: list[Candidate] = []

    def base_rgb():
        if {"R", "G", "B"} <= avail:
            rgb = combine_rgb(masters["R"], masters["G"], masters["B"])
            if COLOR in avail:
                from .channels import blend_rgb_into_color
                rgb = blend_rgb_into_color(np.asarray(masters[COLOR], np.float32), rgb, 0.5)
            return rgb, "R"
        return np.asarray(masters[COLOR], np.float32), COLOR

    if fam in ("HaRGB", "HaLRGB", "RGB+NB"):
        base, base_key = base_rgb()
        nbs = [c for c in ("Ha", "SII", "OIII") if c in avail]
        base_snr = snr.get(base_key, 1.0)
        main = nbs[0]
        for s in _strengths(snr[main], base_snr, exp(main), exp(base_key) or exp(COLOR)):
            img = np.array(base, np.float32, copy=True)
            parts = []
            for nb in nbs:
                for plane in ({"Ha": (0,), "SII": (0,), "OIII": (1, 2)}[nb]):
                    line = continuum_subtract(masters[nb], img[..., plane], BANDWIDTH_NM[nb])
                    img[..., plane] = add_line(img[..., plane], line, s * (0.5 if nb == "OIII" else 1.0))
                parts.append(f"{nb}→{'R' if nb != 'OIII' else 'G+B'}")
            unit = to_unit(img)
            if fam == "HaLRGB":
                lum = np.asarray(masters["L"], np.float32)
                ha_line = continuum_subtract(masters["Ha"], lum, BANDWIDTH_NM["Ha"])
                l2 = to_unit(np.maximum(lum, lum + s * 0.5 * (np.maximum(ha_line - _robust(ha_line)[0], 0)
                                                              / _robust(ha_line)[1] * _robust(lum)[1])))
                unit = lrgb(unit, l2)
            name = fam if fam != "RGB+NB" else "RGB+" + "+".join(nbs)
            out.append(Candidate(name, f"{name} · scale {s:g}", {"scale": s, "lines": parts, "continuum": "NBRGB q=bw/100nm"}, unit))
        reason = {"HaRGB": "Color plus Ha: continuum-subtracted Ha added to red",
                  "HaLRGB": "L, R, G, B and Ha: Ha into red and into luminance",
                  "RGB+NB": "Broadband color plus narrowband: each line into its matching channel"}[fam]
        reason += f" (Ha SNR {snr.get(main, 0):.0f} vs color {base_snr:.0f})"
    elif fam == "HOO":
        if {"Ha", "OIII"} <= avail:
            ha, o3, src = masters["Ha"], masters["OIII"], "mono Ha + OIII"
        else:
            ha, o3 = extract_dualband(masters[COLOR])
            src = f"dual-band OSC ({color_filter}): Ha = R, OIII = (G+B)/2"
        for g in (0.0, 0.25, 0.4):
            out.append(Candidate("HOO", f"HOO · Ha {int(g * 100)}% in green", {"ha_in_green": g}, hoo(ha, o3, g)))
        out.append(Candidate("Foraxx", "Foraxx (HOO dynamic)", {"dynamic": True}, foraxx(ha, o3)))
        reason = f"Ha and OIII only, from {src}: bicolor HOO"
    elif fam == "SHO":
        out.append(Candidate("SHO", "SHO (Hubble palette)", {}, sho(masters["SII"], masters["Ha"], masters["OIII"])))
        out.append(Candidate("Foraxx", "Foraxx dynamic SHO", {"dynamic": True}, foraxx(masters["Ha"], masters["OIII"], masters["SII"])))
        out.append(Candidate("HOO", "HOO (SII left out)", {"ha_in_green": 0.25}, hoo(masters["Ha"], masters["OIII"], 0.25)))
        reason = "Ha, OIII and SII: tri-color palettes"
    else:
        base, _ = base_rgb() if ({"R", "G", "B"} <= avail or COLOR in avail) else (None, None)
        if base is None:
            raise ValueError("no masters to build a blend from")
        out.append(Candidate(fam, "Color only", {}, to_unit(base)))
        reason = "Only broadband color: nothing to blend"
    return fam, out, reason


@dataclass
class AutoResult:
    recipe: str
    label: str
    reason: str
    summary: str  # one line for the recipe card
    score: int
    target: str
    compared: int
    references: list[dict]
    candidates: list[dict]
    params: dict
    provider: str
    notice: str = "This product uses the AstroBin API but is not endorsed or certified by AstroBin."

    def to_dict(self) -> dict:
        return asdict(self)


def auto_blend(masters: dict[str, np.ndarray], target: str, provider: ReferenceProvider | None = None,
               exposure: dict[str, float] | None = None, color_filter: str | None = None,
               limit: int = 5) -> tuple[AutoResult, np.ndarray]:
    """Build candidates, score each against reference statistics of ``target``, return the winner.

    Returns (result, winning stretched RGB image). With no references at all the middle candidate wins
    with score 0 and the reason says so."""
    provider = provider or default_provider()
    tname = normalize_target(target)
    fam, cands, reason = build_candidates(masters, exposure, color_filter)
    palette_hint = {"RGB+NB": "HaRGB"}.get(fam, fam)
    refs = provider.references(tname, palette_hint, limit=limit)
    for c in cands:
        c.stats = image_stats(c.image)
        if refs:
            ds = [distance(c.stats, r.stats) for r in refs]
            mean = {k: float(np.mean([d[k] for d in ds])) for k in ds[0]}
            c.distance, c.score = mean, match_score(mean["total"])
    if refs:
        best = max(cands, key=lambda c: c.score or 0)
        why = f"{reason}; {best.label} is closest to {len(refs)} reference image{'s' if len(refs) != 1 else ''} of {tname}"
        nearest = min(best.distance.items(), key=lambda kv: kv[1] if kv[0] != "total" else 9e9)[0]
        why += f" (best match on {nearest})."
    else:
        best = cands[len(cands) // 2]
        best.score = 0
        why = f"{reason}; no reference images of {tname} were available, so the middle setting was used."
    res = AutoResult(
        recipe=best.recipe, label=best.label, reason=why, summary=reason.split(" (")[0] + ".", score=int(best.score or 0), target=tname,
        compared=len(refs),
        references=[{"title": r.title, "url": r.url, "palette": r.palette, "source": r.source} for r in refs],
        candidates=[{"recipe": c.recipe, "label": c.label, "params": c.params, "score": c.score,
                     "distance": c.distance} for c in cands],
        params=best.params, provider=getattr(provider, "name", "custom"))
    return res, best.image
