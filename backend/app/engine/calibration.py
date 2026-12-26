"""Master bias / dark / flat building and light calibration (CFA-aware)."""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .preempt import check as preempt_check
from .integrate import nanmedian0
from astropy.io import fits

from .fitsio import load_fits
from .outputs import load_master_npy, write_npy_atomic as _write_npy_atomic


class CalibrationError(ValueError):
    pass


def _finite_reduce(cube: np.ndarray, reduce) -> np.ndarray:
    """``reduce(cube[:, valid], axis=0)`` where ``valid`` has at least one finite sample.

    An all-NaN column (a star masked in every light of a strip) is left NaN. Calling nanmean
    on it warns 'Mean of empty slice'.
    """
    valid = np.isfinite(cube).any(axis=0)
    out = np.full(cube.shape[1:], np.nan, np.float32)
    if valid.any():
        out[valid] = reduce(cube[:, valid], axis=0)
    return out


def _combine_cube(cube: np.ndarray, kappa: float, iterations: int) -> np.ndarray:
    if cube.shape[0] < 3:
        return _finite_reduce(cube, np.median).astype(np.float32)
    data = cube.copy()
    for _ in range(iterations):
        center = nanmedian0(data)
        sigma = 1.4826 * nanmedian0(np.abs(data - center))
        sigma = np.maximum(sigma, 1e-6)
        out = np.abs(data - center) > kappa * sigma
        if not out.any():
            break
        data = np.where(out, np.nan, data)
    result = _finite_reduce(data, np.nanmean)
    fallback = _finite_reduce(cube, np.median)
    return np.where(np.isfinite(result), result, fallback).astype(np.float32)


BAND_PIXELS = 2_000_000  # pixels per row band in apply(): bounded temporaries at any frame size
COMBINE_STRIP_PIXELS = 2_000_000  # pixels per strip: bounds the temporaries (a 26 MP x 15-frame cube was ~4 GB)


def combine(frames: list[np.ndarray], kappa: float = 3.0, iterations: int = 3) -> np.ndarray:
    """Sigma-clipped mean of a frame list (median for <3 frames).

    Per-pixel along the frame axis, so it is computed in row strips: same result as one big cube, a fraction of
    the memory (the api was OOM-killed rebuilding 26 MP masters)."""
    if not frames:
        raise CalibrationError("no frames to combine")
    shape = frames[0].shape
    for f in frames:
        if f.shape != shape:
            raise CalibrationError(f"calibration frames differ in size: {f.shape} vs {shape}")
    if len(shape) == 0:
        return _combine_cube(np.stack([np.asarray(f, dtype=np.float32) for f in frames], axis=0), kappa, iterations)
    per_row = int(np.prod(shape[1:])) if len(shape) > 1 else 1
    step = max(1, COMBINE_STRIP_PIXELS // max(1, per_row))
    result = np.empty(shape, dtype=np.float32)
    for y0 in range(0, shape[0], step):
        preempt_check()  # a master rebuild gives way to a waiting light between strips
        cube = np.stack([np.asarray(f[y0:y0 + step], dtype=np.float32) for f in frames], axis=0)
        result[y0:y0 + step] = _combine_cube(cube, kappa, iterations)
    return result


class _LazyFrame:
    """A raw 2-D integer/float FITS frame read row band by row band (seek + read at the data offset; works on Windows): a master rebuild
    from N frames held N x 104 MB in memory at 26 MP; combine() only needs one strip of each at a time
    (QA 44e5528 P3-6). Values are identical to load_fits() (BZERO/BSCALE applied, float32)."""

    _DTYPES = {8: ">u1", 16: ">i2", 32: ">i4", -32: ">f4", -64: ">f8"}

    def __init__(self, path: Path, header, offset: int):
        self.path = Path(path)
        self.offset = int(offset)
        self.dtype = np.dtype(self._DTYPES[int(header["BITPIX"])])
        self.shape = (int(header["NAXIS2"]), int(header["NAXIS1"]))
        self.bzero = float(header.get("BZERO", 0) or 0)
        self.bscale = float(header.get("BSCALE", 1) or 1)
        self.ndim = 2

    def __getitem__(self, sl):
        if not isinstance(sl, slice) or sl.step not in (None, 1):
            return self.load()[sl]
        y0, y1, _ = sl.indices(self.shape[0])
        y1 = max(y0, y1)
        row = self.shape[1] * self.dtype.itemsize
        # seek + read on a handle opened for this call only: os.pread does not exist on Windows,
        # and a private handle means concurrent readers never share a file position.
        want = (y1 - y0) * row
        chunks = []
        got = 0
        with open(self.path, "rb") as fh:
            fh.seek(self.offset + y0 * row)
            while got < want:
                piece = fh.read(want - got)
                if not piece:
                    break
                chunks.append(piece)
                got += len(piece)
        buf = b"".join(chunks)
        if len(buf) != (y1 - y0) * row:
            raise CalibrationError(f"{self.path.name}: FITS file is truncated")
        raw = np.frombuffer(buf, dtype=self.dtype).reshape(y1 - y0, self.shape[1])
        if self.dtype.kind == "f":
            out = raw.astype(np.float32)
            if self.bscale != 1:
                out *= np.float32(self.bscale)
            if self.bzero:
                out += np.float32(self.bzero)
            return out
        if self.bscale == 1 and float(self.bzero).is_integer():
            return (raw.astype(np.int64) + int(self.bzero)).astype(np.float32)
        return (raw * self.bscale + self.bzero).astype(np.float32)

    def load(self) -> np.ndarray:
        return self[0:self.shape[0]]


def _lazy(path) -> tuple["_LazyFrame | None", float]:
    """A _LazyFrame for a plain 2-D primary-HDU FITS (what the ASIAIR writes); None for anything else."""
    from .fitsio import describe
    try:
        with fits.open(path, memmap=False, lazy_load_hdus=True) as hdul:
            hdr = hdul[0].header
            if int(hdr.get("NAXIS", 0)) != 2 or int(hdr.get("BITPIX", 0)) not in _LazyFrame._DTYPES \
                    or "BLANK" in hdr or hdr.get("XTENSION"):
                return None, 0.0
            offset = hdul.fileinfo(0)["datLoc"]
            info = describe(hdr, (int(hdr["NAXIS2"]), int(hdr["NAXIS1"])))
        frame = _LazyFrame(Path(path), hdr, offset)
        row = frame.shape[1] * frame.dtype.itemsize
        if Path(path).stat().st_size < offset + frame.shape[0] * row:
            return None, 0.0  # truncated: let load_fits report it
        return frame, float(info.exptime)
    except (OSError, KeyError, ValueError, TypeError):
        return None, 0.0


def _load_all(paths) -> tuple[list, list[float]]:
    images, exps = [], []
    for p in paths:
        preempt_check()  # a master rebuild reads 5-50 x 52 MB frames: give way between them too
        if isinstance(p, np.ndarray):
            images.append(p.astype(np.float32))
            exps.append(0.0)
            continue
        frame, exptime = _lazy(p)
        if frame is not None:
            images.append(frame)
            exps.append(exptime)
            continue
        data, _, info = load_fits(p)
        if data.ndim != 2:
            raise CalibrationError("calibration frames must be raw (un-debayered) 2-D frames")
        images.append(data)
        exps.append(info.exptime)
    return images, exps


@dataclass
class CalibrationSet:
    """One rig's calibration masters. All optional."""

    bias: np.ndarray | None = None
    dark: np.ndarray | None = None
    dark_exptime: float = 0.0
    dark_includes_bias: bool = True
    flat: np.ndarray | None = None  # normalized to median 1 (per CFA cell if cfa_equalize)
    hot_pixels: np.ndarray | None = None
    notes: list[str] = field(default_factory=list)
    # Master flat dark (flat darks / dark flats): taken at the flats' exposure, it is subtracted from the flats. It is
    # kept so it can be saved, reused from the library, and stand in for a bias on lights (see light_offset()).
    darkflat: np.ndarray | None = None
    # How the lights' sensor offset is removed when there is no bias and no dark but there is a flat
    # (docs/calibration_offset.md): a frame (a matching master bias or flat dark) or a pedestal fitted per light.
    offset_frame: np.ndarray | None = None
    offset_source: str | None = None
    manual: bool = False
    fit_pedestal: bool = False
    last_offset: dict | None = None  # what apply() did about the offset for the last light

    @property
    def empty(self) -> bool:
        return self.bias is None and self.dark is None and self.flat is None

    @property
    def needs_offset(self) -> bool:
        """A flat is about to divide a light that nothing has taken the sensor offset out of."""
        return self.flat is not None and self.bias is None and self.dark is None

    def describe(self) -> dict:
        return {
            "bias": self.bias is not None,
            "dark": self.dark is not None,
            "dark_exptime": self.dark_exptime,
            "flat": self.flat is not None,
            "darkflat": self.darkflat is not None,
            "hot_pixels": int(self.hot_pixels.sum()) if self.hot_pixels is not None else 0,
            "notes": list(self.notes),
        }

    # ---- building ---------------------------------------------------------
    @classmethod
    def build(
        cls,
        bias=None,
        darks=None,
        flats=None,
        dark_flats=None,
        bayer: bool = True,
        hot_sigma: float = 8.0,
        bias_master: np.ndarray | None = None,
        darkflat_master: np.ndarray | None = None,
        dark_master: np.ndarray | None = None,
        dark_master_exptime: float = 0.0,
        dark_for_flats: bool = True,
        picked: dict[str, np.ndarray] | None = None,
    ) -> "CalibrationSet":
        """An explicit picked mapping uses only those masters, with one global flat median.
        Without picks, preserve the automatic library path described below.

        ``dark_master``: a saved master dark (reused from the library, not rebuilt here). It is only used for the
        flats, when it is at the flats' exposure (QA b856fcc info: P3-E for library darks too); the lights load it
        from the rig folder as before. ``dark_for_flats`` (QA 482b5e5 P3-H): False when the dark was shot at another
        gain/offset/temperature than the flats; then neither master dark is subtracted from them (bias instead)."""
        if picked is not None:
            frames = {k: np.asarray(v, dtype=np.float32) for k, v in picked.items()}
            cal = cls(manual=True, dark=frames.get("dark"), bias=frames.get("bias"))
            if "flat" in frames:
                cal.darkflat = frames.get("darkflat")
                offset = frames.get("darkflat", cal.bias)
                flat = frames["flat"]
                cal.flat = normalize_flat(flat if offset is None else flat - offset, bayer=False, standard=True)
            return cal
        cal = cls()
        if bias:
            images, _ = _load_all(bias)
            cal.bias = combine(images)
            cal.notes.append(f"master bias from {len(images)} frames")
        elif bias_master is not None:  # a saved master bias (QA 263bb4b P2-2a): darks' hot pixels and flats use it
            cal.bias = np.asarray(bias_master, dtype=np.float32)
        if darks:
            images, exps = _load_all(darks)
            cal.dark = combine(images)
            cal.dark_exptime = float(np.median(exps)) if exps else 0.0
            cal.notes.append(f"master dark from {len(images)} frames ({cal.dark_exptime:g}s)")
            cal.hot_pixels = hot_pixel_map(cal.dark, cal.bias, hot_sigma)
        if flats:
            images, fexps = _load_all(flats)
            flat = combine(images)
            flat_exp = float(np.median(fexps)) if fexps else 0.0
            if dark_flats:
                df, _ = _load_all(dark_flats)
                cal.darkflat = combine(df)
                flat = flat - cal.darkflat
                cal.notes.append(f"flat dark-subtracted with {len(df)} flat darks")
            elif darkflat_master is not None:  # a saved master flat dark (this rig's, or the library's)
                cal.darkflat = np.asarray(darkflat_master, dtype=np.float32)
                flat = flat - cal.darkflat
                cal.notes.append("flat dark-subtracted with a saved master flat dark")
            elif dark_for_flats and cal.dark is not None and flat_exp and abs(flat_exp - cal.dark_exptime) <= max(0.0005, 0.005 * flat_exp):
                # QA P3-E: a master dark at the flats' exposure is exactly a flat dark for them (offset + dark current)
                flat = flat - cal.dark
                cal.notes.append(f"flat dark-subtracted with the master dark ({cal.dark_exptime:g}s)")
            elif dark_for_flats and cal.dark is None and dark_master is not None and flat_exp and dark_master_exptime \
                    and abs(flat_exp - dark_master_exptime) <= max(0.0005, 0.005 * flat_exp) \
                    and tuple(np.shape(dark_master)) == tuple(flat.shape):
                flat = flat - np.asarray(dark_master, dtype=np.float32)
                cal.notes.append(f"flat dark-subtracted with the saved master dark ({dark_master_exptime:g}s)")
            elif cal.bias is not None:
                flat = flat - cal.bias
                cal.notes.append("flat bias-subtracted")
            cal.flat = normalize_flat(flat, bayer=bayer)
            cal.notes.append(f"master flat from {len(images)} frames")
        return cal

    # ---- applying ---------------------------------------------------------
    def apply(self, light: np.ndarray, exptime: float = 0.0, bayer: bool = True, inplace: bool = False) -> np.ndarray:
        """Bias/dark/flat + hot pixels. Row bands over the (memory-mapped, float32) masters: same result as whole-frame
        arithmetic, but the dark scaling and division temporaries are one band, not 3 x 104 MB at 26 MP (QA 44e5528
        P3-6). ``inplace`` reuses a float32 ``light`` the caller no longer needs."""
        hot = self.hot_pixels is not None and bool(np.any(self.hot_pixels))
        if self.empty and not hot:
            return np.asarray(light, dtype=np.float32)
        arr = np.asarray(light)
        data = arr if (inplace and arr.dtype == np.float32 and arr.flags.writeable) else np.array(arr, dtype=np.float32)
        for name, master in (("bias", self.bias), ("dark", self.dark), ("flat", self.flat)):
            if master is not None and master.shape != data.shape:
                raise CalibrationError(f"master {name} is {master.shape}, light is {data.shape}")
        if self.offset_frame is not None and self.offset_frame.shape != data.shape:
            raise CalibrationError(f"offset frame is {self.offset_frame.shape}, light is {data.shape}")
        pedestal = 0.0
        self.last_offset = None
        if self.needs_offset:
            if self.offset_frame is not None:
                self.last_offset = {"source": self.offset_source or "frame",
                                    "adu": round(float(np.median(self.offset_frame[::7, ::7])), 1)}
            elif self.fit_pedestal:
                est = estimate_pedestal(data, self.flat, bayer=bayer)
                pedestal = est["adu"] if est["ok"] else 0.0
                self.last_offset = {"source": "fitted" if est["ok"] else "none", **est}
            else:
                self.last_offset = {"source": "none"}
        scale = None
        if not self.manual and self.dark is not None and self.bias is not None and self.dark_exptime > 0 and exptime > 0 \
                and abs(exptime - self.dark_exptime) > 1e-3:
            scale = exptime / self.dark_exptime  # scale thermal signal only
        h = data.shape[0]
        step = max(1, BAND_PIXELS // max(1, int(np.prod(data.shape[1:])) if data.ndim > 1 else 1))
        if self.empty:
            # Hot/cold map only (synthetic, no bias/dark/flat): skip the band arithmetic.
            h = 0
        for y0 in range(0, h, step):
            y1 = min(h, y0 + step)
            band = data[y0:y1]
            if self.dark is not None:
                if scale is not None:
                    b = self.bias[y0:y1]
                    band -= b + (self.dark[y0:y1] - b) * scale
                else:
                    band -= self.dark[y0:y1]
            elif self.bias is not None:
                band -= self.bias[y0:y1]
            elif self.offset_frame is not None and self.flat is not None:
                band -= self.offset_frame[y0:y1]
            elif pedestal:
                band -= np.float32(pedestal)
            if self.flat is not None:
                band /= self.flat[y0:y1] if self.manual else np.maximum(self.flat[y0:y1], 1e-3)
        if self.hot_pixels is not None and self.hot_pixels.any():
            data = fix_pixels(data, self.hot_pixels, step=2 if bayer else 1, inplace=True)
        return data


PEDESTAL_MIN_SPREAD = 0.005  # flat must vary >= 0.5 % (p5..p95) to fit an offset from it (QA P2-A: 4 % left 14-53 % gradients)
PEDESTAL_BINS = 24


def estimate_pedestal(light: np.ndarray, flat: np.ndarray, bayer: bool = True, stride: int = 4) -> dict:
    """The sensor offset (ADU) still in a light, fitted from the vignetting in its flat (docs/calibration_offset.md).

    Away from stars, a raw light is  L = P + S * F  (P the offset, S the sky, F the normalized master flat).
    Binning the pixels by F and taking the median of L in each bin (stars and hot pixels drop out of a median)
    gives points on that line; a least-squares fit with one sky slope per CFA cell and one shared intercept gives P.
    Camera independent: no ADU scale or header card is needed. When the flat barely varies, the offset hardly
    matters (the error it leaves is P * (1/F - 1)) and is not fitted. The result is clamped to [0, darkest bin]."""
    data = np.asarray(light)
    fl = np.asarray(flat)
    cells = [(r, c) for r in range(2) for c in range(2)] if bayer else [(0, 0)]
    step = 2 * stride if bayer else stride
    xs, ys, cell_idx = [], [], []
    spread = 0.0
    floor = np.inf
    for i, (r, c) in enumerate(cells):
        L = np.asarray(data[r::step, c::step], dtype=np.float32).ravel() if bayer else np.asarray(data[::step, ::step], dtype=np.float32).ravel()
        F = np.asarray(fl[r::step, c::step], dtype=np.float32).ravel() if bayer else np.asarray(fl[::step, ::step], dtype=np.float32).ravel()
        ok = np.isfinite(L) & np.isfinite(F) & (F > 0.05)
        L, F = L[ok], F[ok]
        if L.size < PEDESTAL_BINS * 50:
            return {"ok": False, "adu": 0.0, "why": "frame too small"}
        lo, hi = np.percentile(F, [5, 95])
        spread = max(spread, float(hi - lo))
        edges = np.quantile(F, np.linspace(0.02, 0.98, PEDESTAL_BINS + 1))
        idx = np.clip(np.searchsorted(edges, F, side="right") - 1, 0, PEDESTAL_BINS - 1)
        for b in range(PEDESTAL_BINS):
            m = idx == b
            if m.sum() < 30:
                continue
            xs.append(float(np.median(F[m])))
            ys.append(float(np.median(L[m])))
            cell_idx.append(i)
            floor = min(floor, ys[-1])
    if spread < PEDESTAL_MIN_SPREAD or len(xs) < 8:
        return {"ok": False, "adu": 0.0, "why": "flat too even to fit an offset", "spread": round(spread, 4)}
    x = np.array(xs)
    y = np.array(ys)
    ci = np.array(cell_idx)
    keep = np.ones(len(x), bool)
    coef = None
    for _ in range(3):  # least squares, then drop outlying bins (a gradient, a nebula) and refit
        A = np.zeros((len(x), 1 + len(cells)))
        A[:, 0] = 1.0
        A[np.arange(len(x)), 1 + ci] = x
        coef, *_ = np.linalg.lstsq(A[keep], y[keep], rcond=None)
        res = y - A @ coef
        mad = 1.4826 * float(np.median(np.abs(res[keep] - np.median(res[keep])))) or 1e-6
        new = np.abs(res) < 3.5 * mad
        if new.sum() < 8 or (new == keep).all():
            break
        keep = new
    p = float(coef[0])
    clamped = min(max(p, 0.0), float(floor))
    return {"ok": True, "adu": round(clamped, 2), "raw_fit": round(p, 2), "spread": round(spread, 4),
            "bins": int(keep.sum())}


def normalize_flat(flat: np.ndarray, bayer: bool = True, *, standard: bool = False) -> np.ndarray:
    """Normalize a master flat to unit median.

    For CFA data the four Bayer cells are normalized to one common median so the
    flat corrects vignetting and dust without changing the white balance of the
    light (the color calibration step handles balance).
    """
    flat = np.asarray(flat, dtype=np.float32)
    level = float(np.nanmedian(flat))
    if not np.isfinite(level) or level <= 0:
        raise CalibrationError("master flat has no signal")
    out = flat / np.float32(level)
    if standard:
        # One median for the whole frame, in float32. Nonpositive pixels divide by 1.
        return np.where(np.isfinite(out) & (out > 0), out, np.float32(1)).astype(np.float32, copy=False)
    if bayer:
        # Remove the flat panel's own color: equalize each CFA cell to median 1.
        for r in range(2):
            for c in range(2):
                cell = out[r::2, c::2]
                m = float(np.nanmedian(cell))
                if m > 0:
                    out[r::2, c::2] = cell / m
    return np.where(np.isfinite(out) & (out > 0.05), out, 1.0).astype(np.float32)


def hot_pixel_map(dark: np.ndarray, bias: np.ndarray | None, sigma: float = 8.0) -> np.ndarray:
    thermal = dark - bias if bias is not None else dark - np.median(dark)
    med = float(np.median(thermal))
    mad = float(np.median(np.abs(thermal - med))) * 1.4826
    mad = max(mad, 1e-3)
    return (thermal - med) > sigma * mad


def fix_pixels(data: np.ndarray, mask: np.ndarray, step: int = 2, inplace: bool = False) -> np.ndarray:
    """Replace masked pixels with the median of same-color neighbours. Masked pixels are never used as neighbours,
    so fixing in place gives the same result as fixing a copy."""
    out = data if inplace else data.copy()
    ys, xs = np.nonzero(mask)
    h, w = data.shape
    for y, x in zip(ys, xs):
        vals = []
        for dy in (-step, 0, step):
            for dx in (-step, 0, step):
                if dy == 0 and dx == 0:
                    continue
                yy, xx = y + dy, x + dx
                if 0 <= yy < h and 0 <= xx < w and not mask[yy, xx]:
                    vals.append(out[yy, xx])
        if vals:
            out[y, x] = float(np.median(vals))
    return out


def save_master(path: str | Path, image: np.ndarray, kind: str, exptime: float = 0.0) -> None:
    header = fits.Header()
    header["IMAGETYP"] = f"Master {kind}"
    header["EXPTIME"] = float(exptime)
    header["CREATOR"] = "StackTogether"
    fits.writeto(path, np.asarray(image, dtype=np.float32), header, overwrite=True)


def _sidecar_key(path: Path) -> str:
    st = path.stat()
    return f"{st.st_mtime_ns}-{st.st_size}-{st.st_ino}"


def load_master(path: str | Path) -> np.ndarray:
    """A master FITS as a read-only float32 memory map (QA 44e5528 P3-6: every light used to read 3 x 104 MB of
    masters into private memory, and two lights in parallel held two copies). The first load writes a native
    float32 .npy next to the FITS, keyed by the FITS file's mtime/size/inode, so a rebuilt or copied master is
    never read through a stale sidecar. Falls back to an in-memory copy if the sidecar cannot be written."""
    path = Path(path)
    key = _sidecar_key(path)
    side = path.with_name(f".{path.stem}.{key}.npy")
    if not side.exists():
        data = np.asarray(fits.getdata(path), dtype=np.float32)
        try:
            for old in path.parent.glob(f".{path.stem}.*.npy"):
                old.unlink(missing_ok=True)
            _write_npy_atomic(side, data)
        except OSError:
            return data
    arr = load_master_npy(side)
    if arr is not None:
        return arr
    return np.asarray(fits.getdata(path), dtype=np.float32)


def load_hot_pixels(dark_path: Path, bias_path: Path | None, dark: np.ndarray, bias: np.ndarray | None,
                    sigma: float = 8.0) -> np.ndarray:
    """hot_pixel_map() of these masters, cached as a .npy keyed by both masters (it took ~300 MB of temporaries
    and ~1 s for every light)."""
    key = _sidecar_key(dark_path) + ("_" + _sidecar_key(bias_path) if bias_path is not None else "")
    side = dark_path.with_name(f".hot_pixels.{key}.npy")
    arr = load_master_npy(side)
    if arr is not None:
        return arr
    mask = hot_pixel_map(dark, bias, sigma)
    try:
        for old in dark_path.parent.glob(".hot_pixels.*.npy"):
            old.unlink(missing_ok=True)
        _write_npy_atomic(side, mask)
    except OSError:
        pass
    return mask


def _median_filter_par(img: np.ndarray, footprint: np.ndarray, parts: int = 4) -> np.ndarray:
    """scipy median_filter(img, footprint, mode="mirror") in row strips on threads (ndimage releases the GIL).
    Each strip carries a halo of the footprint radius, so the result is identical to one call."""
    from concurrent.futures import ThreadPoolExecutor
    from scipy.ndimage import median_filter

    h = img.shape[0]
    halo = footprint.shape[0] // 2
    if h < 64 * parts:
        return median_filter(img, footprint=footprint, mode="mirror")
    bounds = [(h * i // parts, h * (i + 1) // parts) for i in range(parts)]
    out = np.empty_like(img)

    def run(b):
        r0, r1 = b
        a0, a1 = max(0, r0 - halo), min(h, r1 + halo)
        # Mirror at real image edges; inner strip edges see real rows through the halo.
        res = median_filter(img[a0:a1], footprint=footprint, mode="mirror")
        out[r0:r1] = res[r0 - a0:r0 - a0 + (r1 - r0)]

    with ThreadPoolExecutor(max_workers=parts) as pool:
        list(pool.map(run, bounds))
    return out


def _same_colour_median_at(data: np.ndarray, bad: np.ndarray, step: int) -> np.ndarray:
    """At each bad pixel, what median_filter(data, footprint=<8 same-colour neighbours>, mode="mirror") gives,
    computed only there (rank 4 of 8 sorted, like scipy) instead of over all 26 MP."""
    ys, xs = np.nonzero(bad)
    h, w = data.shape

    def mirror(i, n):
        i = np.where(i < 0, -i, i)
        return np.where(i >= n, 2 * (n - 1) - i, i)

    vals = [data[mirror(ys + dy, h), mirror(xs + dx, w)]
            for dy in (-step, 0, step) for dx in (-step, 0, step) if dy or dx]
    return np.sort(np.stack(vals, axis=1), axis=1)[:, len(vals) // 2]


def cosmetic_correct(raw: np.ndarray, cfa: bool = True, sigma: float = 6.0, inplace: bool = False) -> tuple[np.ndarray, int]:
    """Remove isolated hot/cold pixels (no dark needed), like Siril's cosmetic correction.

    A pixel is hot when it stands far above the median of its 8 immediate
    neighbours *and* those neighbours are not themselves lit (a star, even an
    undersampled one, lights its neighbours; a hot pixel does not). It is
    replaced by the median of its same-colour neighbours (2 px away on a CFA).

    Same arithmetic as before, with the full-frame temporaries reused in place (QA 44e5528 P3-6: 26 MP took ~570 MB
    over the frame); ``inplace`` fixes a float32 ``raw`` the caller no longer needs instead of a copy.
    """
    arr = np.asarray(raw)
    data = arr if arr.dtype == np.float32 else arr.astype(np.float32)
    # Equalize the four CFA cells so sky colour does not look like pixel-to-pixel structure.
    eq = data.copy()
    if cfa:
        for r in range(2):
            for c in range(2):
                m = float(np.median(eq[r::2, c::2]))
                if m > 0:
                    eq[r::2, c::2] /= m
    else:
        m = float(np.median(eq))
        if m > 0:
            eq /= m
    ring = np.ones((3, 3), bool)
    ring[1, 1] = False
    med8 = _median_filter_par(eq, ring)
    level = float(np.median(eq))
    excess = np.subtract(eq, med8, out=eq)  # eq is not needed any more
    del eq
    centre = float(np.median(excess))
    dev = np.subtract(excess, centre)
    np.abs(dev, out=dev)
    spread = 1.4826 * float(np.median(dev, overwrite_input=True))
    del dev
    spread = max(spread, 1e-6)
    lit = np.subtract(med8, level, out=med8)
    del med8
    bad = excess > sigma * spread
    h = excess.shape[0]
    step = max(1, 2_000_000 // max(1, excess.shape[1] if excess.ndim > 1 else 1))
    for y0 in range(0, h, step):  # hot: neighbours not lit; banded so 0.15 * excess is one band
        sl = slice(y0, y0 + step)
        bad[sl] &= lit[sl] < 0.15 * excess[sl]
        bad[sl] |= excess[sl] < -sigma * 2 * spread
    del lit, excess
    n = int(bad.sum())
    if n == 0:
        return data, 0
    step = 2 if cfa else 1
    vals = _same_colour_median_at(data, bad, step)
    out = data if (inplace and data is arr and arr.flags.writeable) or data is not arr else data.copy()
    out[bad] = vals
    return out, n
