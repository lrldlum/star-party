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
        blended = (1.0 - (1.0 - b) * (1.0 - h)) * w
    else:
        raise ValueError(f"unknown blend mode {mode!r}")
    return (1.0 - strength) * base + strength * blended


def blend_ha(master: np.ndarray, ha: np.ndarray, target: str = "R", strength: float = 0.5,
             mode: str | None = None) -> np.ndarray:
    """Blend an Ha master into the red channel or the luminance of a master.

    ``master`` is either an RGB master (H x W x 3) or a mono master (H x W) such
    as the L or R channel master. ``ha`` is the Ha master on the same grid
    (H x W, or H x W x 3 with identical planes). Both are linear and on the
    shared reference grid.

    target="R": the red plane of an RGB master (or the mono R master) becomes
        mix(R, Ha). Green and blue are untouched.
    target="L": for a mono L master, L becomes mix(L, Ha). For an RGB master,
        its luminance becomes mix(L, Ha) and every pixel's R, G, B are scaled
        by L'/L, which keeps hue and saturation (no pink cast).

    ``strength`` is 0..1 (0 returns the input unchanged, 1 is the full blend).
    ``mode``: "screen", "max" or "add" for R; "lighten", "add" or "screen" for L.
    NaNs (pixels outside the frame overlap) stay NaN.
    """
    target = {"r": "R", "red": "R", "l": "L", "lum": "L", "luminance": "L"}.get(str(target).lower(), target)
    if target not in BLEND_MODES:
        raise ValueError("target must be 'R' or 'L'")
    mode = (mode or BLEND_MODES[target][0]).lower()
    if mode not in BLEND_MODES[target]:
        raise ValueError(f"mode for Ha to {target} must be one of {', '.join(BLEND_MODES[target])}")
    strength = float(strength)
    if not np.isfinite(strength) or strength < 0.0 or strength > 1.0:
        raise ValueError("strength must be between 0 and 1")
    base = np.asarray(master, np.float32)
    h = np.asarray(ha, np.float32)
    if h.ndim == 3:
        h = h[..., 0]
    if base.shape[:2] != h.shape:
        raise ValueError(f"Ha master {h.shape} is not on the same grid as the master {base.shape[:2]}")
    if strength == 0.0:
        return base.copy()
    finite = np.isfinite(base) & (np.isfinite(h)[..., None] if base.ndim == 3 else np.isfinite(h))
    white = float(np.nanpercentile(np.concatenate([base[np.isfinite(base)].ravel(), h[np.isfinite(h)].ravel()]), 99.9) or 1.0)
    out = base.copy()
    if base.ndim == 2:
        out = _mix(base, h, strength, mode, white).astype(np.float32)
    elif target == "R":
        out[..., 0] = _mix(base[..., 0], h, strength, mode, white)
    else:
        lum = _lum(base)
        new_lum = _mix(lum, h, strength, mode, white)
        floor = max(abs(_sky(lum)) * 1e-3, 1e-6)
        ratio = np.where(lum > floor, new_lum / np.maximum(lum, floor), 1.0)
        # dark pixels (ratio undefined): add the luminance lift equally to all planes
        lift = np.where(lum > floor, 0.0, new_lum - lum)
        out = base * ratio[..., None] + lift[..., None]
    out = np.where(finite, out, np.nan).astype(np.float32)
    return out
