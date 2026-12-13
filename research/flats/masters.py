"""Real master dark flat and master flat, in detector coordinates.

The live app does not call this module. Issue #86 should import the functions
below and should not subtract a dark flat from a flat that is already
normalized throughput.

Pipeline, all in raw ADU until the per-plane normalize:

1. ``build_master_dark_flat`` — robust combine of dark flats that match the
   flat on exposure, gain and offset. Temperature is checked only when both
   headers record it (within ``TEMP_TOL_C``).
2. ``build_master_flat`` — subtract that master from each raw flat, normalize
   each Bayer plane to median 1, then sigma-clipped combine.
3. ``apply_flat`` — ``(light - light_dark) / master_flat``. The light dark is
   the light's own dark, not the dark flat. Negatives are kept.

Combining is ``calibration.combine``: a median when fewer than three frames,
otherwise a sigma-clipped mean whose clip center is the per-pixel median.
Frames are read in row tiles, one Bayer plane at a time, float32. A stack of
21 full-size ASI2600MC frames in float64 is 4.08 GiB; this path does not
allocate that cube.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from astropy.io import fits

from app.engine.calibration import (
    COMBINE_STRIP_PIXELS,
    CalibrationError,
    _lazy,
    combine,
    normalize_flat,
)
from app.engine.fitsio import load_fits
from app.engine.master_library import TEMP_TOL_C, frame_meta, match

# A normalized master sits near 1. A raw flat or dark flat sits in the thousands
# of ADU. Values between these two are refused instead of guessed.
NORMALIZED_MAX = 5.0
ADU_MIN = 20.0

NO_MATCHING_DARK_FLAT = (
    "no matching dark flat: no dark flat matches these flats on exposure, gain and offset "
    f"(temperature within {TEMP_TOL_C:g} C when both headers record it). "
    "The master flat was normalized without dark-flat subtraction, so dust donuts stay in the flat."
)

__all__ = [
    "ADU_MIN",
    "NORMALIZED_MAX",
    "NO_MATCHING_DARK_FLAT",
    "CalibrationError",
    "MasterDarkFlat",
    "MasterFlat",
    "UnitMismatch",
    "apply_flat",
    "build_master_dark_flat",
    "build_master_flat",
    "builder_bytes",
    "frame_meta",
    "match_dark_flat",
    "naive_float64_stack_bytes",
    "select_matching_dark_flats",
]


class UnitMismatch(ValueError):
    """An ADU frame was combined with a normalized frame.

    Raw flats and dark flats are ADU. After ``build_master_flat`` the master is
    normalized throughput and must not have a dark flat subtracted again.
    """


@dataclass(frozen=True)
class MasterDarkFlat:
    """Robust combine of dark flats, still in ADU. ``image`` is None when none matched."""

    image: np.ndarray | None
    units: str
    n_combined: int | None
    n_rejected: int
    reasons: tuple[str, ...]
    warning: str | None
    temperature_checked: bool | None = None

    def to_dict(self) -> dict:
        return {
            "units": self.units,
            "shape": None if self.image is None else [int(v) for v in self.image.shape],
            "dtype": None if self.image is None else str(self.image.dtype),
            "n_combined": self.n_combined,
            "n_rejected": self.n_rejected,
            "reasons": list(self.reasons),
            "warning": self.warning,
            "temperature_checked": self.temperature_checked,
        }


@dataclass(frozen=True)
class MasterFlat:
    """Normalized master flat. ``already_calibrated`` means do not subtract a dark flat from ``image``."""

    image: np.ndarray
    units: str
    already_calibrated: bool
    darkflat_subtracted: bool
    darkflat: MasterDarkFlat | None
    warning: str | None
    n_frames: int
    bayer: bool
    notes: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "units": self.units,
            "shape": [int(v) for v in self.image.shape],
            "dtype": str(self.image.dtype),
            "already_calibrated": self.already_calibrated,
            "darkflat_subtracted": self.darkflat_subtracted,
            "warning": self.warning,
            "n_frames": self.n_frames,
            "bayer": self.bayer,
            "notes": list(self.notes),
            "darkflat": None if self.darkflat is None else self.darkflat.to_dict(),
        }


def match_dark_flat(flat_meta: dict, dark_meta: dict) -> str | None:
    """None when the dark flat matches the flat. Otherwise a short reason.

    Requires exposure, gain and offset in both headers, plus the camera, binning,
    geometry and Bayer checks in ``master_library.match``. Temperature is
    required to agree within ``TEMP_TOL_C`` only when both headers record it.
    A missing temperature does not reject the frame. Exposure uses the library
    dark-flat tolerance (0.5 percent, or 0.5 ms, whichever is larger).
    """
    if flat_meta.get("gain") is None or dark_meta.get("gain") is None:
        return "gain not in the header"
    if flat_meta.get("offset") is None or dark_meta.get("offset") is None:
        return "offset not in the header"
    if not flat_meta.get("exptime") or not dark_meta.get("exptime"):
        return "exposure not in the header"
    reason = match("darkflat", dark_meta, flat_meta)
    if reason not in (None, "sensor temperature unknown") and not str(reason).startswith("sensor "):
        return reason
    flat_temp, dark_temp = flat_meta.get("temp"), dark_meta.get("temp")
    if flat_temp is None or dark_temp is None:
        return None
    if abs(float(flat_temp) - float(dark_temp)) > TEMP_TOL_C:
        return f"sensor {float(dark_temp):g} C vs {float(flat_temp):g} C"
    return None


def select_matching_dark_flats(dark_flats, flat_meta: dict) -> tuple[list, tuple[str, ...]]:
    """``(kept, reasons)``. ``kept`` is the original items that match ``flat_meta``."""
    kept: list = []
    reasons: list[str] = []
    for item in dark_flats:
        meta = _frame_meta_of(item)
        if meta is None:
            reasons.append("headers do not record exposure, gain and offset")
            continue
        why = match_dark_flat(flat_meta, meta)
        if why is None:
            kept.append(item)
        else:
            reasons.append(why)
    return kept, tuple(reasons)


def build_master_dark_flat(dark_flats, *, flat_meta: dict | None = None) -> MasterDarkFlat:
    """Median / sigma-clipped master of the dark flats, in ADU.

    Pass ``flat_meta`` (a ``frame_meta`` dict) to keep only dark flats that
    match that flat. With ``flat_meta=None`` every supplied frame is combined:
    the caller has already matched them. An empty match sets ``warning`` to
    ``NO_MATCHING_DARK_FLAT`` and leaves ``image`` as None.
    """
    if flat_meta is None:
        frames = [_load_frame(_frame_data(item)) for item in dark_flats]
        if not frames:
            return MasterDarkFlat(None, "adu", 0, 0, (), NO_MATCHING_DARK_FLAT, None)
        _same_shape(frames)
        return MasterDarkFlat(combine(frames), "adu", len(frames), 0, (), None, None)
    kept, reasons = select_matching_dark_flats(dark_flats, flat_meta)
    if not kept:
        return MasterDarkFlat(None, "adu", 0, len(reasons), reasons, NO_MATCHING_DARK_FLAT, None)
    frames = [_load_frame(_frame_data(item)) for item in kept]
    _same_shape(frames)
    temps = [_frame_meta_of(item) for item in kept]
    checked = all(
        meta is not None and meta.get("temp") is not None and flat_meta.get("temp") is not None
        for meta in temps
    )
    return MasterDarkFlat(combine(frames), "adu", len(frames), len(reasons), reasons, None, checked)


def build_master_flat(flats, master_dark_flat=None, *, bayer: bool = True) -> MasterFlat:
    """Normalized master flat from raw flats and a master dark flat.

    ``master_dark_flat`` is a ``MasterDarkFlat``, a float array in ADU, or None.
    Each raw flat is dark-subtracted, divided by its own per-Bayer-plane median,
    and combined in row tiles with ``calibration.combine``. The result is
    normalized once more so each Bayer plane has median 1.

    A flat that already looks normalized, or a dark flat that does not look like
    ADU, raises ``UnitMismatch`` instead of subtracting. Check
    ``warning`` and ``darkflat_subtracted`` before treating dust as calibrated.
    """
    if not flats:
        raise CalibrationError("no flats to combine")
    _reject_mixed_settings(flats)
    frames = [_load_frame(_frame_data(item)) for item in flats]
    _same_shape(frames)
    dark, dark_record, warning = _resolve_dark(master_dark_flat)
    if dark is not None and tuple(dark.shape) != tuple(frames[0].shape):
        raise CalibrationError(f"master dark flat is {dark.shape}, flats are {frames[0].shape}")
    if dark is not None:
        for frame in frames:
            _reject_unit_mismatch(frame, dark)
    use_bayer = bool(bayer) and frames[0].shape[0] >= 2 and frames[0].shape[1] >= 2
    scales = [_plane_scales(frame, dark, use_bayer) for frame in frames]
    master = _combine_planes(frames, dark, scales, use_bayer)
    master = normalize_flat(master, bayer=use_bayer)
    subtracted = dark is not None
    notes = [
        "subtracted master dark flat in ADU" if subtracted else "no dark flat subtracted",
        "normalized each Bayer plane to median 1" if use_bayer else "normalized the plane to median 1",
        "sigma-clipped combine (calibration.combine) in row tiles",
    ]
    if dark_record is not None and dark_record.n_rejected:
        uniq = list(dict.fromkeys(dark_record.reasons))
        notes.append(f"{dark_record.n_rejected} dark flats not used: {'; '.join(uniq)}")
    if dark_record is not None and dark_record.temperature_checked is False:
        notes.append("temperature was not in both headers, so it was not checked")
    return MasterFlat(
        image=master,
        units="normalized",
        already_calibrated=True,
        darkflat_subtracted=subtracted,
        darkflat=dark_record,
        warning=warning,
        n_frames=len(frames),
        bayer=use_bayer,
        notes=tuple(notes),
    )


def apply_flat(light, master_flat, light_dark=None) -> np.ndarray:
    """``(light - light_dark) / master_flat`` in row strips.

    ``master_flat`` must already be normalized (a ``MasterFlat`` or its
    ``image``). ``light_dark`` is the light's own master dark in ADU, or None
    when that subtraction has already been done. The dark flat is not applied
    again. Negative pixels are left negative.
    """
    master = _master_image(master_flat)
    _ensure_normalized(master, "master flat")
    if isinstance(master_flat, MasterFlat) and master_flat.units != "normalized":
        raise UnitMismatch(f"master flat units are {master_flat.units!r}, expected 'normalized'")
    data = _load_frame(light) if isinstance(light, (str, Path)) else light
    if tuple(np.shape(master)) != tuple(np.shape(data)):
        raise CalibrationError(f"master flat is {master.shape}, light is {np.shape(data)}")
    dark = None
    if light_dark is not None:
        dark = _master_image(light_dark) if isinstance(light_dark, (MasterDarkFlat, MasterFlat)) else light_dark
        if isinstance(dark, (str, Path)):
            dark = _load_frame(dark)
        if tuple(np.shape(dark)) != tuple(np.shape(data)):
            raise CalibrationError(f"light dark is {np.shape(dark)}, light is {np.shape(data)}")
        _reject_unit_mismatch(data, dark, what="light")
    out = np.empty(np.shape(data), np.float32)
    height = int(out.shape[0])
    width = int(np.prod(out.shape[1:])) if out.ndim > 1 else 1
    step = max(1, COMBINE_STRIP_PIXELS // max(1, width))
    for y0 in range(0, height, step):
        y1 = min(height, y0 + step)
        band = np.array(data[y0:y1], dtype=np.float32, copy=True)
        if dark is not None:
            band -= np.asarray(dark[y0:y1], np.float32)
        np.divide(band, np.maximum(np.asarray(master[y0:y1], np.float32), np.float32(1e-3)), out=band)
        out[y0:y1] = band
    return out


def builder_bytes(n_frames: int, height: int, width: int, *, bayer: bool = True) -> int:
    """Retained tile budget besides the caller's own frames, in bytes.

    Counts one strip cube (dark combine and per-plane flat combine are not
    live together), the dark master, the flat master, and one plane image.
    Short-lived copies in ``normalize_flat`` and in each tile read make the
    process high-water mark larger than this; the tiled path still does not
    allocate a cube of the frames.
    """
    if n_frames < 1 or height < 1 or width < 1:
        raise ValueError("n_frames, height and width must be positive")
    pixels = int(height) * int(width)
    full_rows = max(1, COMBINE_STRIP_PIXELS // max(1, int(width)))
    full_cube = int(n_frames) * full_rows * int(width) * 4
    if bayer and height >= 2 and width >= 2:
        plane_w = (int(width) + 1) // 2
        plane_rows = max(1, COMBINE_STRIP_PIXELS // max(1, plane_w))
        plane_cube = int(n_frames) * plane_rows * plane_w * 4
        plane_image = ((int(height) + 1) // 2) * plane_w * 4
    else:
        plane_cube = full_cube
        plane_image = pixels * 4
    masters = 2 * pixels * 4
    return max(full_cube, plane_cube) + masters + plane_image


def naive_float64_stack_bytes(n_frames: int, height: int, width: int) -> int:
    """Bytes for one float64 cube of ``n_frames`` full frames.

    21 frames of 4176×6248 (20 ASI2600MC flats plus one working copy) is
    4.082 GiB. That is the stack this builder does not allocate.
    """
    return int(n_frames) * int(height) * int(width) * 8


def _resolve_dark(master_dark_flat):
    if master_dark_flat is None:
        return None, None, NO_MATCHING_DARK_FLAT
    if isinstance(master_dark_flat, MasterDarkFlat):
        if master_dark_flat.image is None:
            return None, master_dark_flat, master_dark_flat.warning or NO_MATCHING_DARK_FLAT
        if master_dark_flat.units != "adu":
            raise UnitMismatch(f"master dark flat units are {master_dark_flat.units!r}, expected 'adu'")
        return master_dark_flat.image, master_dark_flat, None
    image = np.asarray(master_dark_flat, dtype=np.float32)
    if image.ndim != 2:
        raise CalibrationError("master dark flat must be a 2-D ADU image")
    record = MasterDarkFlat(image, "adu", None, 0, (), None, None)
    return image, record, None


def _combine_planes(frames, dark, scales, bayer: bool) -> np.ndarray:
    shape = frames[0].shape
    out = np.empty(shape, np.float32)
    cells = [(0, 0)] if not bayer else [(r, c) for r in range(2) for c in range(2)]
    for r, c in cells:
        views = [_PlaneView(frame, dark, scales[i][(r, c)], r, c, bayer) for i, frame in enumerate(frames)]
        plane = combine(views)
        if not bayer:
            out[:, :] = plane
        else:
            out[r::2, c::2] = plane
    return out


class _PlaneView:
    """One Bayer plane of ``(frame - dark) / plane_median``, read in row tiles."""

    def __init__(self, frame, dark, scale, r, c, bayer):
        h, w = frame.shape
        self._frame = frame
        self._dark = dark
        self._scale = np.float32(scale)
        self._r = 0 if not bayer else r
        self._c = 0 if not bayer else c
        self._bayer = bayer
        self.ndim = 2
        if bayer:
            self.shape = ((h - r + 1) // 2, (w - c + 1) // 2)
        else:
            self.shape = (h, w)

    def __getitem__(self, sl):
        if not isinstance(sl, slice):
            raise TypeError("flat tiles are read as contiguous row slices")
        y0, y1, step = sl.indices(self.shape[0])
        if step not in (None, 1):
            raise TypeError("flat tiles are read as contiguous row slices")
        if not self._bayer:
            full_y0, full_y1 = y0, y1
        else:
            full_y0 = self._r + 2 * y0
            full_y1 = min(self._frame.shape[0], self._r + 2 * y1)
        band = np.asarray(self._frame[full_y0:full_y1], np.float32)
        if self._dark is not None:
            band = band - np.asarray(self._dark[full_y0:full_y1], np.float32)
        plane = band if not self._bayer else band[::2, self._c::2]
        scaled = plane / self._scale
        return np.where(np.isfinite(scaled) & (scaled > np.float32(0.05)), scaled, np.float32(1.0)).astype(np.float32)


def _plane_scales(frame, dark, bayer: bool) -> dict:
    h, w = frame.shape
    cells = [(0, 0)] if not bayer else [(r, c) for r in range(2) for c in range(2)]
    plane_n = h * w if not bayer else ((h + 1) // 2) * ((w + 1) // 2)
    stride = 1 if plane_n <= 250_000 else 4
    buckets = {cell: [] for cell in cells}
    step = max(1, COMBINE_STRIP_PIXELS // max(1, w))
    for y0 in range(0, h, step):
        y1 = min(h, y0 + step)
        band = np.asarray(frame[y0:y1], np.float32)
        if dark is not None:
            band = band - np.asarray(dark[y0:y1], np.float32)
        for r, c in cells:
            piece = band if not bayer else band[(r - y0) % 2::2, c::2]
            sample = piece if stride == 1 else piece[::stride, ::stride]
            if sample.size:
                buckets[(r, c)].append(np.asarray(sample, np.float32).ravel())
    scales = {}
    for cell, parts in buckets.items():
        if not parts:
            raise CalibrationError("master flat has no signal")
        med = float(np.nanmedian(np.concatenate(parts)))
        if not np.isfinite(med) or med <= 0:
            raise CalibrationError("master flat has no signal")
        scales[cell] = med
    return scales


def _classify(median: float) -> str:
    if not np.isfinite(median):
        return "unknown"
    if median <= NORMALIZED_MAX:
        return "normalized"
    if median >= ADU_MIN:
        return "ADU"
    return "ambiguous"


def _sample_median(frame) -> float:
    h = int(frame.shape[0])
    step = max(1, h // 16)
    samples = [np.asarray(frame[y:y + 1], np.float32).ravel()[:: max(1, frame.shape[-1] // 64)] for y in range(0, h, step)]
    return float(np.nanmedian(np.concatenate(samples))) if samples else float("nan")


def _reject_unit_mismatch(flat, dark, what: str = "flat") -> None:
    flat_m = _sample_median(flat)
    dark_m = _sample_median(dark)
    flat_u = _classify(flat_m)
    dark_u = _classify(dark_m)
    if flat_u in ("unknown", "ambiguous") or dark_u in ("unknown", "ambiguous"):
        raise UnitMismatch(
            f"cannot tell ADU from normalized units ({what} median {flat_m:.4g}, "
            f"dark median {dark_m:.4g})"
        )
    if flat_u != dark_u or flat_u == "normalized":
        raise UnitMismatch(
            f"refusing to subtract {_article(dark_u)} {dark_u} dark (median {dark_m:.4g}) "
            f"from {_article(flat_u)} {flat_u} {what} (median {flat_m:.4g}); "
            "subtract only while both are ADU, before normalization"
        )


def _article(kind: str) -> str:
    return "an" if kind[:1].lower() in "aeiou" else "a"


def _ensure_normalized(image, name: str) -> None:
    med = _sample_median(image)
    kind = _classify(med)
    if kind != "normalized":
        raise UnitMismatch(
            f"{name} must be normalized throughput before use (median {med:.4g} looks like {kind}). "
            "Use build_master_flat().image, not a raw flat."
        )


def _same_shape(frames) -> None:
    shape = frames[0].shape
    for frame in frames[1:]:
        if frame.shape != shape:
            raise CalibrationError(f"calibration frames differ in size: {frame.shape} vs {shape}")


def _reject_mixed_settings(flats) -> None:
    metas = [_frame_meta_of(item) for item in flats]
    if all(meta is None for meta in metas):
        return
    if any(meta is None for meta in metas):
        raise CalibrationError("every flat in one master must carry exposure, gain and offset headers")
    ref = metas[0]
    for meta in metas[1:]:
        why = match_dark_flat(ref, meta)
        if why:
            raise CalibrationError(f"flats do not share a setting: {why}")


def _frame_data(item):
    if isinstance(item, (str, Path)):
        return item
    if isinstance(item, tuple) and len(item) == 2 and not isinstance(item[1], (int, float, np.ndarray)):
        return item[0]
    return item


def _frame_meta_of(item) -> dict | None:
    if isinstance(item, tuple) and len(item) == 2 and not isinstance(item[1], (int, float, np.ndarray)):
        meta = item[1]
        if isinstance(meta, fits.Header):
            return frame_meta(meta)
        return dict(meta)
    if isinstance(item, (str, Path)):
        with fits.open(item, memmap=False) as hdul:
            return frame_meta(hdul[0].header)
    return None


def _load_frame(data):
    """An array, a FITS path, or a row-sliceable 2-D frame (the combine() tile protocol)."""
    if isinstance(data, np.ndarray):
        if data.ndim != 2:
            raise CalibrationError("calibration frames must be raw 2-D images")
        return data
    if isinstance(data, (str, Path)):
        frame, _exptime = _lazy(data)
        if frame is None:
            loaded, _header, _info = load_fits(data)
            if loaded.ndim != 2:
                raise CalibrationError("calibration frames must be raw 2-D images")
            return loaded
        return frame
    if getattr(data, "ndim", 2) == 2 and hasattr(data, "shape") and hasattr(data, "__getitem__"):
        return data
    raise CalibrationError("calibration frames must be raw 2-D images or FITS paths")


def _master_image(value) -> np.ndarray:
    if isinstance(value, MasterFlat):
        return value.image
    if isinstance(value, MasterDarkFlat):
        if value.image is None:
            raise CalibrationError("master dark flat has no image")
        return value.image
    return value
