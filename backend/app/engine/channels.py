"""Per-filter masters and Ha blending.

A Star Party target can collect one-shot-color (OSC) subs and mono subs shot
through different filters on the same night. They must not be averaged into one
master: an Ha sub and an OSC sub measure different light. Every light is
therefore assigned a *channel* when it arrives, and each channel gets its own
master on the shared reference grid:

    color   OSC / Bayer (CFA) or already-RGB subs, whatever the FILTER card says
    L R G B broadband mono filters
    Ha OIII SII  narrowband mono filters

Mono subs are grouped by the FITS ``FILTER`` header card (ASIAIR, NINA, SGP,
MaxIm and Voyager all write it). Common spellings are normalized ("Lum",
"Luminance", "H-alpha", "Ha 7nm", "O3", "S-II", ...). A mono sub with no FILTER
card is treated as luminance (no filter wheel). A mono sub whose filter we do
not recognize goes to ``other`` and is kept out of the named masters.

Because every channel is registered to the same reference grid, channel masters
are pixel-aligned and can be combined. ``blend_ha`` adds Ha signal to the red
channel or to the luminance of a master (the usual "HaRGB" / "Ha-enhanced L"
step), with a 0-1 strength and a blend mode.
"""

from __future__ import annotations

import re

import numpy as np

COLOR = "color"
MONO_CHANNELS = ("L", "R", "G", "B", "Ha", "OIII", "SII")
CHANNELS = (COLOR,) + MONO_CHANNELS
NARROWBAND = ("Ha", "OIII", "SII")
OTHER = "other"

# Blend modes the app offers for each target (first one is the default).
BLEND_MODES = {
    "R": ("screen", "max", "add"),
    "G": ("screen", "max", "add"),
    "B": ("screen", "max", "add"),
    "L": ("lighten", "add", "screen"),
}

_ALIASES = {
    "L": ("l", "lum", "luminance", "clear", "c", "uvir", "uvircut", "uvir cut", "lpro", "irc", "ir cut", "ircut", "none", "nofilter", "no filter"),
    "R": ("r", "red"),
    "G": ("g", "green"),
    "B": ("b", "blue"),
    "Ha": ("ha", "h", "halpha", "h alpha", "hydrogen alpha", "h a"),
    "OIII": ("oiii", "o3", "o iii", "o", "oxygen", "oxygen iii"),
    "SII": ("sii", "s2", "s ii", "s", "sulfur", "sulphur", "sulfur ii", "sulphur ii"),
}
_LOOKUP = {alias: ch for ch, names in _ALIASES.items() for alias in names}


def normalize_filter(name: str | None) -> str | None:
    """Map a FILTER card value to a mono channel name, or None if unknown/blank.

    >>> normalize_filter("H-alpha 7nm")
    'Ha'
    >>> normalize_filter("O3")
    'OIII'
    """
    if name is None:
        return None
    raw = str(name).strip()
    if not raw:
        return None
    s = raw.lower()
    s = re.sub(r"[_\-/]+", " ", s)
    # drop bandwidth / size suffixes: "Ha 7nm", "OIII 3.5 nm", "L 36mm", "SII (6nm)"
    s = re.sub(r"\(?\s*\d+(\.\d+)?\s*(nm|mm|\")\s*\)?", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .()")
    if s in _LOOKUP:
        return _LOOKUP[s]
    compact = s.replace(" ", "")
    if compact in _LOOKUP:
        return _LOOKUP[compact]
    # first word, e.g. "Ha Antlia", "OIII Baader", "Lum Chroma"
    first = s.split(" ")[0] if s else ""
    if first in _LOOKUP and first not in ("c", "o", "s", "h"):
        return _LOOKUP[first]
    return None


def classify_sub(filter_name: str | None, *, is_cfa: bool, is_rgb: bool = False) -> str:
    """Channel a light belongs to.

    OSC (Bayer/CFA) and already-debayered RGB subs always go to ``color``, even
    when the FILTER card names a dual-band filter (an L-eXtreme on a 2600MC is
    still a color sub). Mono subs go to the channel named by FILTER; no FILTER
    card means luminance; an unrecognized filter means ``other``.
    """
    if is_cfa or is_rgb:
        return COLOR
    if filter_name is None or not str(filter_name).strip():
        return "L"
    return normalize_filter(filter_name) or OTHER


# ---------------------------------------------------------------- blending
def _lum(rgb: np.ndarray) -> np.ndarray:
    return np.asarray(rgb, np.float32).mean(axis=2)


def _sky(img: np.ndarray) -> float:
    v = np.asarray(img, np.float64)
    v = v[np.isfinite(v)]
    return float(np.median(v)) if v.size else 0.0


def _mix(base: np.ndarray, ha: np.ndarray, strength: float, mode: str, white: float) -> np.ndarray:
    """Blend one plane. ``base`` and ``ha`` are on the same linear scale."""
    if mode == "add":
        # PixelMath-style weighted add of Ha *signal* (sky removed), e.g. R + k*(Ha - med(Ha))
        signal = np.maximum(ha - _sky(ha), 0.0)
        return base + strength * signal
    # max / lighten / screen: put Ha's sky on base's sky first, so the blend
    # only lifts real emission, not the background.
    ha_adj = ha - _sky(ha) + _sky(base)
    if mode in ("max", "lighten"):
        blended = np.maximum(base, ha_adj)
    elif mode == "screen":
        w = max(white, 1e-12)
        b = np.clip(base / w, 0.0, 1.0)
        h = np.clip(ha_adj / w, 0.0, 1.0)
        # never below the input: pixels above the white point (star cores) would otherwise be pulled down to it
        blended = np.maximum(base, (1.0 - (1.0 - b) * (1.0 - h)) * w)
    else:
        raise ValueError(f"unknown blend mode {mode!r}")
    return (1.0 - strength) * base + strength * blended


PLANE = {"R": 0, "G": 1, "B": 2}
_TARGET_ALIASES = {"r": "R", "red": "R", "g": "G", "green": "G", "b": "B", "blue": "B",
                   "l": "L", "lum": "L", "luminance": "L"}


def _norm_target(target: str) -> str:
    return _TARGET_ALIASES.get(str(target).lower(), target)


def _check_strength(strength: float) -> float:
    strength = float(strength)
    if not np.isfinite(strength) or strength < 0.0 or strength > 1.0:
        raise ValueError("strength must be between 0 and 1")
    return strength


def blend_narrowband(master: np.ndarray, nb: np.ndarray, target: str = "R", strength: float = 0.5,
                     mode: str | None = None, source: str = "Ha") -> np.ndarray:
    """Blend a narrowband master (Ha, OIII or SII) into R, G, B or the luminance of a master.

    ``master`` is an RGB master (H x W x 3) or a mono master (H x W, e.g. the L,
    R, G or B filter master). ``nb`` is the narrowband master on the same grid
    (H x W, or H x W x 3 with identical planes). Both are linear.

    target R/G/B: that plane of an RGB master (or the whole mono master) becomes
        mix(plane, nb); the other planes are untouched. Typical: Ha->R, OIII->G
        or B, SII->R.
    target L: a mono L master becomes mix(L, nb); for an RGB master its
        luminance becomes mix(L, nb) and R, G, B are scaled by L'/L, which keeps
        hue and saturation.

    ``strength`` 0..1 (0 = unchanged). ``mode``: screen | max | add for R/G/B,
    lighten | add | screen for L. The narrowband sky is matched to the target's
    sky first, so only emission is lifted. NaNs stay NaN. Inputs are not modified.
    """
    target = _norm_target(target)
    if target not in BLEND_MODES:
        raise ValueError("target must be R, G, B or L")
    if source not in NARROWBAND:
        raise ValueError("source must be Ha, OIII or SII")
    mode = (mode or BLEND_MODES[target][0]).lower()
    if mode not in BLEND_MODES[target]:
        raise ValueError(f"mode for {source} to {target} must be one of {', '.join(BLEND_MODES[target])}")
    strength = _check_strength(strength)
    base = np.asarray(master, np.float32)
    h = np.asarray(nb, np.float32)
    if h.ndim == 3:
        h = h[..., 0]
    if base.shape[:2] != h.shape:
        raise ValueError(f"{source} master {h.shape} is not on the same grid as the master {base.shape[:2]}")
    if strength == 0.0:
        return base.copy()
    finite = np.isfinite(base) & (np.isfinite(h)[..., None] if base.ndim == 3 else np.isfinite(h))
    white = float(np.nanpercentile(np.concatenate([base[np.isfinite(base)].ravel(), h[np.isfinite(h)].ravel()]), 99.9) or 1.0)
    out = base.copy()
    if base.ndim == 2:
        out = _mix(base, h, strength, mode, white).astype(np.float32)
    elif target in PLANE:
        c = PLANE[target]
        out[..., c] = _mix(base[..., c], h, strength, mode, white)
    else:
        lum = _lum(base)
        new_lum = _mix(lum, h, strength, mode, white)
        floor = max(abs(_sky(lum)) * 1e-3, 1e-6)
        # lighten / screen / max only ever raise luminance; keep R, G, B from dropping through float noise
        gain = np.maximum(new_lum - lum, 0.0) if mode != "add" else new_lum - lum
        new_lum = lum + gain
        ratio = np.where(lum > floor, new_lum / np.maximum(lum, floor), 1.0)
        lift = np.where(lum > floor, 0.0, new_lum - lum)
        out = base * ratio[..., None] + lift[..., None]
    return np.where(finite, out, np.nan).astype(np.float32)


def blend_ha(master: np.ndarray, ha: np.ndarray, target: str = "R", strength: float = 0.5,
             mode: str | None = None) -> np.ndarray:
    """Ha into R (or any plane) or L. Kept for callers of the first version; see blend_narrowband."""
    return blend_narrowband(master, ha, target, strength, mode, source="Ha")


def product_label(source: str, target: str) -> str:
    """Button label part: 'HaRGB', 'HaLRGB', else 'RGB + OIII' (the target channel goes on the mode line)."""
    if target == "L":
        return f"{source}LRGB"
    if source == "Ha" and target == "R":
        return "HaRGB"
    return f"RGB + {source}"


def product_name(source: str, target: str) -> str:
    """Astro shorthand for a blend: HaRGB (Ha->R), HaLRGB (Ha->L), RGB+OIII>G, OIIILRGB, ..."""
    target = _norm_target(target)
    if target == "L":
        return f"{source}LRGB"
    if source == "Ha" and target == "R":
        return "HaRGB"
    return f"RGB+{source}>{target}"


# ---------------------------------------------------------------- RGB combine
COMBINE_MODES = ("average", "lighten")  # first is the default


def _robust(plane: np.ndarray) -> tuple[float, float]:
    """(background, signal scale): median sky and the 99.5th-percentile height above it."""
    v = np.asarray(plane, np.float64)
    v = v[np.isfinite(v)]
    if v.size == 0:
        return 0.0, 1.0
    bg = float(np.median(v))
    top = float(np.percentile(v, 99.5)) - bg
    if top <= 0:
        top = float(np.median(np.abs(v - bg))) * 1.4826 * 10
    return bg, max(top, 1e-9)


def combine_rgb(r: np.ndarray, g: np.ndarray, b: np.ndarray, weights=(1.0, 1.0, 1.0)) -> np.ndarray:
    """Build an RGB composite from the mono R, G and B filter masters.

    All three must be on the shared reference grid (they are, coming out of
    the session). Each channel's background is moved to 0 and its signal scale
    (99.5th percentile above the sky) to the mean scale of the three, so a
    filter shot with more subs or a faster filter does not tint the result;
    then the optional per-channel ``weights`` (white balance) are applied.
    Returns H x W x 3 float32, linear, NaN where any channel has no data.
    """
    planes = [np.asarray(p, np.float32) for p in (r, g, b)]
    planes = [p[..., 0] if p.ndim == 3 else p for p in planes]
    if not (planes[0].shape == planes[1].shape == planes[2].shape):
        raise ValueError("R, G and B masters are not on the same grid")
    w = [float(x) for x in weights]
    if len(w) != 3 or any((not np.isfinite(x)) or x < 0 or x > 4 for x in w):
        raise ValueError("weights must be three numbers between 0 and 4")
    stats = [_robust(p) for p in planes]
    scale = float(np.mean([s for _, s in stats]))
    out = np.stack([(p - bg) / s * scale * wi for p, (bg, s), wi in zip(planes, stats, w)], axis=-1)
    bad = ~np.all(np.isfinite(out), axis=-1)
    out[bad] = np.nan
    return out.astype(np.float32)


def blend_rgb_into_color(color: np.ndarray, rgb: np.ndarray, strength: float = 0.5,
                         mode: str | None = None) -> np.ndarray:
    """Add a mono-RGB composite to the OSC color master.

    Each composite plane gets the color master's sky level for that plane,
    and the whole composite one brightness scale (its luminance matched to the
    color master's luminance). So the result keeps the color master's
    brightness and sky, and takes on the composite's per-filter color balance,
    signal and lower noise. mode "average": weighted average (1-s)*color + s*rgb.
    mode "lighten": (1-s)*color + s*max(color, rgb). Pixels where either has
    no data keep the color master's value (NaN stays NaN).
    """
    mode = (mode or COMBINE_MODES[0]).lower()
    if mode not in COMBINE_MODES:
        raise ValueError(f"mode must be one of {', '.join(COMBINE_MODES)}")
    strength = _check_strength(strength)
    base = np.asarray(color, np.float32)
    comp = np.asarray(rgb, np.float32)
    if base.ndim != 3 or comp.ndim != 3 or base.shape != comp.shape:
        raise ValueError("color master and RGB composite must both be H x W x 3 on the same grid")
    if strength == 0.0:
        return base.copy()
    out = base.copy()
    _, s_lb = _robust(_lum(base))
    _, s_lc = _robust(_lum(comp))
    k = s_lb / s_lc
    for c in range(3):
        bg_b, _ = _robust(base[..., c])
        bg_c, _ = _robust(comp[..., c])
        matched = (comp[..., c] - bg_c) * k + bg_b
        other = matched if mode == "average" else np.maximum(base[..., c], matched)
        mixed = (1.0 - strength) * base[..., c] + strength * other
        out[..., c] = np.where(np.isfinite(matched), mixed, base[..., c])
    return out.astype(np.float32)
