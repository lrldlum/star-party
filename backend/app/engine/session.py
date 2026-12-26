"""Live, multi-member party stack with contribution tracking and leave policy.

State lives in one directory::

    <root>/manifest.json        members, subs, settings, history
    <root>/calib/<member>/<rig>/ master bias/dark/flat FITS
    <root>/cache/<sub>.npy       registered + normalized frame (float32 HxWx3)
    <root>/outputs/              master.fits (linear) + stretched TIFF/PNG/JPEG of the
                                 primary channel (color when there are OSC subs)
    <root>/outputs/channels/<ch>/ per-filter master: master.fits, master_linear.npy, preview.jpg
                                 for ch in color, L, R, G, B, Ha, OIII, SII (and other)
    <root>/outputs/blend/<R|L>/  latest Ha-to-R / Ha-to-L blend of the master

Per-filter masters: each light is put in a channel when it arrives (OSC/Bayer
subs -> ``color``; mono subs by their FITS FILTER card, see ``channels.py``).
All channels register to the same reference grid, but each is normalized and
integrated only with subs of its own filter.

Leave policy (Justin, Nov 14 2026): when a member leaves, their subs STAY in
the shared stack by default and they keep their credit. A member may opt to
pull their subs out when leaving; those subs are marked ``withdrawn``, their
cached registered pixels are deleted, and the master is re-integrated from
everyone else's data.
"""

from __future__ import annotations

import fcntl
import gc
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
import logging
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from datetime import datetime, timezone

import numpy as np

from app.config import party_accumulator_enabled

from . import heavy
from .preempt import check as preempt_check
from .party_stack import PartyStack
from .quality_weights import (
    FrameMetrics, native_fwhm_px, pixel_scale_arcsec, quality_weight_breakdown,
)
from astropy.io import fits
from scipy.spatial import cKDTree

from .align import AlignmentError, Transform, find_transform, phase_correlate, warp
from .autocal import (autocal_block, autocal_due, before_after_state, calibration_pedestal, has_real_calibration,
                     persistence_mask, rig_report, superflat)
from .channels import (BLEND_MODES, CHANNELS, COLOR, COMBINE_MODES, NARROWBAND, OTHER, _norm_target, blend_narrowband,
                       blend_rgb_into_color, classify_sub, combine_rgb, product_name)
from .calibration import CalibrationError, CalibrationSet, cosmetic_correct, load_hot_pixels, load_master, save_master
from .debayer import debayer
from .fitsio import load_fits
from .integrate import (IntegrationParams, RunningStack, compute_normalization, integrate, robust_stats,
                        robust_stats_banded)
from .atomic_io import atomic_replace, read_json_retry
from .outputs import (ensure_master_npy, load_master_npy, master_npy_readable, publish_tmp, sweep_stale_tmp, write_jpeg,
                       write_master_fits, write_npy_atomic, write_png16, write_preview_png, write_tiff16)
from .progressive import FAST_PREVIEW_NAME, write_fast_preview
from .sky_background import contributor_sky, dark_sky_weights, measure_sky_background
from .stars import assess, detect_stars, luminance
from .frame_gate import GATE_CODES, GateConfig, evaluate as evaluate_gate, measure_hfr, rig_baseline
from .stretch import StretchParams, apply_stretch, channel_balance, live_autostretch

log = logging.getLogger(__name__)


def _aggregate_breakdown(subs: list[dict]) -> dict | None:
    """Weight-averaged noise, sharpness and overlap for one contributor."""
    rows = [s.get("weight_breakdown") for s in subs if isinstance(s.get("weight_breakdown"), dict)]
    if not rows:
        return None
    weights = [float(s.get("stack_weight") or 0.0) for s in subs if isinstance(s.get("weight_breakdown"), dict)]
    total = sum(weights) or float(len(rows))
    out = {}
    for key in ("noise", "sharpness", "overlap"):
        out[key] = round(sum(float(row.get(key) or 0.0) * (w or 1.0) for row, w in zip(rows, weights)) / total, 4)
    units = {row.get("fwhm_unit") for row in rows if row.get("fwhm_unit")}
    out["fwhm_unit"] = units.pop() if len(units) == 1 else "mixed"
    return out

# Set when a live preview has been written and the manifest has live_preview. Tests wait on this
# instead of sleeping until last_render moves (integrate() bumps that too).
_preview_cv = threading.Condition()
_preview_note: dict[str, int] = {}


def _preview_key(root) -> str:
    return str(Path(root).resolve())


def note_live_preview(root, subs: int) -> None:
    with _preview_cv:
        _preview_note[_preview_key(root)] = int(subs)
        _preview_cv.notify_all()


def wait_for_live_preview(root, subs: int, timeout: float = 120.0) -> dict:
    """Block until a published live preview includes at least ``subs`` lights, then return the manifest.

    Wakes on ``note_live_preview``, not on a timer. ``timeout`` is only the failure bound.
    """
    key = _preview_key(root)
    deadline = time.monotonic() + timeout
    while True:
        with _preview_cv:
            remaining = deadline - time.monotonic()
            ready = _preview_note.get(key, 0) >= subs
            if not ready:
                if remaining <= 0 or not _preview_cv.wait(remaining):
                    raise TimeoutError(f"live preview did not reach {subs} subs")
                continue
        manifest = read_json_retry(Path(root).joinpath("manifest.json"))
        got = int((manifest.get("live_preview") or {}).get("subs") or 0)
        preview = Path(root) / "outputs" / "preview.png"
        if got >= subs and preview.is_file():
            return manifest
        with _preview_cv:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not _preview_cv.wait(remaining):
                raise TimeoutError(f"live preview did not reach {subs} subs")

FULL_CAL = {"bias", "dark", "flat"}  # a light calibrated on arrival with all three needs no kept raw

ACTIVE = "active"
LEFT = "left"
KEEP = "kept"
WITHDRAWN = "withdrawn"



# Bumped whenever the Live view's look changes: previews rendered with an older version are re-rendered (P2-F).
LIVE_STRETCH_VERSION = 3
LIVE_RUNNING_VERSION = 2  # bumped when RunningStack rejection changes so stale caches rebuild
LIVE_PREVIEW_EDGE = 1200  # Live view source size: 6248 px frames -> 1249 px (block of 5); phone screens are ~1200 px wide
# Live view: exact rejection stack (preview size) while few lights; beyond that a persisted running clipped mean, so a
# light's Live view costs the same at light 50 as at light 5 (QA ec77050 P1-1: it grew 0.5 s -> 7 s by light 12).
LIVE_EXACT_MAX = int(os.environ.get("LIVE_EXACT_MAX", "3"))


# ---------------------------------------------------------------- bounded-memory helpers (QA 44e5528 P3-6)
BAND_ROWS = 256


def _tmp_memmap(path: Path, shape: tuple, tmp_files: list) -> np.ndarray:
    tmp_files.append(path)
    return np.lib.format.open_memmap(path, mode="w+", dtype=np.float32, shape=tuple(int(x) for x in shape))


def _anon_memmap(dirpath: Path, shape: tuple) -> np.memmap:
    """A float32 scratch array in an UNLINKED file (O_TMPFILE where supported) in ``dirpath`` (QA mem-fixes P3-2/3).

    Nothing ever appears in tmp/ (no stale files after a crash), the space is freed the moment the array is dropped,
    and its pages are usually discarded before writeback, so the scratch colour frame costs ~no disk writes; under
    memory pressure the kernel can still write it out instead of holding it in RAM."""
    dirpath.mkdir(parents=True, exist_ok=True)
    shape = tuple(int(x) for x in shape)
    with tempfile.TemporaryFile(dir=dirpath) as f:
        f.truncate(int(np.prod(shape)) * 4)
        return np.memmap(f, dtype=np.float32, mode="r+", shape=shape)  # mmap keeps its own fd; f may close


def _drop_file_cache(path: Path) -> None:
    """Tell the kernel this file's (clean) pages are not needed again, so a recalibration does not fill the
    container's page cache (QA mem-fixes P3-2: 33k memory.max reclaim events at 2.7 GB anon under the 6 GB cap)."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    except (OSError, AttributeError):
        pass
    finally:
        os.close(fd)


def _release(arr) -> None:
    """Drop a memory map's pages from this process (the data stays in the file). Named files are written back
    first (their pages become clean, so the kernel can reclaim them cheaply); unlinked scratch maps are not
    (writing them back would only add disk writes: they are dropped soon)."""
    mm = getattr(arr, "_mmap", None)
    if mm is None:
        return
    try:
        if getattr(arr, "filename", None) is not None:
            arr.flush()
        import mmap as _mmap_mod
        mm.madvise(_mmap_mod.MADV_DONTNEED)
    except (AttributeError, OSError, ValueError):
        pass


def _luminance_banded(rgb: np.ndarray, rows: int = BAND_ROWS) -> np.ndarray:
    """luminance(rgb) computed row band by row band (same values; no full-frame float temporaries)."""
    if rgb.ndim == 2:
        return np.asarray(rgb, dtype=np.float32)
    h = rgb.shape[0]
    lum = np.empty(rgb.shape[:2], dtype=np.float32)
    for y0 in range(0, h, rows):
        lum[y0:y0 + rows] = luminance(np.asarray(rgb[y0:y0 + rows]))
    _release(rgb)
    return lum


def _write_cache_banded(dst: Path, src: np.ndarray, fn, tmp_files: list, rows: int = BAND_ROWS) -> None:
    """dst = fn(src) as float32 .npy, written in row bands into a memory-mapped temp file next to dst, which then
    replaces dst in one step (a reader mapping the old file keeps it; a crash never leaves half a frame)."""
    tmp = dst.with_name(f".{dst.stem}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp.npy")
    out = _tmp_memmap(tmp, src.shape, tmp_files)
    for y0 in range(0, src.shape[0], rows):
        band = np.asarray(src[y0:y0 + rows], dtype=np.float32)
        out[y0:y0 + rows] = fn(band) if fn is not None else band
        if (y0 // rows) % 8 == 7:
            _release(out)
            _release(src)
    out.flush()
    _release(out)
    _release(src)
    del out
    # Windows cannot replace a file this process still has memory-mapped: close the source mapping
    # when it is the destination itself (reference rebase reads the cache it rewrites).
    _close_memmap(src)
    # Not dropped from the page cache: the restack right after reads every cache file (dropping them made the
    # 3-member sptest's integration re-read them from disk, 258 -> 421 s). Clean pages are cheap to reclaim.
    try:
        publish_tmp(tmp, dst)
        result = dst
    except PermissionError:
        # Still locked (another reader holds a mapping, e.g. Windows): publish under a new name instead.
        result = dst.with_name(f"{dst.stem.split('.r')[0] if dst.stem.count('.r') else dst.stem}.r{uuid.uuid4().hex[:8]}.npy")
        atomic_replace(tmp, result)
    if tmp in tmp_files:
        tmp_files.remove(tmp)
    return result


def _close_memmap(arr) -> None:
    """Close a numpy memmap's mapping so Windows lets the file be replaced or deleted."""
    mm = getattr(arr, "_mmap", None)
    if mm is None:
        return
    try:
        mm.close()
    except (BufferError, OSError, ValueError):
        gc.collect()
        try:
            mm.close()
        except Exception:
            pass

def preview_source(image: np.ndarray, max_edge: int = 1600) -> np.ndarray:
    """Block-average a master down to at least ``max_edge`` px on its long side, for fast previews."""
    a = np.asarray(image)
    f = max(1, max(a.shape[0], a.shape[1]) // max_edge)
    if f == 1:
        return a
    h, w = (a.shape[0] // f) * f, (a.shape[1] // f) * f
    a = a[:h, :w]
    shape = (h // f, f, w // f, f) + a.shape[2:]
    return a.reshape(shape).mean(axis=(1, 3), dtype=np.float32)

class SessionError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def _light_meta(path) -> dict | None:
    """master_library.frame_meta() of a light file's header (None if it cannot be read)."""
    from .master_library import frame_meta
    try:
        return frame_meta(fits.getheader(path))
    except Exception:
        return None


_LIB_BIAS_TTL_S = 300.0
_lib_bias_cache: dict[tuple, tuple[float, dict | None]] = {}


def library_bias_for(stacks_root: Path, member_id: str, light_meta: dict) -> dict | None:
    """This member's saved master bias (any earlier stack) that matches the light: same camera, gain, offset,
    binning, size and Bayer pattern (master_library.match "bias"). {path, stack} or None. Cached for a few minutes
    per light setup, so a night of lights scans the library once, not once per light."""
    from .master_library import find_masters
    key = (str(stacks_root), str(member_id), light_meta.get("camera"), light_meta.get("gain"), light_meta.get("offset"),
           light_meta.get("xbin"), tuple(light_meta.get("shape") or ()), light_meta.get("bayer"),
           None if light_meta.get("temp") is None else round(float(light_meta["temp"])))
    hit = _lib_bias_cache.get(key)
    if hit and time.time() - hit[0] < _LIB_BIAS_TTL_S:
        return hit[1]
    try:
        found, _ = find_masters(Path(stacks_root), str(member_id), light_meta, ["bias"])
    except Exception:
        found = {}
    f = found.get("bias")
    out = {"path": Path(f["folder"]) / "master_bias.fits", "stack": f["stack"]} if f else None
    _lib_bias_cache[key] = (time.time(), out)
    return out


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class LiveParams:
    full_restack_limit: int = 40  # full rejection integration after every sub up to this many
    full_restack_every: int = 10  # beyond the limit, full integration every N subs; running mean between
    bin_factor: int = 1  # software binning after debayer (2 = quarter the pixels)
    cosmetic: bool = True  # remove isolated hot/cold pixels before debayering
    phase_fallback: bool = True  # few-star subs from the reference's rig: align by phase correlation
    write_outputs: bool = True
    # A live party folds each sub into the running accumulator and publishes only the
    # preview. master.fits, the 16-bit PNG and the TIFF wait for the end of the night
    # or an explicit integrate.
    defer_full_outputs: bool = False
    # Pre-stack quality gate (defocus, clouds, satellite trails). Host-toggleable.
    quality_gate: bool = True
    quality_gate_hfr: bool = True
    quality_gate_stars: bool = True
    quality_gate_satellite: str = "reject"  # reject | flag | off
    quality_gate_hfr_rel: float = 1.6
    quality_gate_hfr_cap_px: float = 8.0
    quality_gate_star_rel: float = 0.50
    quality_gate_min_baseline: int = 3
    # Mobile Host (2-Person): live view only, smaller preview, no full-resolution accumulator fold.
    preview_only: bool = False
    preview_edge: int = 1200

    @classmethod
    def from_dict(cls, d: dict | None) -> "LiveParams":
        base = cls()
        for k, v in (d or {}).items():
            if hasattr(base, k):
                setattr(base, k, type(getattr(base, k))(v))
        sat = str(base.quality_gate_satellite or "reject").strip().lower()
        base.quality_gate_satellite = sat if sat in ("reject", "flag", "off") else "reject"
        return base


def _bin(rgb: np.ndarray, f: int) -> np.ndarray:
    if f <= 1:
        return rgb
    h, w = rgb.shape[:2]
    h2, w2 = h - h % f, w - w % f
    v = rgb[:h2, :w2].reshape(h2 // f, f, w2 // f, f, rgb.shape[2])
    return np.nanmean(v, axis=(1, 3)).astype(np.float32)


def _named_sha(value: str | None) -> str | None:
    """The sha of the original bytes, when the caller already computed it."""
    if not isinstance(value, str) or len(value) != 64:
        return None
    if any(ch not in "0123456789abcdef" for ch in value):
        return None
    return value


def _header_omits_frame_type(header) -> bool:
    for key in ("IMAGETYP", "FRAME", "FRAMETYP"):
        raw = header.get(key) if hasattr(header, "get") else None
        if raw is not None and str(raw).strip():
            return False
    return True


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()



def master_metrics(image: np.ndarray) -> dict:
    """Compare-table numbers of a master (SPEC 3.2 screen 18): corner falloff (median of the four corner patches vs
    the centre, -0.31 = corners 31 % darker) and background noise (robust pixel-to-pixel scatter; the app shows it
    relative to the group's)."""
    a = np.asarray(preview_source(np.asarray(image), 800), dtype=np.float32)
    lum = a.mean(axis=2) if a.ndim == 3 else a
    h, w = lum.shape
    ph, pw = max(4, h // 10), max(4, w // 10)
    centre = float(np.nanmedian(lum[h // 2 - ph // 2:h // 2 + ph // 2, w // 2 - pw // 2:w // 2 + pw // 2]))
    corners = [lum[:ph, :pw], lum[:ph, -pw:], lum[-ph:, :pw], lum[-ph:, -pw:]]
    corner = float(np.nanmedian([np.nanmedian(c) for c in corners]))
    d = np.diff(lum, axis=1)
    noise = float(1.4826 * np.nanmedian(np.abs(d - np.nanmedian(d))) / np.sqrt(2))
    falloff = (corner / centre - 1.0) if centre and np.isfinite(centre) and centre > 0 else None
    level = centre if centre and centre > 0 else None
    return {"corner_falloff": round(falloff, 4) if falloff is not None else None,
            "noise": round(noise / level, 6) if level else round(noise, 6)}


def _measure_psf(data, is_cfa: bool, info) -> dict | None:
    """Star size of one calibrated light (stars.measure_psf, native pixels) for the leaderboard rating."""
    try:
        from .stars import measure_psf, saturation_level
        if data.ndim != 2:
            return None
        return measure_psf(data, cfa=is_cfa, saturation=saturation_level(info)).to_dict()
    except Exception:
        log.exception("PSF measurement failed")
        return None


IN_STACK_FLAT_DARK_TEMP_C = 5.0  # = the phone's FLAT_DARK_TEMP_TOL_C (mobile/src/asiair/names.ts)


def _matching_flat_darks(dark_flats: list, flat_path) -> tuple[list, dict | None]:
    """Flat darks that match the flats (master_library.match "darkflat"), and what was left out and why."""
    from .master_library import frame_meta, match
    try:
        fm = frame_meta(fits.getheader(flat_path))
    except Exception:
        return dark_flats, None
    keep, why = [], {}
    for p in dark_flats:
        try:
            dm = frame_meta(fits.getheader(p))
            r = match("darkflat", dm, fm)
            # QA b856fcc R1/R2: frames shot WITH these flats (same session) only need the phone's rule: the
            # temperature may be unknown (DSLRs, apps without CCD-TEMP) or within IN_STACK_FLAT_DARK_TEMP_C.
            # The strict rule (both known, +-2 C) stays for reusing a saved master flat dark from the library.
            if r is not None and r.startswith("sensor "):
                dt, ft = dm.get("temp"), fm.get("temp")
                if dt is None or ft is None or abs(dt - ft) <= IN_STACK_FLAT_DARK_TEMP_C:
                    r = None
        except Exception as exc:
            r = f"unreadable ({exc.__class__.__name__})"
        if r is None:
            keep.append(p)
        else:
            why[r] = why.get(r, 0) + 1
    if not why:
        return keep, None
    n = sum(why.values())
    reason = ", ".join(f"{k}" + (f" ({v})" if len(why) > 1 else "") for k, v in why.items())
    note = (f"{n} flat dark{'s' if n != 1 else ''} not used: {reason} from the flats"
            + ("" if keep else "; the flats use a saved master flat dark or the bias instead"))
    return keep, {"count": n, "used": len(keep), "reason": reason, "note": note}

def _dark_fits_flats(dark_meta: dict | None, flat_path) -> bool:
    """QA 482b5e5 P3-H: may a master dark stand in for flat darks? Only when it matches the FLATS like a flat dark
    (master_library.match "darkflat": camera, size, binning, Bayer, gain, offset, exposure), with the same
    temperature leniency as flat darks uploaded with the stack (unknown or within IN_STACK_FLAT_DARK_TEMP_C).
    Unknown dark metadata -> False (the flats fall back to the bias)."""
    from .master_library import frame_meta, match
    if not dark_meta:
        return False
    try:
        fm = frame_meta(fits.getheader(flat_path))
    except Exception:
        return False
    r = match("darkflat", dark_meta, fm)
    if r is not None and r.startswith("sensor "):
        dt, ft = dark_meta.get("temp"), fm.get("temp")
        if dt is None or ft is None or abs(dt - ft) <= IN_STACK_FLAT_DARK_TEMP_C:
            r = None
    return r is None


@contextmanager
def _fcntl_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def _file_lock(path: Path):
    """Exclusive lock. Platform.file_lock when the host package is importable, else fcntl."""
    try:
        from host.platform import get_platform
    except ImportError:
        return _fcntl_lock(path)
    return get_platform().file_lock(Path(path))


def _replace(src, dst) -> None:
    """Atomic replace. Retries PermissionError on Windows via Platform.atomic_replace."""
    atomic_replace(src, dst)


class StackSession:
    # Called right after the live preview (preview.png + last_render.version) is written, i.e. tens of seconds
    # before the full-resolution outputs: the api pushes it to the party room's websockets.
    on_preview = None

    def __init__(self, root: str | Path):
        self.root = Path(root)
        if not (self.root / "manifest.json").exists():
            raise SessionError(f"no stack session at {self.root}", 404)
        self.m = read_json_retry(self.root / "manifest.json")
        self._running: RunningStack | None = None

    # ------------------------------------------------------------ lifecycle
    @classmethod
    def create(cls, root, name: str = "Star Party stack", session_id: str | None = None,
               integration: dict | None = None, stretch: dict | None = None, live: dict | None = None,
               party_id: int | None = None, host_mode: str | None = None) -> "StackSession":
        if party_id is not None:
            from app.party_logic import party_blocks_new_stack

            blocked = party_blocks_new_stack(party_id)
            if blocked:
                raise SessionError(blocked, 409)
        root = Path(root)
        if (root / "manifest.json").exists():
            raise SessionError("session already exists", 409)
        for sub in ("cache", "calib", "outputs"):
            (root / sub).mkdir(parents=True, exist_ok=True)
        manifest = {
            "schema": 1,
            "id": session_id or uuid.uuid4().hex[:12],
            "name": name,
            "party_id": party_id,
            "created_at": _now(),
            "version": 0,
            "members": {},
            "subs": {},
            "reference": None,
            "integration": IntegrationParams.from_dict(integration).to_dict(),
            "stretch": StretchParams.from_dict(stretch).to_dict(),
            "live": asdict(LiveParams.from_dict(live)),
            "host_mode": host_mode,
            "calibration": {},
            "last_integration": None,
            "events": [],
        }
        (root / "manifest.json").write_text(json.dumps(manifest, indent=2))
        return cls(root)

    @contextmanager
    def _locked(self):
        with _file_lock(self.root / ".lock"):
            self.m = read_json_retry(self.root / "manifest.json")
            yield
            self._save()

    def _save(self) -> None:
        tmp = self.root / "manifest.json.tmp"
        tmp.write_text(json.dumps(self.m, indent=2, default=float))
        atomic_replace(tmp, self.root / "manifest.json")

    # ------------------------------------------------------------ rig identity (plan F2) and event order (plan F6)
    def rig_key(self, member_id: str, rig: str | None, rig_id: int | None) -> str:
        """The engine rig key (calib/<member>/<key>/, sub["rig"]) for a light or calibration frame.

        Without a database rig id: the phone's free-string ``rig`` as before ("asiair", "default"...). With one, the
        same key every time for that member + rig in this stack, so a rig's calibration always meets its lights:
        ``rig<id>``, except in a stack where this member already used the free-string key before rig ids arrived
        (a stack that was live at the deploy keeps its existing calibration). Kept in manifest ``rig_keys``."""
        rig = (rig or "default").strip() or "default"
        if not rig_id:
            return rig
        member_id, rid = str(member_id), str(int(rig_id))
        known = ((self.m.get("rig_keys") or {}).get(member_id) or {}).get(rid)
        if known:
            return known
        with self._locked():
            keys = self.m.setdefault("rig_keys", {}).setdefault(member_id, {})
            if rid not in keys:
                legacy = rig not in ("default", "") and rig not in keys.values() and (
                    rig in ((self.m.get("calibration") or {}).get(member_id) or {})
                    or any(str(x.get("member")) == member_id and x.get("rig") == rig
                           and not (x.get("rig_profile") or {}).get("rig_id") for x in self.m["subs"].values()))
                keys[rid] = rig if legacy else f"rig{rid}"
            return keys[rid]

    def next_event_seq(self) -> int:
        """Strictly increasing per stack, across processes and restarts. Kept in its own small file with its own
        lock (``event_seq``), never the manifest lock: events are sent from inside manifest-locked sections, and a
        second flock on the manifest lock from the same process would deadlock."""
        path = self.root / "event_seq"
        with _file_lock(self.root / ".seq.lock"):
            try:
                cur = int(path.read_text().strip() or 0)
            except (OSError, ValueError):
                cur = 0
            tmp = self.root / "event_seq.tmp"
            tmp.write_text(str(cur + 1))
            _replace(tmp, path)
            return cur + 1

    def event_seq(self) -> int:
        try:
            return int((self.root / "event_seq").read_text().strip() or 0)
        except (OSError, ValueError):
            return 0

    def _event(self, kind: str, **data) -> None:
        self.m["events"].append({"at": _now(), "kind": kind, **data})
        self.m["events"] = self.m["events"][-500:]

    # ------------------------------------------------------------ members
    def _path_id(self, value: str, label: str) -> str:
        """A member or rig id safe to use as one path segment. ``../`` and ``..`` do not pass."""
        text = str(value or "")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", text) or text in {".", ".."}:
            raise SessionError(f"{label} must be letters, digits, dot, dash or underscore", 422)
        return text

    def _calib_dir(self, member_id: str, rig: str) -> Path:
        """``calib/<member>/<rig>`` after the ids are checked, and only if it stays inside this session.

        The check is against the session root, not against ``calib`` after it has been resolved.
        A ``calib`` symlink that points outside the session would otherwise look contained.
        """
        member_id = self._path_id(member_id, "member")
        rig = self._path_id(rig, "rig")
        session = self.root.resolve()
        root = (session / "calib").resolve()
        folder = (root / member_id / rig).resolve()
        if folder != session and session not in folder.parents:
            raise SessionError("calibration path escapes the session", 422)
        if folder != root and root not in folder.parents:
            raise SessionError("calibration path escapes the session", 422)
        return folder

    def join(self, member_id: str, display_name: str | None = None, host: bool = False, rig: dict | None = None) -> dict:
        """``rig``: snapshot of the member's chosen Profile rig (rigs.snapshot), used for their subs and Sky frame."""
        member_id = self._path_id(member_id, "member")
        with self._locked():
            mem = self.m["members"].get(member_id)
            if mem is None:
                mem = {
                    "id": member_id,
                    "name": display_name or member_id,
                    "host": bool(host),
                    "status": ACTIVE,
                    "joined_at": _now(),
                    "left_at": None,
                    "subs_on_leave": None,
                }
                if rig:
                    mem["rig"] = rig
                self.m["members"][member_id] = mem
                self._event("join", member=member_id)
            else:
                mem["status"] = ACTIVE
                mem["left_at"] = None
                if display_name:
                    mem["name"] = display_name
                if rig:
                    mem["rig"] = rig
                self._event("rejoin", member=member_id)
            return dict(mem)

    def leave(self, member_id: str, remove_subs: bool = False) -> dict:
        """Member leaves. Default: their subs stay in the stack. Opt-out pulls them out."""
        member_id = str(member_id)
        with self._locked():
            mem = self.m["members"].get(member_id)
            if mem is None:
                raise SessionError("not a member of this stack", 404)
            mem["status"] = LEFT
            mem["left_at"] = _now()
            mem["subs_on_leave"] = WITHDRAWN if remove_subs else KEEP
            removed = []
            if remove_subs:
                for sid, sub in self.m["subs"].items():
                    if sub["member"] == member_id and sub["status"] == "accepted":
                        sub["status"] = WITHDRAWN
                        sub["withdrawn_at"] = _now()
                        removed.append(sid)
                        cache = self._cache_path(sid)
                        if cache.exists():
                            cache.unlink()
                        self._raw_path(sid).unlink(missing_ok=True)
                if self.m["reference"] and self.m["reference"].get("sub") in removed:
                    # Keep the grid geometry (no pixels of theirs remain) but say so.
                    self.m["reference"]["owner_withdrawn"] = True
                    ref_npy = self.root / "reference_stats.npz"
                    if ref_npy.exists():
                        pass  # star positions only; no image data
            self._event("leave", member=member_id, subs=mem["subs_on_leave"], withdrawn=len(removed))
            needs_restack = bool(removed)
        result = {"member": dict(self.m["members"][member_id]), "withdrawn_subs": removed}
        if needs_restack:
            if self.accepted_ids() or party_accumulator_enabled():
                result["integration"] = self.integrate()
            else:
                self._clear_outputs()
                with self._locked():
                    self.m["last_integration"] = None
                    self.m["version"] += 1
        return result

    # ------------------------------------------------------------ calibration
    def set_calibration(self, member_id: str, rig: str = "default", bias=None, darks=None, flats=None,
                        dark_flats=None, bayer: bool = True) -> dict:
        from .master_library import find_masters, frame_meta, provenance, write_provenance, copy_master
        member_id = self._path_id(member_id, "member")
        rig = self._path_id(rig, "rig")
        if member_id not in self.m["members"]:
            raise SessionError("join the stack first", 403)
        self._refuse_if_cleared()
        folder = self._calib_dir(member_id, rig)
        folder.mkdir(parents=True, exist_ok=True)
        before = self.m["calibration"].get(member_id, {}).get(rig) or {}
        # QA P2-B: flat darks uploaded with this stack must match the flats like library ones (exposure within 0.5 %
        # or 0.5 ms, gain and offset equal, temp within 2 C unless the flats are <= 1 s). Mismatched ones are left
        # out with a visible reason; with none left, a saved master flat dark or the bias calibrates the flats.
        skipped_df = None
        if flats and dark_flats:
            dark_flats, skipped_df = _matching_flat_darks(list(dark_flats), flats[0])
        # Saved masters taken from an earlier stack (adopt_masters) stay until frames of that kind arrive here.
        reused = {k: v for k, v in (before.get("reused") or {}).items()
                  if not {"bias": bias, "dark": darks, "flat": flats, "darkflat": dark_flats}.get(k)
                  and (folder / f"master_{k}.fits").exists()}
        bias_master = load_master(folder / "master_bias.fits") if "bias" in reused else None
        library_prov = {}
        if flats and not dark_flats and "darkflat" not in reused:
            # Flats with no flat darks in this stack: this member's saved master flat dark that matches the FLATS
            # (exposure, gain, offset, temperature; master_library.match) from an earlier stack.
            try:
                flat_meta = frame_meta(fits.getheader(flats[0]))
                found, _why = find_masters(self.root.parent, member_id, flat_meta, ["darkflat"], exclude_stack=self.root.name)
            except Exception:
                found = {}
            f = found.get("darkflat")
            if f and copy_master(Path(f["folder"]) / "master_darkflat.fits", folder / "master_darkflat.fits"):
                meta = f.get("meta") or {}
                reused["darkflat"] = {"stack": f["stack"], "frames": f.get("frames"), "temp": meta.get("temp"),
                                      "exptime": meta.get("exptime"), "at": _now(),
                                      "note": f"saved master flat dark ({f.get('frames') or '?'} frames, "
                                              f"{meta.get('exptime') or 0:g}s) from an earlier stack"}
                library_prov["darkflat"] = {"meta": meta, "frames": f.get("frames")}
        darkflat_master = load_master(folder / "master_darkflat.fits") if "darkflat" in reused else None
        dark_master, dark_master_exp = None, 0.0
        if flats and not darks and "dark" in reused:  # a library master dark at the flats' exposure (P3-E)
            dark_master_exp = float((reused["dark"] or {}).get("exptime") or before.get("dark_exptime") or 0)
            dark_master = load_master(folder / "master_dark.fits") if dark_master_exp else None
        dark_for_flats = False  # QA 482b5e5 P3-H: the master dark only replaces flat darks at the flats' gain/offset
        if flats and darks:
            try:
                dark_for_flats = _dark_fits_flats(frame_meta(fits.getheader(darks[0])), flats[0])
            except Exception:
                dark_for_flats = False
        elif flats and dark_master is not None:
            dark_for_flats = _dark_fits_flats((provenance(folder).get("dark") or {}).get("meta"), flats[0])
        cal = CalibrationSet.build(bias=bias, darks=darks, flats=flats, dark_flats=dark_flats, bayer=bayer,
                                   bias_master=bias_master, darkflat_master=darkflat_master,
                                   dark_master=dark_master, dark_master_exptime=dark_master_exp,
                                   dark_for_flats=dark_for_flats)
        if bias and cal.bias is not None:
            save_master(folder / "master_bias.fits", cal.bias, "Bias")
        if cal.dark is not None:
            save_master(folder / "master_dark.fits", cal.dark, "Dark", cal.dark_exptime)
        if cal.flat is not None:
            save_master(folder / "master_flat.fits", cal.flat, "Flat")
        if dark_flats and cal.darkflat is not None:
            save_master(folder / "master_darkflat.fits", cal.darkflat, "DarkFlat")
        old_prov = provenance(folder)
        write_provenance(folder, {"bias": bias, "dark": darks, "flat": flats, "darkflat": dark_flats},
                         keep={**{k: old_prov[k] for k in reused if k in old_prov}, **library_prov})
        desc = cal.describe()
        if skipped_df:
            desc["notes"].append(skipped_df["note"])
            desc["skipped"] = {"darkflat": skipped_df}
        dark_exptime = cal.dark_exptime
        for k, r in reused.items():
            desc[k] = True
            desc["notes"].append(r.get("note") or f"saved master {k}")
            if k == "dark" and cal.dark is None:
                dark_exptime = float(before.get("dark_exptime") or 0)
        desc["dark_exptime"] = dark_exptime
        with self._locked():
            gen = int((self.m["calibration"].get(member_id, {}).get(rig) or {}).get("generation") or 0) + 1
            self.m["calibration"].setdefault(member_id, {})[rig] = {
                **desc, "dark_exptime": dark_exptime, "bayer": bayer, "updated_at": _now(),
                **({"reused": reused} if reused else {}),
                "generation": gen}  # bumps on every master rebuild: recalibrate() redoes lights built on older masters
            if skipped_df:
                self._event("calibration_skipped", member=member_id, rig=rig, frame_kind="darkflat",
                            count=skipped_df["count"], reason=skipped_df["reason"])
        self._drop_synthetic_if_real(member_id, rig)
        return self.m["calibration"][member_id][rig]

    def adopt_masters(self, member_id: str, rig: str, found: dict) -> dict:
        """QA 263bb4b P2-2a: take matching masters from this member's earlier stack (master_library.find_masters).
        Kinds that already have frames in this stack are left alone. Returns kind -> where it came from."""
        from .master_library import copy_master, provenance, write_provenance
        member_id = self._path_id(member_id, "member")
        rig = self._path_id(rig, "rig")
        if member_id not in self.m["members"]:
            raise SessionError("join the stack first", 403)
        folder = self._calib_dir(member_id, rig)
        folder.mkdir(parents=True, exist_ok=True)
        taken = {}
        for kind, f in found.items():
            raw = folder / "raw" / kind
            if raw.exists() and any(raw.glob("*.fits")):
                continue
            if copy_master(Path(f["folder"]) / f"master_{kind}.fits", folder / f"master_{kind}.fits"):
                meta = f.get("meta") or {}
                bits = [f"{f.get('frames')} frames" if f.get("frames") else None,
                        f"{meta['temp']:g} C" if meta.get("temp") is not None else None,
                        f"{meta['exptime']:g}s" if kind == "dark" and meta.get("exptime") else None]
                taken[kind] = {"stack": f["stack"], "frames": f.get("frames"), "temp": meta.get("temp"),
                               "exptime": meta.get("exptime") if kind == "dark" else None,
                               "filter": meta.get("filter") if kind == "flat" else None, "at": _now(),
                               "note": f"saved master {kind} ({', '.join(b for b in bits if b)}) from an earlier stack"}
        if not taken:
            return {}
        old_prov = provenance(folder)
        write_provenance(folder, {}, keep={**old_prov, **{k: {"meta": found[k].get("meta"), "frames": found[k].get("frames")}
                                                          for k in taken}})
        with self._locked():
            info = dict(self.m["calibration"].get(member_id, {}).get(rig) or {})
            reused = {**(info.get("reused") or {}), **taken}
            notes = [n for n in (info.get("notes") or []) if not any(n.startswith(f"saved master {k}") for k in taken)]
            info.update({k: True for k in taken})
            for k in ("bias", "dark", "flat", "darkflat"):
                info.setdefault(k, (folder / f"master_{k}.fits").exists())
            if "dark" in taken:
                info["dark_exptime"] = float(taken["dark"]["exptime"] or 0)
            info.update({"notes": notes + [t["note"] for t in taken.values()], "reused": reused, "bayer": info.get("bayer", True),
                         "hot_pixels": info.get("hot_pixels", 0), "updated_at": _now(),
                         "generation": int(info.get("generation") or 0) + 1})
            info.setdefault("dark_exptime", 0.0)
            self.m["calibration"].setdefault(member_id, {})[rig] = info
        self._drop_synthetic_if_real(member_id, rig)
        return taken

    def _drop_synthetic_if_real(self, member_id: str, rig: str) -> None:
        """Real masters replace synthetic ones. Leftover master_synth_* files must not be applied later.

        The folder is resolved and checked before anything is unlinked, so a crafted id cannot
        delete a file outside this session's calib directory.
        """
        folder = self._calib_dir(member_id, rig)
        member_id = self._path_id(member_id, "member")
        rig = self._path_id(rig, "rig")
        info = ((self.m.get("calibration") or {}).get(member_id) or {}).get(rig)
        if not has_real_calibration(folder, info):
            return
        if folder.is_dir():
            for path in folder.glob("master_synth_*"):
                path.unlink(missing_ok=True)
            for path in folder.glob(".master_synth_*"):
                path.unlink(missing_ok=True)
        with self._locked():
            slot = ((self.m.get("autocal") or {}).get(member_id) or {}).get(rig)
            if isinstance(slot, dict):
                slot["synthetic"] = {"bias": False, "flat": False, "hot_pixels": 0, "warning": None, "flat_mode": None}
                slot["notes"] = [n for n in (slot.get("notes") or []) if "synthetic" not in n.lower()]
                slot["notes"].append("real calibration replaced the synthetic masters")
            for rec in self.m["subs"].values():
                if str(rec.get("member")) == member_id and rec.get("rig") == rig:
                    rec.pop("synthetic_cal", None)
                    rec.pop("autocal_at", None)

    def set_autocal(self, member_id: str, rig: str = "default", enabled: bool | None = None) -> dict:
        """Per member, per rig. ``enabled`` None is auto (on when this rig has no real calibration).

        On does not override a real bias, dark, flat, or flat dark: those always win, and synthetic
        files are not applied. Off never applies them."""
        member_id = self._path_id(member_id, "member")
        rig = self._path_id(rig, "rig")
        if member_id not in self.m["members"]:
            raise SessionError("join the stack first", 403)
        if enabled is not None and not isinstance(enabled, bool):
            raise SessionError("enabled must be true, false, or null", 422)
        with self._locked():
            slot = dict(((self.m.get("autocal") or {}).get(member_id) or {}).get(rig) or {})
            slot["enabled"] = enabled
            slot["updated_at"] = _now()
            self.m.setdefault("autocal", {}).setdefault(member_id, {})[rig] = slot
            self._event("autocal", member=member_id, rig=rig, enabled=enabled)
        return self.autocal_rig(member_id, rig)

    def autocal_rig(self, member_id: str, rig: str) -> dict:
        report = rig_report(self.m, str(member_id), rig, self.root)
        if self._has_picks(str(member_id), rig):
            report["active"] = False
        return report

    def _split_cal_kinds(self, member_id: str, rig: str, cal: CalibrationSet) -> tuple[set, set, int | None]:
        """Real master kinds versus synthetic kinds loaded into ``cal``. Synthetic never counts as real."""
        folder = self._calib_dir(str(member_id), rig)
        member_id = str(member_id)
        info = ((self.m.get("calibration") or {}).get(member_id) or {}).get(rig) or {}
        real = {k for k in ("bias", "dark", "flat") if info.get(k) or (folder / f"master_{k}.fits").is_file()}
        active = rig_report(self.m, member_id, rig, self.root)["active"]
        synth: set[str] = set()
        if active:
            if cal.bias is not None and "bias" not in real:
                synth.add("bias")
            if cal.flat is not None and "flat" not in real:
                synth.add("flat")
            if cal.hot_pixels is not None and not info.get("dark") and not (folder / "master_dark.fits").is_file():
                synth.add("hot")
        gen = (((self.m.get("autocal") or {}).get(member_id) or {}).get(rig) or {}).get("generation")
        return real, synth, gen

    def _load_synthetic(self, cal: CalibrationSet, member_id: str, rig: str) -> None:
        """Fill gaps with master_synth_* when this rig's toggle is active. Real masters already on ``cal`` stay."""
        folder = self._calib_dir(str(member_id), rig)
        if not rig_report(self.m, str(member_id), rig, self.root)["active"]:
            return
        bias = folder / "master_synth_bias.fits"
        if cal.bias is None and bias.is_file():
            cal.bias = load_master(bias)
            cal.notes.append("synthetic pedestal (not a real bias)")
        hot = folder / "master_synth_hot.fits"
        if cal.hot_pixels is None and hot.is_file():
            cal.hot_pixels = np.asarray(load_master(hot) > 0.5)
            cal.notes.append("synthetic hot/cold map (not a real dark)")
        flat = folder / "master_synth_flat.fits"
        if cal.flat is None and flat.is_file():
            cal.flat = load_master(flat)
            cal.notes.append("synthetic flat (not a real flat)")

    def _autocal_frames(self, member_id: str, rig: str):
        """Kept raw lights for this rig, oldest first, read as strip-capable frames (not one big cube)."""
        from .calibration import _lazy
        member_id = str(member_id)
        rows = []
        cfa = True
        for sid, rec in self.m["subs"].items():
            if str(rec.get("member")) != member_id or rec.get("rig") != rig or rec.get("status") != "accepted":
                continue
            path = self._raw_path(sid)
            if not path.is_file():
                continue
            rows.append((str(rec.get("received_at") or ""), path, bool((rec.get("header") or {}).get("bayerpat"))))
        rows.sort()
        frames = []
        for _t, path, bayer in rows:
            cfa = bayer
            lazy, _exp = _lazy(path)
            if lazy is not None:
                frames.append(lazy)
                continue
            data, _, info = load_fits(path)
            if data.ndim == 2:
                frames.append(data)
                cfa = bool(info.bayerpat)
        return frames, cfa

    def _store_autocal(self, member_id: str, rig: str, synth: dict, notes: list[str], extra: dict | None = None) -> None:
        member_id = str(member_id)
        with self._locked():
            slot = dict(((self.m.get("autocal") or {}).get(member_id) or {}).get(rig) or {})
            slot["synthetic"] = synth
            slot["notes"] = list(notes)
            slot["generation"] = int(slot.get("generation") or 0) + 1
            slot["updated_at"] = _now()
            if extra:
                slot.update(extra)
            self.m.setdefault("autocal", {}).setdefault(member_id, {})[rig] = slot
            self._event("autocal_build", member=member_id, rig=rig, hot_pixels=synth.get("hot_pixels"),
                        bias=synth.get("bias"), warning=synth.get("warning"))

    def build_autocal(self, member_id: str, rig: str = "default", frames=None, cfa: bool | None = None) -> dict:
        """Write master_synth_bias, master_synth_flat, and (when dithering) master_synth_hot.

        Real calibration wins: this returns without writing when the toggle is off or a real master exists.
        Not dithering: no hot-pixel map (single-frame cosmetic correction only) and a vignetting-only flat,
        with warning ``not_dithering``. The FITS OFFSET header is not read. Amp glow is not removed."""
        folder = self._calib_dir(str(member_id), rig)
        member_id = str(member_id)
        if member_id not in self.m["members"]:
            raise SessionError("join the stack first", 403)
        report = self.autocal_rig(member_id, rig)
        if not report["active"]:
            return report
        if frames is None:
            frames, detected = self._autocal_frames(member_id, rig)
            if cfa is None:
                cfa = detected
        if cfa is None:
            cfa = True
        status = report["dither"]["status"]
        if not frames or len(frames) < 4:
            for name in ("master_synth_bias.fits", "master_synth_hot.fits", "master_synth_flat.fits"):
                (folder / name).unlink(missing_ok=True)
            synth = {"bias": False, "flat": False, "hot_pixels": 0, "warning": None, "flat_mode": None}
            self._store_autocal(member_id, rig, synth, ["not enough lights for synthetic calibration"])
            return self.autocal_rig(member_id, rig)
        dithering = status == "dithering"
        pedestal = calibration_pedestal(frames, cfa=cfa)
        folder.mkdir(parents=True, exist_ok=True)
        shape = tuple(frames[0].shape)
        save_master(folder / "master_synth_bias.fits", np.full(shape, np.float32(pedestal), np.float32), "Synthetic pedestal")
        n_hot = 0
        if dithering:
            mask = persistence_mask(frames, cfa=cfa)
            save_master(folder / "master_synth_hot.fits", mask.astype(np.float32), "Synthetic hot")
            n_hot = int(mask.sum())
        else:
            (folder / "master_synth_hot.fits").unlink(missing_ok=True)
        flat = superflat(frames, pedestal, cfa=cfa, keep_dust=dithering)
        save_master(folder / "master_synth_flat.fits", flat, "Synthetic flat")
        warning = None if dithering else "not_dithering"
        flat_mode = "vignetting_and_dust" if dithering else "vignetting_only"
        synth = {"bias": True, "flat": True, "hot_pixels": n_hot, "warning": warning, "flat_mode": flat_mode}
        notes = [
            f"synthetic pedestal {pedestal:.1f} ADU from the low percentile of star-masked pixels, not the FITS OFFSET header",
            (f"synthetic hot/cold map: {n_hot} pixels fixed in sensor coordinates across dithered frames"
             if dithering else
             "not dithering: no hot-pixel map; single-frame cosmetic correction only"),
            ("synthetic flat: vignetting and dust, gradient removed per frame" if dithering else
             "synthetic flat: vignetting only (not dithering, so dust donuts are not trusted)"),
            "amp glow cannot be removed without real darks",
        ]
        self._store_autocal(member_id, rig, synth, notes, extra={
            "pedestal_adu": round(float(pedestal), 2), "built_frames": len(frames)})
        return self.autocal_rig(member_id, rig)

    def _autocal_frame_count(self, member_id: str, rig: str) -> int:
        member_id = str(member_id)
        return sum(1 for sid, rec in self.m["subs"].items()
                   if str(rec.get("member")) == member_id and rec.get("rig") == rig
                   and rec.get("status") == "accepted" and self._raw_path(sid).is_file())

    def _snapshot_before_autocal(self, member_id: str, rig: str) -> None:
        """Copy the current preview once, so the app can show before and after synthetic calibration."""
        src = self.root / "outputs" / "preview.png"
        dst = self.root / "outputs" / "before_autocal.png"
        if not src.is_file() or dst.is_file():
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        with self._locked():
            self.m["before_autocal"] = {"version": self.m.get("version"), "member": str(member_id), "rig": rig,
                                        "at": _now(), "kinds": ["synthetic"]}

    def _maybe_build_autocal(self, member_id: str, rig: str) -> bool:
        """Build or refresh synthetic calibration on the live schedule. False when it is not due."""
        member_id = str(member_id)
        if not self.autocal_rig(member_id, rig)["active"]:
            return False
        n = self._autocal_frame_count(member_id, rig)
        every = max(1, LiveParams.from_dict(self.m.get("live")).full_restack_every)
        slot = (((self.m.get("autocal") or {}).get(member_id) or {}).get(rig) or {})
        if not autocal_due(n, every, slot.get("built_frames")):
            return False
        self._snapshot_before_autocal(member_id, rig)
        self.build_autocal(member_id, rig)
        return True

    def _load_calibration(self, member_id: str, rig: str, light_meta: dict | None = None) -> CalibrationSet:
        """This member/rig's masters as read-only float32 memory maps (shared page cache, not 3 x 104 MB of private
        memory per light; the hot pixel map is cached next to them).

        Flats but no bias and no dark (e.g. lights + flats + flat darks): the lights still hold the sensor offset,
        and dividing that by the flat skews flat correction. ``light_meta`` (master_library.frame_meta of the light)
        picks what removes it, in this order (docs/calibration_offset.md): a master bias from this member's library
        that matches the light; this rig's master flat dark when it matches the light's camera/gain/offset; else a
        pedestal fitted per light from the flat's vignetting (estimate_pedestal)."""
        rig = self._path_id((rig or "default").strip() or "default", "rig")
        folder = self._calib_dir(str(member_id), rig)
        info = (self.m.get("calibration") or {}).get(str(member_id), {}).get(rig)
        cal = CalibrationSet()
        if not info:
            # No real masters. Synthetic pedestal / hot map / flat still apply when the toggle is on.
            self._load_synthetic(cal, member_id, rig)
            return cal
        bias_path = folder / "master_bias.fits"
        if bias_path.exists():
            cal.bias = load_master(bias_path)
        if (folder / "master_dark.fits").exists():
            cal.dark = load_master(folder / "master_dark.fits")
            cal.dark_exptime = float(info.get("dark_exptime", 0))
            cal.hot_pixels = load_hot_pixels(folder / "master_dark.fits", bias_path if cal.bias is not None else None,
                                             cal.dark, cal.bias)
        if (folder / "master_flat.fits").exists():
            cal.flat = load_master(folder / "master_flat.fits")
        self._load_synthetic(cal, member_id, rig)
        if cal.needs_offset:
            self._choose_offset(cal, member_id, folder, light_meta)
        return cal

    def _calibration_for_light(self, member, rig, path, profile, header=None):
        from ..manual_calibration import apply_selections, metadata, root_for_profile
        from .master_library import frame_meta

        root = root_for_profile(member, profile)
        if root and any(root.glob("*.fits")):
            cal = CalibrationSet(manual=True)
            _, applied, warnings = apply_selections(
                cal, root, metadata(header if header is not None else fits.getheader(path)))
            return cal, applied, set(), None, warnings
        light = frame_meta(header) if header is not None else _light_meta(path)
        cal = self._load_calibration(member, rig, light)
        return cal, *self._split_cal_kinds(member, rig, cal), []

    def _has_picks(self, member, rig):
        from ..manual_calibration import root_for_profile
        profile = next((r.get("rig_profile") for r in reversed(self.m["subs"].values())
                        if r.get("member") == member and r.get("rig") == rig),
                       (self.m["members"].get(member) or {}).get("rig"))
        root = root_for_profile(member, profile)
        return bool(root and any(root.glob("*.fits")))

    def _choose_offset(self, cal: CalibrationSet, member_id: str, folder: Path, light_meta: dict | None) -> None:
        from .master_library import match, provenance
        shape = tuple(cal.flat.shape)
        if light_meta:
            lib = library_bias_for(self.root.parent, member_id, light_meta)
            if lib is not None:
                try:
                    frame = load_master(lib["path"])
                    if tuple(frame.shape) == shape:
                        cal.offset_frame, cal.offset_source = frame, f"library master bias ({lib['stack']})"
                        return
                except Exception:
                    pass
            df = folder / "master_darkflat.fits"
            if df.exists():
                meta = (provenance(folder).get("darkflat") or {}).get("meta") or {}
                # A flat dark is a bias plus a few ms-s of dark current: it holds the light's offset when it was
                # taken at the light's camera, gain, offset, binning and size (bias rule; temperature within 2 C).
                if meta and match("bias", meta, light_meta) is None:
                    try:
                        frame = load_master(df)
                        if tuple(frame.shape) == shape:
                            cal.offset_frame, cal.offset_source = frame, "master flat dark (same gain and offset)"
                            return
                    except Exception:
                        pass
        cal.fit_pedestal = True

    # ------------------------------------------------------------ subs
    def accepted_ids(self, channel: str | None = None, include_excluded: bool = False) -> list[str]:
        """Accepted subs in the GROUP master: a member the host left out (exclude_members, SPEC 3.3) is not in it,
        unless ``include_excluded`` (their own master, points and Download all still count them)."""
        out = set(self.m.get("exclude_members") or []) if not include_excluded else set()
        return [sid for sid, s in self.m["subs"].items()
                if s["status"] == "accepted" and s["member"] not in out and (channel is None or self._channel(s) == channel)]

    @staticmethod
    def _channel(rec: dict) -> str:
        """Channel of a sub record (manifests from before per-filter masters have none)."""
        ch = rec.get("channel")
        if ch:
            return ch
        if rec.get("mono"):
            return classify_sub((rec.get("header") or {}).get("filter_name"), is_cfa=False)
        return COLOR

    def channels_with_data(self) -> list[str]:
        present = {self._channel(s) for s in self.m["subs"].values() if s["status"] == "accepted"}
        return [c for c in CHANNELS + (OTHER,) if c in present]

    def primary_channel(self) -> str | None:
        """Channel shown as 'the master': color if any OSC subs, else the first mono channel with data."""
        if party_accumulator_enabled():
            return next((ch for ch in CHANNELS + (OTHER,) if self.accepted_ids(ch)), None)
        chans = self.channels_with_data()
        return chans[0] if chans else None

    def _target_decision(self, info, header, filename: str | None) -> dict | None:
        """Reject a light aimed at a different object. No guard on the stack means no check."""
        guard = self.m.get("target_guard")
        if not isinstance(guard, dict):
            return None
        from ..pipeline.target_match import classify_frame

        ra, dec = info.ra, info.dec
        if ra is None or dec is None:
            try:
                ra, dec = float(header["CRVAL1"]), float(header["CRVAL2"])
            except (KeyError, TypeError, ValueError):
                ra = dec = None
        return classify_frame(guard, ra, dec, getattr(info, "object_name", None), filename)

    def add_sub(self, member_id: str, path: str | Path, rig: str = "default", filename: str | None = None,
                integrate_now: bool | None = None, rig_profile: dict | None = None, upload_id: str | None = None,
                content_sha: str | None = None, frame_type: str | None = None,
                quality_override: bool = False) -> dict:
        member_id = self._path_id(str(member_id), "member")
        rig = self._path_id((rig or "default").strip() or "default", "rig")
        path = Path(path)
        mem = self.m["members"].get(member_id)
        if mem is None:
            raise SessionError("join the stack first", 403)
        if mem["status"] != ACTIVE:
            raise SessionError("you left this party; rejoin to add subs", 409)
        self._refuse_if_cleared()
        digest = _named_sha(content_sha) or _sha256(path)
        for sid, s in self.m["subs"].items():
            if s["sha256"] == digest:
                return {**s, "duplicate": True}
        sid = uuid.uuid4().hex[:12]
        rec = {
            "id": sid, "member": member_id, "rig": rig, "filename": filename or path.name, "sha256": digest,
            "received_at": _now(), "status": "failed", "reason": None, "header": None, "quality": None,
            "transform": None, "normalization": None, "weight": 0.0, "rejected_pixel_fraction": None,
            "calibrated": [], "channel": None,
            "rig_profile": rig_profile or mem.get("rig"),  # Profile rig snapshot: name, camera, scale, FOV
            "upload_id": (upload_id or "")[:128] or None,  # the phone's id for this upload: a retry is matched by it too
        }
        t0 = time.time()
        t_ingest0 = t0
        t_align0 = None
        ingest_ms = align_ms = 0.0
        try:
            data, header, info = load_fits(path)
            # A recovered light can omit IMAGETYP. The type comes in as metadata so the
            # file itself is never rewritten, and its sha stays the sha of the original bytes.
            if frame_type and _header_omits_frame_type(header):
                kind = str(frame_type).strip().lower()
                if kind:
                    info = replace(info, imagetyp=kind)
            rec["header"] = info.to_dict()
            if info.imagetyp != "light":
                rec["status"], rec["reason"] = "rejected", f"{info.imagetyp} frame, not a light (upload it as calibration)"
                return self._store_sub(rec)
            # A different target or a mosaic panel is not calibrated or stacked.
            # A light with no pointing is calibrated and stacked, and keeps a warning.
            decision = self._target_decision(info, header, filename or path.name)
            coordinate_warning = None
            if decision is not None and decision["action"] != "accept":
                rec["status"] = "rejected" if decision["action"] == "reject" else "flagged"
                rec["reason"] = decision["reason"]
                rec["flags"] = list(decision.get("flags") or [])
                rec["target_check"] = {"action": decision["action"], "separation_deg": decision.get("separation_deg")}
                return self._store_sub(rec)
            if decision is not None and decision.get("warning"):
                coordinate_warning = str(decision["warning"])
                rec["target_check"] = {"action": "warn", "warning": coordinate_warning, "separation_deg": None}
            cal, real_kinds, synth_kinds, autocal_gen, warnings = self._calibration_for_light(
                member_id, rig, path, rec["rig_profile"], header=header)
            if warnings:
                rec["calibration_warnings"] = warnings
            is_cfa = data.ndim == 2 and bool(info.bayerpat)
            channel = classify_sub(info.filter_name, is_cfa=is_cfa, is_rgb=data.ndim == 3)
            rec["channel"] = channel
            hot = cal.hot_pixels is not None and bool(np.any(cal.hot_pixels))
            if data.ndim == 2 and (not cal.empty or hot):
                data = cal.apply(data, info.exptime, bayer=is_cfa, inplace=True)
                # Real masters only. Synthetic pedestal / hot map / flat are recorded separately so a
                # master_synth_* file is never reported as an uploaded bias, dark, or flat.
                rec["calibrated"] = sorted(real_kinds)
                if synth_kinds:
                    rec["synthetic_cal"] = sorted(synth_kinds)
                    rec["autocal_at"] = autocal_gen
                if real_kinds:
                    rec["masters_at"] = (self.m["calibration"].get(member_id, {}).get(rig) or {}).get("generation")
                    if FULL_CAL <= real_kinds:
                        rec["full_on_arrival"] = True  # had no kept raw before step 12: never redone on a later rebuild
                if cal.last_offset:
                    rec["offset"] = cal.last_offset
            if data.ndim == 2 and not cal.manual and LiveParams.from_dict(self.m["live"]).cosmetic:
                data, fixed = cosmetic_correct(data, cfa=is_cfa, inplace=True)
                rec["cosmetic_pixels"] = fixed
            rec["psf"] = _measure_psf(data, is_cfa, info)  # leaderboard stars (plan F5 / step 8); None if it fails
            if is_cfa:
                rgb = debayer(data, info.bayerpat)
            elif data.ndim == 2:
                rgb = np.repeat(data[..., None], 3, axis=2)
                rec["mono"] = True
            else:
                rgb = data.astype(np.float32)
            rgb = _bin(rgb, int(self.m["live"].get("bin_factor", 1)))
            rec["sky"] = measure_sky_background(rgb, info.exptime)
            lum = luminance(rgb)
            stars = detect_stars(lum)
            q = assess(stars)
            rec["quality"] = q.to_dict()
            hfr = measure_hfr(lum, stars)
            if hfr is not None:
                rec["quality"]["hfr_px"] = round(float(hfr), 3)
            few_stars = q.status != "accepted" and "few_stars" in q.flags
            live = LiveParams.from_dict(self.m["live"])
            if q.status != "accepted" and not (few_stars and live.phase_fallback):
                rec["status"], rec["reason"] = "rejected", q.reason
                return self._store_sub(rec)
            if few_stars:
                rec["flags"] = ["low_stars"]
            gate_cfg = GateConfig.from_live(live)
            if gate_cfg.enabled and not quality_override:
                baseline = rig_baseline(self.m["subs"], member_id, rig, window=gate_cfg.baseline_window,
                                        channel=channel)
                decision = evaluate_gate(lum, stars, baseline=baseline, config=gate_cfg, hfr_px=hfr)
                rec["quality"]["gate"] = decision.to_dict()
                if decision.code:
                    rec["quality"].setdefault("flags", [])
                    if decision.code not in rec["quality"]["flags"]:
                        rec["quality"]["flags"].append(decision.code)
                if not decision.accept:
                    rec["reject_code"] = decision.code
                    rec["status"], rec["reason"] = "rejected", decision.reason
                    rec["raw"] = "kept"
                    self._keep_raw(sid, path)
                    return self._store_sub(rec)
                if decision.flag:
                    rec.setdefault("flags", [])
                    if decision.code not in rec["flags"]:
                        rec["flags"].append(decision.code)
                    rec.setdefault("warnings", [])
                    if decision.reason and decision.reason not in rec["warnings"]:
                        rec["warnings"].append(decision.reason)
            elif quality_override:
                rec["quality_override"] = True
            ingest_ms = (time.time() - t_ingest0) * 1000.0
            t_align0 = time.time()
            ref = self.m["reference"]
            if ref is None:
                transform = Transform.identity()
                transform.inliers = len(stars)
                aligned = rgb
                loc, scale = robust_stats(rgb)
                ref = {
                    "sub": sid, "member": member_id, "shape": list(rgb.shape[:2]),
                    "stars": np.column_stack([stars.x, stars.y, stars.flux]).tolist(),
                    "loc": loc.tolist(), "scale": scale.tolist(), "noise": float(stars.noise),
                    "fwhm": q.fwhm, "set_at": _now(), "channel": channel,
                }
                star_ratio = 1.0
                write_npy_atomic(self.root / "reference_lum.npy", lum)
            else:
                ref_xy = np.asarray(ref["stars"]).reshape(-1, 3)[:, :2]
                transform = None
                why = None
                if len(stars) >= 8 and len(ref_xy) >= 8:
                    try:
                        transform = find_transform(stars.xy(), ref_xy)
                    except AlignmentError as exc:
                        why = str(exc)
                else:
                    why = "too few stars for pattern matching"
                sparse = len(stars) < 8 or len(ref_xy) < 8
                # Phase correlation is only a fallback for star-poor frames; a frame with
                # plenty of stars that does not pattern-match is a different field.
                if transform is None and sparse and live.phase_fallback and list(lum.shape) == list(ref["shape"]):
                    try:
                        transform = phase_correlate(lum, np.load(self.root / "reference_lum.npy"))
                        rec.setdefault("flags", []).append("phase_aligned")
                    except (AlignmentError, OSError) as exc:
                        why = f"{why}; phase correlation: {exc}"
                if transform is None:
                    rec["status"], rec["reason"] = "rejected", f"could not align: {why}"
                    return self._store_sub(rec)
                aligned = warp(rgb, transform, tuple(ref["shape"]))
                covered = float(np.isfinite(aligned[..., 0]).mean())
                rec["overlap"] = round(covered, 3)
                if covered < 0.2:
                    rec["status"], rec["reason"] = "rejected", f"only {covered:.0%} overlap with the shared field"
                    return self._store_sub(rec)
            # Normalize against the first sub of the same filter, never across filters
            # (an Ha sub scaled to an OSC sky would be meaningless).
            norm_ref = ref
            new_channel_ref = None
            if self.m["reference"] is not None:
                ref_channel = ref.get("channel") or self._channel(self.m["subs"].get(ref["sub"], {}))
                if channel != ref_channel:
                    norm_ref = (self.m.get("channel_refs") or {}).get(channel)
                    if norm_ref is None:
                        loc, scale = robust_stats(aligned)
                        try:
                            cst = detect_stars(luminance(aligned))
                            cstars = np.column_stack([cst.x, cst.y, cst.flux]).tolist()
                        except Exception:
                            cstars = []
                        new_channel_ref = norm_ref = {"sub": sid, "loc": loc.tolist(), "scale": scale.tolist(),
                                                      "stars": cstars, "set_at": _now()}
                        star_ratio = 1.0
                    else:
                        star_ratio = self._star_ratio(aligned, norm_ref)
                else:
                    star_ratio = self._star_ratio(aligned, ref)
            norm = compute_normalization(aligned, norm_ref["loc"], norm_ref["scale"], star_ratio=star_ratio,
                                         noise_px=stars.noise)
            # Noise per reference-pixel area (see docs): sigma * k * scale.
            sigma_eq = max(stars.noise * float(np.mean(norm.k)) * transform.scale, 1e-9)
            weight = 1.0 / sigma_eq**2
            params = IntegrationParams.from_dict(self.m["integration"])
            if params.weighting == "equal":
                weight = 1.0
            elif params.weighting == "exposure":
                weight = max(info.exptime, 1e-3)
            normalized = norm.apply(aligned) if params.normalize else aligned
            # no float32 copy of a float32 frame (313 MB at 26 MP); same bytes on disk
            write_npy_atomic(self.root / "cache" / f"{sid}.npy", normalized if normalized.dtype == np.float32 else normalized.astype(np.float32))
            self._write_small(sid, normalized)  # the Live view never re-reads the 313 MB frame
            rec.update(status="accepted", reason=None, transform=transform.to_dict(),
                       normalization=norm.to_dict(), weight=float(weight),
                       star_ratio=float(star_ratio) if np.isfinite(star_ratio) else None,  # NaN = unknown; keep JSON valid
                       noise_ref_units=float(sigma_eq))
            if coordinate_warning:
                rec["warnings"] = [coordinate_warning]
                rec["reason"] = coordinate_warning
            if self.m["reference"] is None:
                with self._locked():
                    self.m["reference"] = ref
                self.m["reference"] = ref
            if new_channel_ref is not None:
                with self._locked():  # lights are ingested in parallel: the first one stored wins
                    self.m.setdefault("channel_refs", {}).setdefault(channel, new_channel_ref)
        except CalibrationError as exc:
            rec["status"], rec["reason"] = "failed", f"calibration: {exc}"
            return self._store_sub(rec)
        except (OSError, ValueError) as exc:
            rec["status"], rec["reason"] = "failed", str(exc)
            return self._store_sub(rec)
        finally:
            if ingest_ms <= 0:
                ingest_ms = (time.time() - t_ingest0) * 1000.0
            align_ms = (time.time() - t_align0) * 1000.0 if t_align0 is not None else 0.0
            rec["process_s"] = round(time.time() - t0, 3)
            rec["ingest_ms"] = round(ingest_ms, 3)
            rec["align_ms"] = round(align_ms, 3)
        guard = None
        if rec["status"] == "accepted":
            # Raw retention (plan step 12): every accepted light's raw is kept until 1 day after the party ends
            # (raw_retention.sweep), unless the disk is nearly full: then no raw is saved (the light still counts).
            from .raw_retention import disk_state
            guard = disk_state(self.root)
            rec["raw"] = "skipped_disk_low" if guard["low"] else "kept"
        stored = self._store_sub(rec)
        if stored.get("duplicate"):
            for extra in (
                self.root / "cache" / f"{sid}.npy",
                self.root / "cache" / f"{sid}.small{self._preview_edge()}.npy",
            ):
                extra.unlink(missing_ok=True)
            return stored
        if rec.get("raw") == "kept" or (rec["status"] != "accepted" and FULL_CAL - set(rec.get("calibrated") or [])):
            self._keep_raw(sid, path)  # also lets recalibrate() redo a light whose masters were incomplete
        if guard is not None and bool((self.m.get("raw_guard") or {}).get("low")) != guard["low"]:
            with self._locked():
                self.m["raw_guard"] = {"low": guard["low"], "since": _now(), "free_bytes": guard["free_bytes"],
                                       "min_free_bytes": guard["min_free_bytes"]}
                self._event("disk_low" if guard["low"] else "disk_ok", free_bytes=guard["free_bytes"])
        if self.m["subs"][sid]["status"] == "accepted" and \
                self._frame_key(member_id, self.m["subs"][sid].get("rig_profile")) not in (self.m.get("solves") or {}):
            self._first_frame(self.m["subs"][sid])  # Sky view: this member's first frame on the sky
        if integrate_now is None:
            integrate_now = self.m["live"].get("write_outputs", True)
        if (self._defer_full_products() and not integrate_now
                and self.m["subs"][sid]["status"] == "accepted"
                and not self._preview_only()):
            # The background live worker publishes the preview. Fold the full-resolution
            # accumulator here so the later full master is not a from-scratch restack.
            # Mobile Host preview-only stacks skip the fold to keep RAM down.
            self._fold_accumulator(sid)
        t_acc0 = time.time()
        if integrate_now:
            self.integrate_after(sid)
        accumulate_ms = (time.time() - t_acc0) * 1000.0
        preview_ms = float(((self.m.get("live_preview") or {}).get("seconds") or 0.0) * 1000.0)
        total_ms = (time.time() - t0) * 1000.0
        if self.m["subs"].get(sid, {}).get("status") == "accepted":
            prior = self.m.get("last_sub_timing") or {}
            self._record_sub_timing(
                sid,
                ingest_ms=float(self.m["subs"][sid].get("ingest_ms") or ingest_ms),
                align_ms=float(self.m["subs"][sid].get("align_ms") or align_ms),
                accumulate_ms=float(prior.get("accumulate_ms") or accumulate_ms),
                preview_ms=float(prior.get("preview_ms") or preview_ms),
                total_ms=total_ms,
            )
        return self.m["subs"][sid]

    # ------------------------------------------------------------ leaderboard
    SUB_THUMB_EDGE = 192

    def sub_thumb(self, sid: str) -> Path | None:
        """A small stretched JPEG of one accepted sub (leaderboard 23, member master 17). Kept in outputs/thumbs, so it
        survives raw retention; made from the Live preview cache the first time, None when that is gone too."""
        rec = self.m["subs"].get(sid)
        if rec is None or rec.get("status") != "accepted" or not re.fullmatch(r"[0-9a-f]{12}", sid):
            return None
        out = self.root / "outputs" / "thumbs" / f"{sid}.jpg"
        if out.exists():
            return out
        try:
            small = np.asarray(self._small_cache(sid), dtype=np.float32)
        except (FileNotFoundError, OSError, ValueError):
            return None
        img, _ = live_autostretch(small)
        from PIL import Image
        a = np.clip(np.nan_to_num(img) * 255.0, 0, 255).astype(np.uint8)
        im = Image.fromarray(a if a.ndim == 3 else np.repeat(a[..., None], 3, axis=2))
        im.thumbnail((self.SUB_THUMB_EDGE, self.SUB_THUMB_EDGE))
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{sid}.{os.getpid()}.tmp.jpg")
        im.save(tmp, "JPEG", quality=82)
        _replace(tmp, out)
        return out

    def final_rerate(self) -> int:
        """Party end (step 8): re-rate every accepted sub against the whole night and mark the ratings final."""
        from .quality import rerate_all
        with self._locked():
            n = rerate_all(self.m["subs"], final=True)
            self.m["leaderboard_final_at"] = _now()
            self._event("leaderboard", final=True, rated=n)
        return n

    # ------------------------------------------------------------ late calibration
    from .raw_retention import FRAMES_CLEARED as FRAMES_CLEARED_MESSAGE

    def frames_cleared(self) -> bool:
        """True once raw_retention purged this stack's raw frames and caches (masters kept)."""
        from .raw_retention import frames_cleared
        return frames_cleared(self.m)

    def _refuse_if_cleared(self) -> None:
        if self.frames_cleared():
            raise SessionError(self.FRAMES_CLEARED_MESSAGE, 409)

    def _raw_path(self, sid: str) -> Path:
        return self.root / "raw" / f"{sid}.fits"

    def _tmp_dir(self) -> Path:
        d = self.root / "tmp"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _keep_raw(self, sid: str, path: Path) -> None:
        dst = self._raw_path(sid)
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            if dst.exists():
                return
            try:
                os.link(path, dst)  # same filesystem (incoming/ is inside the stack): free
            except OSError:
                shutil.copyfile(path, dst)
        except OSError:
            pass

    def recalibrate(self, member_id: str, rig: str = "default", integrate_now: bool = True) -> dict:
        """Re-apply this member/rig's CURRENT masters to lights that were accepted before those masters existed.

        Lights go first and calibration arrives later, so the first lights are stacked uncalibrated (fine for the
        first Live view image). Once the masters are (re)built this redoes calibration on the kept raw lights,
        keeping each sub's registration (calibration does not move stars) and re-normalizing against the same
        reference, then restacks the affected channels so the final image is calibrated.
        """
        member_id = str(member_id)
        if self.frames_cleared():  # raw lights and caches are gone: nothing can be redone (masters are kept)
            return {"recalibrated": [], "skipped": [], "calibrated_with": [], "frames_cleared": True}
        manual = self._has_picks(member_id, rig)
        if manual:
            real_have, synth_kinds, autocal_gen = set(), set(), None
        else:
            cal = self._load_calibration(member_id, rig)
            real_have, synth_kinds, autocal_gen = self._split_cal_kinds(member_id, rig, cal)
        have = real_have  # recorded on the sub as real masters only; synthetic kinds are separate
        out = {"recalibrated": [], "skipped": [], "calibrated_with": sorted(have),
               "synthetic_with": sorted(synth_kinds)}
        if not manual and not have and not synth_kinds:
            return out
        masters_at = (self.m["calibration"].get(member_id, {}).get(rig) or {}).get("generation")
        ref = self.m.get("reference")

        def _needs_recal(r) -> bool:
            if r.get("member") != member_id or r.get("rig") != rig or r.get("status") != "accepted":
                return False
            if not self._raw_path(r["id"]).exists():
                return False
            if manual:
                return True
            synth_stale = bool(synth_kinds) and (
                set(r.get("synthetic_cal") or []) != synth_kinds or r.get("autocal_at") != autocal_gen)
            if synth_stale:
                return True
            if not have or r.get("full_on_arrival"):
                return False
            real_stale = set(r.get("calibrated") or []) != have or r.get("masters_at") != masters_at
            real_done = r.get("recal_gen") == masters_at and set(r.get("calibrated") or []) == have
            return real_stale and not real_done

        # Redo a light when its masters changed since it was last calibrated (a new type, or more frames in a
        # master: e.g. the 5th flat landing after a rebuild from 4). Only lights with a kept raw qualify, i.e.
        # lights that arrived before the masters were complete; later lights were calibrated on arrival.
        # A light that ARRIVED calibrated with all of bias, dark and flat is never redone (full_on_arrival).
        # Synthetic pedestal / hot map / flat redo when autocal's generation changes, and are not stored as real kinds.
        todo = [sid for sid, r in self.m["subs"].items() if _needs_recal(r)]
        # lights redone by an earlier (preempted) pass still need the restack below before they count as done
        done_before = [sid for sid, r in self.m["subs"].items()
                       if r["member"] == member_id and r.get("rig") == rig and r["status"] == "accepted"
                       and r.get("recal_gen") == masters_at and r.get("masters_at") != masters_at]
        if ref:
            todo.sort(key=lambda sid: sid != ref.get("sub"))
        live = LiveParams.from_dict(self.m["live"])
        params = IntegrationParams.from_dict(self.m["integration"])
        channels = set()
        for sid in done_before:
            channels.add(self._channel(self.m["subs"][sid]))
        for sid in todo:
            preempt_check()  # background: a waiting light goes first; finished lights keep recal_gen
            heavy.wait_memory("recalibrate a light")  # ~0.5 GB per 26 MP light: wait while memory is short
            rec = dict(self.m["subs"][sid])
            tmp_files: list[Path] = []
            try:
                data, header, info = load_fits(self._raw_path(sid))
                _drop_file_cache(self._raw_path(sid))  # read once per pass: do not keep it in the page cache
                if data.ndim != 2:
                    out["skipped"].append(sid)
                    continue
                # Give way within a light too (each step is seconds at 26 MP): a waiting light waited up to a whole
                # light's recalibration (~10-35 s). Nothing is written before the steps below are all done.
                # Bounded memory (QA 44e5528 P3-6, ~2.8 GB over the process for one 26 MP light before): the mosaic
                # is calibrated in place, the colour frame and the registered frame are memory-mapped scratch in
                # UNLINKED files (row bands; QA mem-fixes P3-2: nothing in tmp/, freed on drop, usually never
                # written back), and the cache file replaces the old one only when the light is finished.
                preempt_check()
                is_cfa = bool(info.bayerpat)
                use, light_have, light_synth, light_autocal, warnings = self._calibration_for_light(
                    member_id, rig, self._raw_path(sid), rec.get("rig_profile"), header=header)
                data = use.apply(data, info.exptime, bayer=is_cfa, inplace=True)
                rec["offset"] = use.last_offset
                preempt_check()
                if not use.manual and live.cosmetic:
                    data, _fixed = cosmetic_correct(data, cfa=is_cfa, inplace=True)
                    preempt_check()
                bin_factor = int(self.m["live"].get("bin_factor", 1))
                if is_cfa and bin_factor <= 1:
                    rgb = _anon_memmap(self._tmp_dir(), data.shape + (3,))
                    debayer(data, info.bayerpat, out=rgb)
                    _release(rgb)
                else:
                    rgb = debayer(data, info.bayerpat) if is_cfa else np.repeat(data[..., None], 3, axis=2)
                    rgb = _bin(rgb, bin_factor)
                del data
                preempt_check()
                stars = detect_stars(_luminance_banded(rgb))
                preempt_check()
                tr = Transform.from_dict(rec["transform"])
                is_ref = bool(ref) and ref.get("sub") == sid
                if is_ref:
                    aligned = rgb
                else:
                    shape = tuple(ref["shape"])
                    aligned = _anon_memmap(self._tmp_dir(), shape + rgb.shape[2:])
                    warp(rgb, tr, shape, out=aligned)
                    _release(aligned)
                    del rgb  # an unlinked scratch file: freed here
                preempt_check()
                channel = self._channel(rec)
                norm_ref = ref
                ref_channel = (ref or {}).get("channel") or COLOR
                if ref and channel != ref_channel:
                    norm_ref = (self.m.get("channel_refs") or {}).get(channel) or ref
                stats = robust_stats_banded(aligned)
                if is_ref:
                    self._rebase_reference_loc(aligned, skip=set(todo), channels=channels, stats=stats)
                    norm_ref = ref = self.m["reference"]
                if is_ref or (norm_ref is not ref and norm_ref.get("sub") == sid):
                    star_ratio = 1.0
                else:
                    star_ratio = self._star_ratio(None, norm_ref, lum=_luminance_banded(aligned))
                norm = compute_normalization(aligned, norm_ref["loc"], norm_ref["scale"], star_ratio=star_ratio,
                                             noise_px=stars.noise, stats=stats)
                sigma_eq = max(stars.noise * float(np.mean(norm.k)) * tr.scale, 1e-9)
                weight = 1.0 / sigma_eq**2
                if params.weighting == "equal":
                    weight = 1.0
                elif params.weighting == "exposure":
                    weight = max(info.exptime, 1e-3)
                preempt_check()
                written = _write_cache_banded(self._cache_path(sid), aligned,
                                              norm.apply if params.normalize else None, tmp_files)
                self._note_cache_file(sid, written or self._cache_path(sid))
                del aligned
                rgb = None
            except (CalibrationError, OSError, ValueError, KeyError) as exc:
                out["skipped"].append(sid)
                log.exception("recalibration failed for light %s in %s", sid, self.root.name)
                with self._locked():
                    self.m["subs"][sid]["recalibrate_error"] = str(exc)[:200]
                continue
            finally:
                for f in tmp_files:
                    f.unlink(missing_ok=True)
            with self._locked():
                r = self.m["subs"][sid]
                r.update(calibrated=sorted(light_have), normalization=norm.to_dict(), weight=float(weight),
                         star_ratio=float(star_ratio) if np.isfinite(star_ratio) else None,
                         noise_ref_units=float(sigma_eq), recalibrated_at=_now(),
                         recal_gen=masters_at if have else autocal_gen)
                if warnings:
                    r["calibration_warnings"] = warnings
                else:
                    r.pop("calibration_warnings", None)
                if light_synth:
                    r["synthetic_cal"] = sorted(light_synth)
                    r["autocal_at"] = light_autocal
                else:
                    r.pop("synthetic_cal", None)
                    r.pop("autocal_at", None)
                if rec.get("offset"):
                    r["offset"] = rec["offset"]
                else:
                    r.pop("offset", None)
                r.pop("recalibrate_error", None)
                if manual:
                    out["calibrated_with"] = sorted(set(out["calibrated_with"]) | light_have)
                self._event("recalibrate", member=member_id, sub=sid, calibrated=sorted(light_have))
                self._event("calib_progress", member=member_id, rig=rig, phase="recalibrate",
                            done=len(out["recalibrated"]) + 1, total=len(todo))
            channels.add(channel)
            out["recalibrated"].append(sid)
        if integrate_now and channels and self.m["live"].get("write_outputs", True):
            before = self.root / "outputs" / "preview.png"
            if before.exists():  # screen 15: the live view's before/after slider (before = the last uncalibrated render)
                shutil.copyfile(before, self.root / "outputs" / "before_recal.png")
            with self._locked():
                if before.exists():
                    self.m["before_recal"] = {"version": self.m.get("version"), "member": member_id, "rig": rig, "at": _now(),
                                              "kinds": sorted(k for k in ("flat", "dark", "bias", "darkflat")
                                                              if ((self.m["calibration"].get(member_id) or {}).get(rig) or {}).get(k))}
                self._event("calib_progress", member=member_id, rig=rig, phase="restack", done=0, total=len(channels),
                            version=self.m.get("version"))
            with self._locked():
                self.m["live_acc_epoch"] = self._live_epoch() + 1
            self._drop_live_accumulators()
            for ch in sorted(channels):
                self.integrate(channel=ch)
        if out["recalibrated"]:
            with self._locked():
                self._event("calib_progress", member=member_id, rig=rig, phase="done", done=len(out["recalibrated"]),
                            total=len(todo), version=self.m.get("version"))
        # Marked done only once the stack is rebuilt, so calibration_state.stale == 0 means the master is calibrated.
        with self._locked():
            for sid in out["recalibrated"] + done_before:
                self.m["subs"][sid]["masters_at"] = masters_at
        out["channels"] = sorted(channels)
        return out

    def _cache_path(self, sid: str) -> Path:
        """The sub's registered-frame cache: cache/<sid>.npy, or a versioned copy when Windows kept the old one locked."""
        name = (self.m["subs"].get(sid) or {}).get("cache_file")
        cache = self.root / "cache"
        if isinstance(name, str) and name and "/" not in name and "\\" not in name and (cache / name).exists():
            return cache / name
        return cache / f"{sid}.npy"

    def _note_cache_file(self, sid: str, path: Path) -> None:
        with self._locked():
            sub = self.m["subs"].get(sid)
            if sub is None:
                return
            if path.name == f"{sid}.npy":
                sub.pop("cache_file", None)
            else:
                sub["cache_file"] = path.name

    def _rebase_reference_loc(self, calibrated_ref: np.ndarray, skip: set, channels: set, stats=None) -> None:
        """The reference sub was stacked uncalibrated, so the shared background level (reference loc) still holds its
        bias/dark pedestal. Move it to the calibrated level and shift every other sub normalized against it by the
        same per-channel offset (frame' = (frame - loc) * k + ref_loc is affine in ref_loc), so all stay consistent."""
        new_loc, _ = stats if stats is not None else robust_stats_banded(calibrated_ref)
        ref = self.m["reference"]
        delta = np.asarray(new_loc, np.float32) - np.asarray(ref["loc"], np.float32)
        ref_channel = ref.get("channel") or COLOR
        for sid, r in self.m["subs"].items():
            if sid in skip or r["status"] != "accepted" or self._channel(r) != ref_channel:
                continue
            cache = self._cache_path(sid)
            if cache.exists():  # row bands through memory maps, not 2 x 313 MB in memory per sub
                tmp_files: list[Path] = []
                src = None
                try:
                    src = np.load(cache, mmap_mode="r")
                    written = _write_cache_banded(cache, src, lambda band: band + delta, tmp_files)
                    _close_memmap(src)
                    del src
                    src = None
                    if written is not None and written != cache:
                        self._note_cache_file(sid, written)
                        try:
                            cache.unlink()
                        except OSError:
                            pass  # still mapped by a reader: left for later cleanup
                    elif cache.name != f"{sid}.npy":
                        pass
                finally:
                    for f in tmp_files:
                        f.unlink(missing_ok=True)
            if r.get("normalization"):
                with self._locked():
                    self.m["subs"][sid]["normalization"]["ref_loc"] = list(map(float, new_loc))
            channels.add(ref_channel)
        with self._locked():
            self.m["reference"]["loc"] = list(map(float, new_loc))
            self.m["reference"]["recalibrated_at"] = _now()

    def integrate_after(self, sid: str) -> dict | None:
        """Fold an accepted sub into the live stack. Ordinary lights never trigger a full restack."""
        sub = self.m["subs"].get(sid)
        if not sub or sub["status"] != "accepted":
            return None
        try:
            from .first_sub_preview import persist_first_sub_preview
            persist_first_sub_preview(self)
        except Exception:
            log.exception("first-sub preview failed")
        if sub["member"] in (self.m.get("exclude_members") or []):  # host left this member out of the group master
            return None
        try:
            if self._maybe_build_autocal(sub["member"], sub.get("rig") or "default"):
                return self.recalibrate(sub["member"], sub.get("rig") or "default", integrate_now=True)
        except Exception:
            log.exception("synthetic calibration skipped for %s/%s", sub.get("member"), sub.get("rig"))
        channel = self._channel(sub)
        t_acc0 = time.perf_counter()
        if self._defer_full_products():
            self._fold_accumulator(sid)
            accumulate_ms = (time.perf_counter() - t_acc0) * 1000.0
            t_prev0 = time.perf_counter()
            preview = self.live_preview(publish=True)
            preview_ms = (time.perf_counter() - t_prev0) * 1000.0
            self._record_sub_timing(
                sid,
                ingest_ms=float(sub.get("ingest_ms") or 0.0),
                align_ms=float(sub.get("align_ms") or 0.0),
                accumulate_ms=accumulate_ms,
                preview_ms=preview_ms,
                total_ms=accumulate_ms + preview_ms,
            )
            return preview
        if party_accumulator_enabled():
            # Party contributions are already incremental per member; a full pixel restack is not required.
            result = self.integrate(channel=channel)
        else:
            result = self.live_update(sid)
        accumulate_ms = (time.perf_counter() - t_acc0) * 1000.0
        preview_ms = float(((self.m.get("live_preview") or {}).get("seconds") or 0.0) * 1000.0)
        self._record_sub_timing(
            sid,
            ingest_ms=float(sub.get("ingest_ms") or 0.0),
            align_ms=float(sub.get("align_ms") or 0.0),
            accumulate_ms=accumulate_ms,
            preview_ms=preview_ms,
            total_ms=accumulate_ms + preview_ms,
        )
        return result

    # ------------------------------------------------------------ sky view (FOV of each member's rig)
    @staticmethod
    def _frame_key(member_id: str, rig: dict | None) -> str:
        """One Sky frame per member *rig*: a member shooting with two rigs (e.g. OSC + mono) gets two frames."""
        rid = (rig or {}).get("rig_id")
        return str(member_id) if rid is None else f"{member_id}:{rid}"

    def _member_rigs(self, member_id: str) -> list[dict | None]:
        """Rigs a member joined with or shot subs on, in first-use order (unique by rig_id / name)."""
        mem = self.m["members"].get(member_id) or {}
        out, seen = [], set()
        for rig in [mem.get("rig")] + [r.get("rig_profile") for r in self.m["subs"].values() if r["member"] == member_id]:
            if not rig:
                continue
            k = rig.get("rig_id") if rig.get("rig_id") is not None else rig.get("name")
            if k not in seen:
                seen.add(k)
                out.append(rig)
        return out or [None]

    def _first_frame(self, rec: dict) -> None:
        from . import sky

        h = rec.get("header") or {}
        w, hgt = int(h.get("width") or 0), int(h.get("height") or 0)
        frame = None
        if h.get("wcs") and w and hgt:
            frame = {**sky.from_wcs(h["wcs"]["crval1"], h["wcs"]["crval2"], h["wcs"]["cd"], w, hgt), "source": "solved",
                     "via": "header WCS"}
        elif h.get("ra") is not None and h.get("dec") is not None and w and hgt:
            prof = rec.get("rig_profile") or {}
            scale = h.get("pixscale") or prof.get("image_scale_arcsec_px")
            if scale:
                # rotation relative to the reference sub, from star registration; the reference itself is PA 0
                # unless it was solved
                ref_pa = 0.0
                ref_sub = (self.m.get("reference") or {}).get("sub")
                for s2 in (self.m.get("solves") or {}).values():
                    if s2.get("sub") == ref_sub and s2.get("source") == "solved":
                        ref_pa = s2["pa_deg"]
                tr = rec.get("transform") or {}
                rot = 0.0
                if tr.get("matrix"):
                    m = np.asarray(tr["matrix"], float)[:, :2]
                    if np.linalg.det(m) < 0:
                        m = m @ np.diag([-1.0, 1.0])
                    rot = float(np.degrees(np.arctan2(m[1, 0], m[0, 0])))
                fw, fh = sky.fov_deg(float(scale), w, hgt)
                frame = {"ra": float(h["ra"]) % 360.0, "dec": float(h["dec"]), "pa_deg": round((ref_pa + rot) % 360.0, 3),
                         "scale_arcsec_px": round(float(scale), 4), "width_deg": fw, "height_deg": fh,
                         "source": "estimated", "via": "mount pointing + image scale + registration (awaiting plate solve)"}
        if frame:
            key = self._frame_key(rec["member"], rec.get("rig_profile"))
            frame.update(sub=rec["id"], at=_now(), width_px=w, height_px=hgt)
            with self._locked():
                self.m.setdefault("solves", {})[key] = frame
                self._event("frame", member=rec["member"], key=key, source=frame["source"])

    def post_solve(self, member_id: str, ra: float, dec: float, pa_deg: float, scale_arcsec_px: float,
                   width_px: int, height_px: int, via: str = "astrometry", rig_id: int | None = None) -> dict:
        """A plate solve from the app (ASIAIR / astrometry.net) for this member's frame; replaces an estimate.

        ``rig_id`` picks which of the member's rigs it is; without it, the member's only (or first) rig."""
        from . import sky

        member_id = str(member_id)
        if member_id not in self.m["members"]:
            raise SessionError("join the stack first", 403)
        if not (0 <= ra < 360 and -90 <= dec <= 90 and 0.05 <= scale_arcsec_px <= 100 and width_px > 0 and height_px > 0):
            raise SessionError("solve out of range: ra 0..360, dec -90..90, scale 0.05..100 arcsec/px", 422)
        fw, fh = sky.fov_deg(scale_arcsec_px, width_px, height_px)
        rigs = self._member_rigs(member_id)
        rig = next((r for r in rigs if r and r.get("rig_id") == rig_id), None) if rig_id is not None else rigs[0]
        if rig_id is not None and rig is None:
            raise SessionError("that rig has no subs or join in this stack", 422)
        key = self._frame_key(member_id, rig)
        prev = (self.m.get("solves") or {}).get(key) or {}
        frame = {"ra": float(ra), "dec": float(dec), "pa_deg": float(pa_deg) % 360.0, "scale_arcsec_px": float(scale_arcsec_px),
                 "width_deg": fw, "height_deg": fh, "source": "solved", "via": via, "sub": prev.get("sub"),
                 "at": _now(), "width_px": int(width_px), "height_px": int(height_px)}
        with self._locked():
            self.m.setdefault("solves", {})[key] = frame
            self._event("frame", member=member_id, key=key, source="solved")
        return frame

    def sky(self) -> dict:
        """Frames of every member (solved / estimated / pending) around the target, plus overlap and coverage."""
        from . import sky

        solves = self.m.get("solves") or {}
        center = None
        for s2 in solves.values():
            if s2.get("source") == "solved":
                center = (s2["ra"], s2["dec"])
                break
        if center is None and solves:
            f = next(iter(solves.values()))
            center = (f["ra"], f["dec"])
        if center is None:
            heads = [r.get("header") or {} for r in self.m["subs"].values()]
            pt = next(((h["ra"], h["dec"]) for h in heads if h.get("ra") is not None and h.get("dec") is not None), None)
            center = pt
        frames, pending = [], []
        for mid, mem in self.m["members"].items():
            rigs = self._member_rigs(mid)
            for i, rig in enumerate(rigs):
                key = self._frame_key(mid, rig)
                # the public key is the member id unless they shoot with more than one rig
                base = {"member": mid, "key": mid if len(rigs) == 1 else key, "name": mem["name"], "rig": rig,
                        "status": mem["status"], "rig_count": len(rigs)}
                f = solves.get(key) or (solves.get(mid) if i == 0 else None)  # legacy: solves keyed by member
                if f:
                    frames.append({**base, **f, "corners": sky.corners(f["ra"], f["dec"], f["pa_deg"], f["width_deg"], f["height_deg"])})
                    continue
                entry = {**base, "source": "pending", "reason": "waiting for the first sub to plate-solve"}
                size = sky.rig_fov(rig) if rig else None
                if size and center:
                    fw, fh = size
                    entry.update(ra=center[0], dec=center[1], pa_deg=0.0, width_deg=fw, height_deg=fh,
                                 corners=sky.corners(center[0], center[1], 0.0, fw, fh), via="rig size at the target")
                pending.append(entry)
        fov_frames = []
        if center:
            by_key = {f["key"]: f for f in frames}
            for mid, mem in self.m["members"].items():
                rigs = self._member_rigs(mid)
                for i, rig in enumerate(rigs):
                    key = mid if len(rigs) == 1 else self._frame_key(mid, rig)
                    size = sky.rig_fov(rig) if rig else None
                    if not size:
                        continue
                    pointed = by_key.get(key) or by_key.get(mid if i == 0 else key)
                    ra = pointed["ra"] if pointed and pointed.get("ra") is not None else center[0]
                    dec = pointed["dec"] if pointed and pointed.get("dec") is not None else center[1]
                    pa = float(pointed["pa_deg"]) if pointed and pointed.get("pa_deg") is not None else 0.0
                    fw, fh = size
                    fov_frames.append({
                        "member": mid, "key": key, "name": mem["name"], "rig": rig, "rig_count": len(rigs),
                        "source": "fov", "via": "rig focal length and sensor",
                        "ra": ra, "dec": dec, "pa_deg": pa, "width_deg": fw, "height_deg": fh,
                        "corners": sky.corners(ra, dec, pa, fw, fh),
                    })
        out = {"target": self.m["name"], "center": {"ra": center[0], "dec": center[1]} if center else None,
               "frames": frames, "pending": pending, "fov": fov_frames, "version": self.m["version"]}
        if center and frames:
            out["analysis"] = sky.analyse(frames, center[0], center[1])
        if center and fov_frames:
            out["fov_analysis"] = sky.analyse(fov_frames, center[0], center[1])
        if center:
            widest = max([max(f.get("width_deg") or 0, f.get("height_deg") or 0) for f in frames + pending + fov_frames] + [1.0])
            out["stars"] = sky.stars_near(center[0], center[1], min(15.0, widest * 2.0))
            out["catalog"] = sky.CATALOG_CREDIT
            from ..sky.survey import survey_meta
            out["survey"] = survey_meta()
        out["hints"] = {f["key"]: {"ra": f.get("ra"), "dec": f.get("dec"), "radius_deg": 2.0,
                                      "scale_low": round(f["rig"]["image_scale_arcsec_px"] * 0.9, 3),
                                      "scale_high": round(f["rig"]["image_scale_arcsec_px"] * 1.1, 3)}
                        for f in frames + pending if (f.get("rig") or {}).get("image_scale_arcsec_px")}
        return out

    def _star_ratio(self, aligned: np.ndarray | None, ref: dict, lum: np.ndarray | None = None) -> float:
        """Median flux ratio (frame / reference) of stars matched on the reference grid."""
        try:
            st = detect_stars(lum if lum is not None else luminance(aligned))
        except Exception:
            return float("nan")
        ref_arr = np.asarray(ref["stars"])
        if len(st) < 5 or len(ref_arr) < 5:
            return float("nan")
        tree = cKDTree(ref_arr[:, :2])
        d, j = tree.query(st.xy(), distance_upper_bound=2.0)
        ok = np.isfinite(d)
        if ok.sum() < 5:
            return float("nan")
        ratios = st.flux[ok] / np.maximum(ref_arr[j[ok], 2], 1e-9)
        return float(np.median(ratios))

    def _store_sub(self, rec: dict) -> dict:
        with self._locked():
            digest = rec.get("sha256")
            if digest:
                for existing in list(self.m["subs"].values()):
                    if existing.get("id") == rec.get("id") or existing.get("sha256") != digest:
                        continue
                    if existing.get("ingest_error"):
                        self.m["subs"].pop(existing["id"], None)
                        continue
                    ref = self.m.get("reference") or {}
                    if ref.get("sub") == rec.get("id"):
                        self.m["reference"] = None
                    return {**existing, "duplicate": True}
            if rec.get("status") == "accepted" and "stars" not in rec:
                # Leaderboard (step 8): frozen at acceptance against the subs stored so far (stored PSFs, no pixels)
                from .quality import rate_sub
                try:
                    rate_sub(rec, self.m["subs"])
                except Exception:
                    log.exception("rating sub %s failed", rec.get("id"))
            self.m["subs"][rec["id"]] = rec
            if rec.get("status") == "accepted":
                try:
                    self.refresh_stack_weights()
                except Exception:
                    log.exception("stack weight refresh failed for %s", rec.get("id"))
            self._event("sub", member=rec["member"], sub=rec["id"], status=rec["status"], reason=rec["reason"])
        return rec

    # ------------------------------------------------------------ integration
    def _frames(self, ids):
        return [np.load(self._cache_path(sid), mmap_mode="r") for sid in ids]

    def _defer_full_products(self) -> bool:
        """Live party: preview per sub, full master files only on request or at the end."""
        return bool((self.m.get("live") or {}).get("defer_full_outputs"))

    def _preview_only(self) -> bool:
        return bool((self.m.get("live") or {}).get("preview_only"))

    def _preview_edge(self) -> int:
        raw = (self.m.get("live") or {}).get("preview_edge", LIVE_PREVIEW_EDGE)
        try:
            edge = int(raw)
        except (TypeError, ValueError):
            edge = LIVE_PREVIEW_EDGE
        return max(400, min(edge, 2400))

    def _fold_accumulator(self, sid: str) -> None:
        sub = self.m["subs"].get(sid) or {}
        if sub.get("status") != "accepted":
            return
        if sub.get("member") in (self.m.get("exclude_members") or []):
            return
        path = self._cache_path(sid)
        if not path.exists():
            return
        frame = np.load(path, mmap_mode="r")
        try:
            from .live_accumulator import fold_frame

            fold_frame(self.root / "cache", self._channel(sub), sid, frame, float(sub.get("weight") or 0.0))
        finally:
            del frame

    def _channel_dir(self, channel: str) -> Path:
        return self.root / "outputs" / "channels" / channel

    def _bin_factor(self) -> int:
        try:
            return max(1, int((self.m.get("live") or {}).get("bin_factor", 1) or 1))
        except (TypeError, ValueError):
            return 1

    def _party_metrics(self, sub: dict, *, reference: bool = False) -> FrameMetrics:
        quality = sub.get("quality") or {}
        fwhm = native_fwhm_px(sub, bin_factor=self._bin_factor())
        has_stars = bool(quality.get("star_count") or fwhm)
        ecc = quality.get("eccentricity")
        if ecc is None:
            ecc = (sub.get("psf") or {}).get("ecc")
        return FrameMetrics(
            sub.get("noise_ref_units", quality.get("noise", float("nan"))),
            fwhm if has_stars else None,
            ecc if has_stars else None,
            (1.0 if reference else sub.get("star_ratio")) if has_stars else None,
        )

    def _reference_sub(self, channel: str) -> dict | None:
        subs = self.m["subs"]
        ref = self.m.get("reference") or {}
        if channel != (ref.get("channel") or COLOR):
            ref = (self.m.get("channel_refs") or {}).get(channel) or ref
        return subs.get(ref.get("sub"))

    def _party_weight_breakdowns(self, channel: str, ids: list[str]) -> dict[str, dict]:
        subs = self.m["subs"]
        weighting = (self.m.get("integration") or {}).get("weighting", "noise")
        if weighting != "noise":
            return {
                sid: {
                    "weight": float(subs[sid].get("weight") or 1.0),
                    "noise": 1.0, "sharpness": 1.0,
                    "overlap": float(subs[sid].get("overlap", 1.0) or 0.0),
                    "roundness": 1.0, "transparency": 1.0,
                    "fwhm_unit": "px", "fwhm": None, "pixel_scale": None,
                }
                for sid in ids
            }
        ref_sub = self._reference_sub(channel)
        if not ref_sub:
            return {
                sid: {
                    "weight": float(subs[sid].get("weight") or 1.0),
                    "noise": 1.0, "sharpness": 1.0,
                    "overlap": float(subs[sid].get("overlap", 1.0) or 0.0),
                    "roundness": 1.0, "transparency": 1.0,
                    "fwhm_unit": "px", "fwhm": None, "pixel_scale": None,
                }
                for sid in ids
            }
        # Keep using the normalization reference when its owner leaves. The
        # reference metadata remains available independently of its pixels.
        reference = self._party_metrics(ref_sub, reference=True)
        ref_scale, _ = pixel_scale_arcsec(ref_sub)
        # pixel_scale_arcsec already backfills from the rig profile. Each pair
        # then uses one unit: arcseconds when both scales exist, pixels when
        # neither does, and neutral sharpness when only one side has a scale.
        out = {}
        for sid in ids:
            sub = subs[sid]
            scale, _ = pixel_scale_arcsec(sub)
            breakdown = quality_weight_breakdown(
                self._party_metrics(sub), reference,
                coverage=sub.get("overlap", 1.0),
                pixel_scale=scale, reference_scale=ref_scale,
            )
            out[sid] = breakdown.to_dict()
        return out

    def _party_weights(self, channel: str, ids: list[str]) -> dict[str, float]:
        return {sid: float(row["weight"]) for sid, row in self._party_weight_breakdowns(channel, ids).items()}

    def refresh_stack_weights(self) -> dict[str, dict]:
        """Persist each accepted sub's stack weight, breakdown, and share of the stack."""
        accepted = [sid for sid, sub in self.m["subs"].items() if sub.get("status") == "accepted"]
        group_ids = set(self.accepted_ids())
        by_channel: dict[str, list[str]] = {}
        for sid in accepted:
            by_channel.setdefault(self._channel(self.m["subs"][sid]), []).append(sid)
        persisted: dict[str, dict] = {}
        channel_rows: dict[str, dict] = {}
        for channel, ids in by_channel.items():
            # Score every accepted sub, but share is only over the group master.
            group_channel = [sid for sid in ids if sid in group_ids]
            scored_ids = group_channel or ids
            rows = self._party_weight_breakdowns(channel, scored_ids)
            if set(ids) - set(scored_ids):
                rows.update(self._party_weight_breakdowns(channel, ids))
            channel_rows.update(rows)
        total = sum(float(channel_rows[sid]["weight"]) for sid in group_ids if sid in channel_rows) or 1.0
        for sid in accepted:
            row = channel_rows.get(sid)
            if not row:
                continue
            share = 0.0 if sid not in group_ids else 100.0 * float(row["weight"]) / total
            payload = {
                "stack_weight": float(row["weight"]),
                "stack_weight_pct": round(share, 4),
                "weight_breakdown": {
                    "noise": row["noise"],
                    "sharpness": row["sharpness"],
                    "overlap": row["overlap"],
                    "roundness": row["roundness"],
                    "transparency": row["transparency"],
                    "fwhm_unit": row["fwhm_unit"],
                    "fwhm": row["fwhm"],
                    "pixel_scale": row["pixel_scale"],
                },
            }
            self.m["subs"][sid].update(payload)
            persisted[sid] = payload
        for sid, sub in self.m["subs"].items():
            if sub.get("status") != "accepted":
                for key in ("stack_weight", "stack_weight_pct", "weight_breakdown"):
                    sub.pop(key, None)
        return persisted

    def _party_channel(self, channel: str, ids: list[str], *, preview: bool = False,
                       render: bool = True) -> tuple[np.ndarray, int] | None:
        """Refresh member contributions from registered, normalized frames."""
        party, members, load, rig_for = self._party_inputs(channel, ids, preview)
        return party.update(members, load, rig_for, render=render)

    def _party_inputs(self, channel: str, ids: list[str], preview: bool, *, group: str = ""):
        subs = self.m["subs"]
        members: dict[str, list[tuple[str, int, float]]] = {}
        cache = self.root / "cache"
        for sid, weight in self._party_weights(channel, ids).items():
            mtime = self._cache_path(sid).stat().st_mtime_ns
            members.setdefault(subs[sid]["member"], []).append((sid, mtime, weight))

        def load(sid: str) -> np.ndarray:
            frame = self._small_cache(sid) if preview else np.load(self._cache_path(sid), mmap_mode="r")
            if channel not in (COLOR, OTHER) and frame.ndim == 3:
                return frame[..., 0]
            return frame

        resolution = f"preview{self._preview_edge()}" if preview else "full"
        party = PartyStack(cache, channel, resolution + group)
        return party, members, load, lambda sid: subs[sid].get("rig") or "default"

    def personal_view_groups(self, member: str) -> dict[tuple[str, str, str], list[str]]:
        """The caller's accepted lights, grouped by rig, optical filter and channel."""
        groups: dict[tuple[str, str, str], list[str]] = {}
        for sid in self.accepted_ids(include_excluded=True):
            sub = self.m["subs"][sid]
            if sub["member"] != member:
                continue
            channel = self._channel(sub)
            filter_name = str((sub.get("header") or {}).get("filter_name") or "").strip()
            optical_filter = filter_name.casefold() or channel
            key = (sub.get("rig") or "default", optical_filter, channel)
            groups.setdefault(key, []).append(sid)
        return groups

    def party_view_image(self, view: str, *, preview: bool,
                         personal: tuple[str, tuple[str, str, str]] | None = None,
                         channel: str | None = None) -> np.ndarray:
        group = ""
        if personal is not None:
            member, key = personal
            ids = self.personal_view_groups(member).get(key, [])
            channel = key[2]
            # Separate cache namespace so personal groups never replace the global contribution.
            group = "-personal-" + hashlib.sha256(json.dumps(key).encode()).hexdigest()
        else:
            channel = channel or self.primary_channel()
            ids = self.accepted_ids(channel) if channel else []
        if not ids or self.frames_cleared():
            raise SessionError("no master yet for this view", 404)
        party, members, load, rig_for = self._party_inputs(channel, ids, preview, group=group)
        accumulator = party.accumulate(members, load, rig_for)
        if view == "coverage":
            return accumulator.coverage(channel, per_pixel=True)
        return accumulator.master(channel)

    def _integrate_channel(self, channel: str, params: IntegrationParams) -> np.ndarray | None:
        """Integrate one filter's subs into its own master. Returns the linear image (None if empty)."""
        folder = self._channel_dir(channel)
        ids = self.accepted_ids(channel)
        party_enabled = party_accumulator_enabled()
        if party_enabled:
            cache = self.root / "cache"
            PartyStack(cache, channel, f"preview{self._preview_edge()}").prune(
                {self.m["subs"][sid]["member"] for sid in ids})
        if not ids:
            if party_enabled:
                PartyStack(self.root / "cache", channel, "full").prune(set())
            shutil.rmtree(folder, ignore_errors=True)
            return None
        if party_enabled:
            linear, coverage_max = self._party_channel(channel, ids)
            rejected = [0.0] * len(ids)
        else:
            weights = [self.m["subs"][sid]["weight"] for sid in ids]
            res = integrate(self._frames(ids), weights, params)
            linear, coverage_max, rejected = res.image, int(res.coverage.max()), res.rejected_fraction
        image = linear
        if channel != COLOR and channel != OTHER and image.ndim == 3:
            image = np.ascontiguousarray(image[..., 0])  # mono planes are identical copies
        folder.mkdir(parents=True, exist_ok=True)
        write_npy_atomic(folder / "master_linear.npy", image)
        with self._locked():
            for sid, frac in zip(ids, rejected):
                self.m["subs"][sid]["rejected_pixel_fraction"] = round(float(frac), 5)
                self.m["subs"][sid]["integrated"] = True
            info = {"at": _now(), "subs": len(ids),
                    "exposure_s": float(sum((self.m["subs"][i]["header"] or {}).get("exptime", 0) for i in ids)),
                    "coverage_max": coverage_max}
            self.m.setdefault("channel_masters", {})[channel] = info
        if self.m["live"].get("write_outputs", True):
            write_master_fits(folder / "master.fits", image, meta=self._meta(channel))
            # Preview from a block-averaged copy: a full 26 MP stretch took ~17 s and only fed a 1600 px JPEG.
            display, _ = apply_stretch(preview_source(image), StretchParams.from_dict(self.m["stretch"]))
            write_jpeg(folder / "preview.jpg", display, max_edge=1600)
        return linear

    def integrate(self, channel: str | None = None) -> dict:
        """Refresh the requested filter's master, or all masters with channel=None."""
        self._refuse_if_cleared()
        party_enabled = party_accumulator_enabled()
        ids = self.accepted_ids()
        if not ids:
            if party_enabled:
                for ch in CHANNELS + (OTHER,):
                    for resolution in ("full", f"preview{self._preview_edge()}"):
                        PartyStack(self.root / "cache", ch, resolution).prune(set())
                self._clear_outputs(keep_thumbnails=True)
                with self._locked():
                    self.m["channel_masters"] = {}
                    self.m["last_integration"] = None
                    self.m.pop("live_preview", None)
                    self.m["version"] += 1
                return {"mode": "party-accumulator", "subs": 0, "version": self.m["version"], "outputs": {}}
            raise SessionError("no accepted subs to integrate", 409)
        params = IntegrationParams.from_dict(self.m["integration"])
        primary = self.primary_channel()
        if channel is None:
            todo = list(CHANNELS) + [OTHER]
        else:
            todo = [channel]
            primary_changed = party_enabled and (self.m.get("last_integration") or {}).get("channel") != primary
            if primary != channel and (primary_changed or not ensure_master_npy(self.root / "outputs" / "master_linear.npy")):
                todo.append(primary)
        t0 = time.time()
        images = {}
        for ch in todo:
            img = self._integrate_channel(ch, params)
            if img is not None:
                images[ch] = img if ch == primary else None
        with self._locked():
            # channels that lost all their subs (e.g. a member pulled them out)
            for ch in list((self.m.get("channel_masters") or {}).keys()):
                if party_enabled:
                    empty = not self.accepted_ids(ch)
                else:
                    empty = not any(self._channel(s) == ch and s["status"] == "accepted" for s in self.m["subs"].values())
                if empty:
                    self.m["channel_masters"].pop(ch, None)
                    shutil.rmtree(self._channel_dir(ch), ignore_errors=True)
            self.m["version"] += 1
            primary_ids = self.accepted_ids(primary)
            self.m["last_integration"] = {
                "at": _now(), "subs": len(primary_ids), "seconds": round(time.time() - t0, 3), "mode": "party-accumulator" if party_enabled else "full",
                "params": params.to_dict(), "version": self.m["version"], "channel": primary,
                "channels": {ch: info["subs"] for ch, info in (self.m.get("channel_masters") or {}).items()},
                "coverage_max": int(self.m["channel_masters"][primary]["coverage_max"]),
            }
            self._event("integrate", subs=len(primary_ids), version=self.m["version"], channels=sorted(images))
        outputs = {}
        if primary in images:
            self._running = None
            self._drop_live_accumulators()
            write_npy_atomic(self.root / "outputs" / "master_linear.npy", images[primary])
            if self.m["live"].get("write_outputs", True):
                outputs = self._write_outputs(images[primary])
        dark = self._write_dark_sky_master(params)
        if dark:
            outputs = {**outputs, "dark_sky": dark}
        return {**self.m["last_integration"], "outputs": outputs, "dark_sky": self.dark_sky_status()}

    def _small_cache(self, sid: str) -> np.ndarray:
        """A sub's registered frame block-averaged to preview size (cached next to the full one, redone if that
        changed, e.g. after recalibration)."""
        big = self._cache_path(sid)
        small = self.root / "cache" / f"{sid}.small{self._preview_edge()}.npy"  # size in the name: never mix sizes
        try:
            if small.stat().st_mtime_ns >= big.stat().st_mtime_ns:
                return np.load(small, mmap_mode="r")
        except FileNotFoundError:
            pass
        a = preview_source(np.load(big, mmap_mode="r"), self._preview_edge())
        write_npy_atomic(small, np.ascontiguousarray(a, dtype=np.float32))
        return np.load(small, mmap_mode="r")

    def _write_small(self, sid: str, frame: np.ndarray) -> None:
        small = self.root / "cache" / f"{sid}.small{self._preview_edge()}.npy"
        write_npy_atomic(small, np.ascontiguousarray(preview_source(frame, self._preview_edge()), dtype=np.float32))

    def _live_state_path(self) -> Path:
        return self.root / "cache" / "live_running.npz"

    def _full_running_path(self, channel: str) -> Path:
        return self.root / "cache" / f"live_full_running-{channel}.npz"

    def _dark_sky_running_path(self) -> Path:
        return self.root / "cache" / "live_dark_sky_running.npz"

    def _live_epoch(self) -> int:
        try:
            return int(self.m.get("live_acc_epoch") or 0)
        except (TypeError, ValueError):
            return 0

    def _cache_stamp(self, sid: str) -> list[int]:
        """mtime stamps for a cached sub. Uses stat() only: never opens prior pixel files."""
        big = self._cache_path(sid)
        small = self.root / "cache" / f"{sid}.small{self._preview_edge()}.npy"
        try:
            big_ns = int(big.stat().st_mtime_ns)
        except OSError:
            big_ns = 0
        try:
            small_ns = int(small.stat().st_mtime_ns)
        except OSError:
            small_ns = 0
        return [big_ns, small_ns]

    def _drop_live_accumulators(self) -> None:
        """Forget running sums after a calibration rebuild, rebase, or explicit full integrate."""
        from .live_accumulator import drop_resident, invalidate

        drop_resident(self.root / "cache")
        try:
            invalidate(self.root / "cache")
        except OSError:
            pass
        for path in (
            self._live_state_path(),
            self._dark_sky_running_path(),
            self.root / "cache" / "live_dark_sky_full.npz",
            *self.root.joinpath("cache").glob("live_full_running-*.npz"),
        ):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        self._running = None

    def _record_sub_timing(self, sid: str, *, ingest_ms: float, align_ms: float, accumulate_ms: float,
                           preview_ms: float, total_ms: float) -> dict:
        payload = {
            "sub": sid,
            "subs": len(self.accepted_ids()),
            "ingest_ms": round(float(ingest_ms), 3),
            "align_ms": round(float(align_ms), 3),
            "accumulate_ms": round(float(accumulate_ms), 3),
            "preview_ms": round(float(preview_ms), 3),
            "total_ms": round(float(total_ms), 3),
            "at": _now(),
        }
        with self._locked():
            self.m["last_sub_timing"] = payload
            rec = self.m["subs"].get(sid)
            if rec is not None:
                rec["timing"] = {k: payload[k] for k in (
                    "ingest_ms", "align_ms", "accumulate_ms", "preview_ms", "total_ms")}
        log.info(
            "sub update sid=%s subs=%d ingest_ms=%.2f align_ms=%.2f accumulate_ms=%.2f preview_ms=%.2f total_ms=%.2f",
            sid, payload["subs"], payload["ingest_ms"], payload["align_ms"],
            payload["accumulate_ms"], payload["preview_ms"], payload["total_ms"],
        )
        return payload

    def _load_running_npz(self, path: Path) -> tuple[RunningStack, dict] | None:
        try:
            with np.load(path, allow_pickle=False) as z:
                meta = json.loads(str(z["meta"]))
                st = RunningStack(tuple(z["sum_w"].shape))
                st.sum_w = np.asarray(z["sum_w"]).copy()
                st.sum_wx = np.asarray(z["sum_wx"]).copy()
                st.sum_wxx = np.asarray(z["sum_wxx"]).copy()
                st.count = int(meta["count"])
                return st, meta
        except (FileNotFoundError, KeyError, ValueError, OSError):
            return None

    def _save_running_npz(self, path: Path, st: RunningStack, meta: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp.npz")
        with open(tmp, "wb") as fh:
            np.savez(fh, sum_w=st.sum_w, sum_wx=st.sum_wx, sum_wxx=st.sum_wxx, meta=json.dumps(meta))
            fh.flush()
            os.fsync(fh.fileno())
        _replace(tmp, path)

    def _stamps_match(self, ids: list[str], stored: dict) -> bool:
        for sid in ids:
            if list(stored.get(sid) or []) != self._cache_stamp(sid):
                return False
        return True

    def _live_running(self, primary: str, ids: list[str]) -> tuple[RunningStack, list[str], str]:
        """The Live view's running sums, brought up to date with ``ids``: new lights are folded in (O(1) each);
        anything else (a light recalibrated, removed or rejected, another primary channel) rebuilds them."""
        st, mode, have = None, "fold", []
        loaded = self._load_running_npz(self._live_state_path())
        if loaded is not None:
            cand, meta = loaded
            have = [str(i) for i in (meta.get("ids") or [])]
            if meta.get("running_version") == LIVE_RUNNING_VERSION and meta["channel"] == primary and \
                    meta["edge"] == self._preview_edge() and int(meta.get("epoch") or 0) == self._live_epoch() and \
                    set(have) <= set(ids) and self._stamps_match(have, meta.get("sig") or {}):
                st = cand
            else:
                st, have = None, []
        if st is None:
            have, mode = [], "rebuild"
        new = [i for i in ids if i not in set(have)]
        if new:
            if st is None:
                st = RunningStack(self._small_cache(new[0]).shape)
            for i in new:
                # Only the new lights are opened. Prior preview caches stay on disk.
                st.add(np.asarray(self._small_cache(i), dtype=np.float64), self.m["subs"][i]["weight"])
            have = have + new
            stamps = {i: self._cache_stamp(i) for i in have}
            # After folding, refresh stamps for the newly written small caches only.
            for i in new:
                stamps[i] = self._cache_stamp(i)
            self._save_running_npz(self._live_state_path(), st, {
                "ids": have, "sig": stamps, "count": st.count, "channel": primary,
                "edge": self._preview_edge(), "running_version": LIVE_RUNNING_VERSION,
                "epoch": self._live_epoch(),
            })
        if st is None:
            st = RunningStack((1, 1, 3))
        return st, have, mode

    def _small_sig(self, sid: str) -> int:
        self._small_cache(sid)  # (re)made if missing or older than the full frame
        return (self.root / "cache" / f"{sid}.small{self._preview_edge()}.npy").stat().st_mtime_ns

    def live_preview(self, *, publish: bool = True) -> dict | None:
        """Fast Live view after a light (one new version per call): the primary channel's subs at preview size,
        exact rejection while there are few, then the running clipped mean (new lights folded in, constant cost);
        bump the version and write + push preview.png. The full-resolution master and downloads are refreshed later
        by integrate(), when no light is waiting.

        ``publish=False`` still folds the new light into the running stack, and skips the preview files.
        The caller uses that to throttle, and always publishes the last light.
        """
        if self.frames_cleared():
            return None
        primary = self.primary_channel()
        ids = self.accepted_ids(primary) if primary else []
        if not ids:
            return None
        try:
            from .first_sub_preview import persist_first_sub_preview
            persist_first_sub_preview(self)
        except Exception:
            log.exception("first-sub preview failed")
        paused = False
        if publish:
            try:
                from app.preview_control import is_paused
                paused = is_paused(self.root)
            except Exception:
                paused = False
            if paused:
                publish = False
        t0 = time.time()
        if party_accumulator_enabled():
            how = "party-accumulator"
            party = self._party_channel(primary, ids, preview=True, render=publish)
            if not publish:
                return {"subs": len(ids), "published": False, "mode": how, "paused": paused}
            image, _ = party
        else:
            st, _have, mode = self._live_running(primary, ids)
            if not publish:
                return {"subs": len(ids), "published": False, "mode": mode, "paused": paused}
            if len(ids) <= LIVE_EXACT_MAX:
                params = IntegrationParams.from_dict(self.m["integration"])
                image = integrate([self._small_cache(i) for i in ids], [self.m["subs"][i]["weight"] for i in ids], params).image
                how = "exact"
            else:
                image, how = st.mean(), f"running-{mode}"
        with self._locked():
            self.m["version"] += 1
            self.m["live_preview"] = {"at": _now(), "subs": len(ids), "version": self.m["version"], "channel": primary,
                                      "seconds": round(time.time() - t0, 3), "mode": how}
            for i in ids:
                if i in self.m["subs"]:
                    self.m["subs"][i]["integrated"] = True
        self.write_preview(image)
        try:
            from .first_sub_preview import persist_first_sub_preview
            persist_first_sub_preview(self)
        except Exception:
            log.exception("first-sub preview failed")
        try:
            self._write_dark_sky_live_preview(ids)
        except Exception:
            log.exception("dark-sky live preview failed")
        with self._locked():
            if self.m.get("live_preview"):
                self.m["live_preview"]["seconds_with_render"] = round(time.time() - t0, 3)
        note_live_preview(self.root, len(ids))
        return self.m["live_preview"]

    def quick_preview(self, path: str | Path, member_id: str | None = None) -> dict | None:
        """QA ec77050 P2-1: a reduced first look while the first full light is still being copied over a slow ASIAIR
        link. The phone sends a small FITS (every k-th Bayer 2x2 block of the first light: same pattern, ~1/64 of the
        pixels). It is shown only until the first real Live view: once a light is accepted it is ignored."""
        if self.accepted_ids() or self.m.get("live_preview"):
            return None
        data, _, info = load_fits(path)
        if data.ndim == 2 and info.bayerpat:
            data = debayer(data, info.bayerpat)
        elif data.ndim == 2:
            data = np.repeat(data[..., None], 3, axis=2)
        with self._locked():
            if self.accepted_ids() or self.m.get("live_preview"):
                return None
            self.m["version"] += 1
            self.m["quick_preview"] = {"at": _now(), "version": self.m["version"], "member": member_id,
                                       "shape": [int(data.shape[0]), int(data.shape[1])]}
        self.write_preview(data.astype(np.float32))
        return self.m["quick_preview"]

    def late_quick_look(self, path: str | Path, member_id: str | None = None, filename: str | None = None) -> dict | None:
        """QA 263bb4b P2-1: a light saved while calibration is being copied over a slow ASIAIR link needs ~2 min of SMB
        read before it can be stacked. The phone first sends its reduced quick-preview frame (every 8th Bayer block):
        it is registered onto the current Live stack (translation by phase correlation at preview size), folded in
        with one sub's weight, and the Live view is re-rendered at once. It is provisional: never stored as a sub; the
        next real Live view (this light's full frame, seconds to minutes later) is built from real subs only.
        Returns None when there is nothing to add it to (then the first-look quick preview applies)."""
        from scipy.ndimage import zoom as _zoom
        primary = self.primary_channel()
        ids = self.accepted_ids(primary) if primary else []
        if not ids:
            return None
        if filename and any(s.get("filename") == filename for s in self.m["subs"].values()):
            return {"used": False, "reason": "already here"}
        version0 = self.m["version"]
        data, _, info = load_fits(path)
        if data.ndim == 2 and info.bayerpat:
            data = debayer(data, info.bayerpat)
        elif data.ndim == 2:
            data = np.repeat(data[..., None], 3, axis=2)
        st, _have, _mode = self._live_running(primary, ids)
        mean = st.mean()
        sh = mean.shape[:2]
        frame = _zoom(np.asarray(data, np.float32), (sh[0] / data.shape[0], sh[1] / data.shape[1], 1), order=1)
        fr = np.zeros(mean.shape, np.float32)
        fr[: min(sh[0], frame.shape[0]), : min(sh[1], frame.shape[1])] = frame[: sh[0], : sh[1]]
        # same level and contrast as the stack, per channel (the reduced frame is raw, the stack calibrated/normalized)
        for c in range(3):
            m_ok, f_ok = np.isfinite(mean[..., c]), np.isfinite(fr[..., c])
            mm, fm = float(np.median(mean[..., c][m_ok])), float(np.median(fr[..., c][f_ok]))
            ms = float(np.percentile(mean[..., c][m_ok], 99.5)) - mm
            fs = float(np.percentile(fr[..., c][f_ok], 99.5)) - fm
            fr[..., c] = (fr[..., c] - fm) * (ms / fs if fs > 0 and ms > 0 else 1.0) + mm
        try:
            t = phase_correlate(luminance(fr), luminance(np.nan_to_num(mean, nan=0.0)))
        except AlignmentError as exc:
            return {"used": False, "reason": f"could not register it: {exc}"}
        aligned = warp(fr, t, sh, order=1)
        w = float(np.median([self.m["subs"][i]["weight"] for i in ids]) or 1.0)
        ok = np.isfinite(aligned)
        with np.errstate(all="ignore"):
            image = ((st.sum_wx + np.where(ok, aligned, 0) * w) / (st.sum_w + np.where(ok, w, 0))).astype(np.float32)
        with self._locked():
            if self.m["version"] != version0:  # a real Live view landed meanwhile: it wins
                return {"used": False, "reason": "superseded"}
            self.m["version"] += 1
            self.m["late_quick_look"] = {"at": _now(), "version": self.m["version"], "member": member_id, "file": filename,
                                         "subs": len(ids) + 1, "shift": [round(float(t.matrix[0, 2]), 1), round(float(t.matrix[1, 2]), 1)]}
        self.write_preview(image)
        return {"used": True, **self.m["late_quick_look"]}

    def live_update(self, sid: str) -> dict:
        """Cheap incremental update: add one frame to a running clipped mean (primary channel only)."""
        channel = self._channel(self.m["subs"][sid])
        if party_accumulator_enabled():
            return self.integrate(channel=channel)
        primary = self.primary_channel()
        ids = self.accepted_ids(channel)
        path = self._full_running_path(channel)
        loaded = self._load_running_npz(path)
        st, have, mode = None, [], "fold"
        if loaded is not None:
            cand, meta = loaded
            have = [str(i) for i in (meta.get("ids") or [])]
            if meta.get("running_version") == LIVE_RUNNING_VERSION and meta.get("channel") == channel and \
                    int(meta.get("epoch") or 0) == self._live_epoch() and set(have) <= set(ids) and \
                    self._stamps_match(have, meta.get("sig") or {}):
                st = cand
            else:
                have = []
        if st is None:
            have, mode = [], "rebuild"
        new = [i for i in ids if i not in set(have)]
        if sid not in new and sid in have and st is not None:
            new = []
        if new:
            if st is None:
                shape = tuple(np.load(self._cache_path(new[0]), mmap_mode="r").shape)
                st = RunningStack(shape)
            for i in new:
                # mmap the new cache only; prior subs stay unread.
                frame = np.load(self._cache_path(i), mmap_mode="r")
                st.add(np.asarray(frame, dtype=np.float64), self.m["subs"][i]["weight"])
                del frame
            have = have + [i for i in new if i not in have]
            self._save_running_npz(path, st, {
                "ids": have, "sig": {i: self._cache_stamp(i) for i in have}, "count": st.count,
                "channel": channel, "running_version": LIVE_RUNNING_VERSION, "epoch": self._live_epoch(),
            })
        if st is None:
            raise SessionError("no accepted subs to integrate", 409)
        if channel == primary:
            self._running = st
        image = st.mean()
        if channel != COLOR and channel != OTHER and image.ndim == 3:
            image_ch = np.ascontiguousarray(image[..., 0])
        else:
            image_ch = image
        if channel == primary:
            write_npy_atomic(self.root / "outputs" / "master_linear.npy", image)
        folder = self._channel_dir(channel)
        folder.mkdir(parents=True, exist_ok=True)
        write_npy_atomic(folder / "master_linear.npy", image_ch)
        with self._locked():
            self.m["subs"][sid]["rejected_pixel_fraction"] = self.m["subs"][sid].get("rejected_pixel_fraction")
            self.m["subs"][sid]["integrated"] = True
            self.m["version"] += 1
            cm = self.m.setdefault("channel_masters", {}).setdefault(channel, {"coverage_max": 0})
            cm.update(at=_now(), subs=len(ids),
                      exposure_s=float(sum((self.m["subs"][i]["header"] or {}).get("exptime", 0) for i in ids)))
            self.m["last_integration"] = {"at": _now(), "subs": st.count, "mode": "running",
                                          "version": self.m["version"], "channel": channel,
                                          "fold": mode}
        outputs = {}
        write_outputs = bool(self.m["live"].get("write_outputs", True))
        if channel == primary and write_outputs:
            outputs = self._write_outputs(image)
        elif channel == primary:
            self.write_preview(image)
        if write_outputs:
            write_master_fits(folder / "master.fits", image_ch, meta=self._meta(channel))
            display, _ = apply_stretch(preview_source(image_ch), StretchParams.from_dict(self.m["stretch"]))
            write_jpeg(folder / "preview.jpg", display, max_edge=1600)
        dark = self._write_dark_sky_incremental()
        if dark:
            outputs = {**outputs, "dark_sky": dark}
        return {**self.m["last_integration"], "outputs": outputs}

    def _write_dark_sky_incremental(self) -> dict | None:
        """Fold the newest lights into a full-resolution dark-sky running mean and publish it."""
        ids = self.accepted_ids(self.primary_channel())
        if not ids:
            return None
        weights = self._sub_dark_sky_weights(ids)
        path = self.root / "cache" / "live_dark_sky_full.npz"
        loaded = self._load_running_npz(path)
        st, have, frozen = None, [], None
        if loaded is not None:
            cand, meta = loaded
            have = [str(i) for i in (meta.get("ids") or [])]
            frozen = meta.get("frozen_weights")
            if meta.get("running_version") == LIVE_RUNNING_VERSION and \
                    int(meta.get("epoch") or 0) == self._live_epoch() and set(have) <= set(ids) and \
                    self._stamps_match(have, meta.get("sig") or {}):
                st = cand
            else:
                st, have = None, []
        if len(ids) >= 3 and isinstance(frozen, dict) and st is not None:
            weights = {sid: float(frozen.get(sid, weights.get(sid, 0.0))) for sid in ids}
        new = [i for i in ids if i not in set(have)]
        if st is None:
            have, new = [], list(ids)
        if new:
            if st is None:
                st = RunningStack(tuple(np.load(self._cache_path(new[0]), mmap_mode="r").shape))
            for i in new:
                frame = np.load(self._cache_path(i), mmap_mode="r")
                st.add(np.asarray(frame, dtype=np.float64), float(weights.get(i) or 0.0))
                del frame
            have = have + [i for i in new if i not in have]
            freeze = dict(frozen or {})
            if len(have) >= 3 and not freeze:
                freeze = {sid: float(weights.get(sid) or 0.0) for sid in have}
            elif freeze:
                for sid in new:
                    freeze[sid] = float(weights.get(sid) or 0.0)
            self._save_running_npz(path, st, {
                "ids": have, "sig": {i: self._cache_stamp(i) for i in have}, "count": st.count,
                "running_version": LIVE_RUNNING_VERSION, "epoch": self._live_epoch(),
                "frozen_weights": freeze or None,
            })
        if st is None:
            return None
        image = st.mean()
        folder = self._dark_sky_dir()
        folder.mkdir(parents=True, exist_ok=True)
        write_npy_atomic(folder / "master_linear.npy", image)
        paths = {"npy": str(folder / "master_linear.npy")}
        if self.m["live"].get("write_outputs", True):
            meta = self._meta(self.primary_channel())
            meta["history"] = list(meta.get("history") or []) + [
                "Dark-sky weighted master: standard weights times inverse sky background and SNR.",
            ]
            paths["fits"] = str(write_master_fits(folder / "master.fits", image, meta=meta))
            display, _ = apply_stretch(preview_source(image), StretchParams.from_dict(self.m["stretch"]))
            paths["preview"] = str(write_jpeg(folder / "preview.jpg", display, max_edge=1600))
        with self._locked():
            self.m["dark_sky"] = {
                "at": _now(), "subs": len(ids), "version": self.m["version"],
                "weights": {sid: float(weights.get(sid) or 0.0) for sid in ids},
            }
        return paths

    # ------------------------------------------------------------ per-filter masters
    def channel_master(self, channel: str) -> np.ndarray:
        p = self._channel_dir(channel) / "master_linear.npy"
        arr = load_master_npy(p, mmap_mode=None)
        if arr is None:
            raise SessionError(f"no {channel} master yet", 404)
        return arr

    def masters(self) -> list[dict]:
        """One row per master tab: color, L, R, G, B, Ha, OIII, SII (empty ones included)."""
        rows = []
        primary = self.primary_channel()
        built = self.m.get("channel_masters") or {}
        extra = [OTHER] if self.accepted_ids(OTHER) else []
        for ch in list(CHANNELS) + extra:
            ids = self.accepted_ids(ch)
            exposure = sum((self.m["subs"][i]["header"] or {}).get("exptime", 0) for i in ids)
            members = sorted({self.m["subs"][i]["member"] for i in ids})
            folder = self._channel_dir(ch)
            rows.append({
                "channel": ch, "subs": len(ids), "exposure_s": float(exposure), "minutes": round(exposure / 60.0, 2),
                "members": [self.m["members"][m]["name"] for m in members if m in self.m["members"]],
                "has_master": ensure_master_npy(folder / "master_linear.npy"), "primary": ch == primary,
                "outputs": {k: f for k, f in (("fits", "master.fits"), ("preview", "preview.jpg"))
                            if (folder / f).exists()},
                "integrated_at": (built.get(ch) or {}).get("at"),
                "empty": len(ids) == 0,
            })
        return rows

    def _has_master(self, channel: str) -> bool:
        return ensure_master_npy(self._channel_dir(channel) / "master_linear.npy")

    def _save_product(self, folder: Path, image: np.ndarray, meta: dict) -> dict:
        folder.mkdir(parents=True, exist_ok=True)
        paths = {"fits": str(write_master_fits(folder / "master.fits", image, meta=meta))}
        display, _ = apply_stretch(image, StretchParams.from_dict(self.m["stretch"]))
        paths["preview"] = str(write_jpeg(folder / "preview.jpg", display, max_edge=1600))
        return paths

    def blend(self, target: str = "R", strength: float = 0.5, mode: str | None = None, source: str = "Ha") -> dict:
        """Blend a narrowband master (Ha, OIII or SII) into R, G, B or the luminance of the master.

        target R/G/B: into that plane of the color master (or that mono filter master when there is no
        color master). target L: into the mono L master when there is one, else the color master's
        luminance. Writes outputs/blend/<source>_<target>/master.fits (linear) + preview.jpg. The
        per-filter masters are never modified.
        """
        target = _norm_target(target)
        if target not in BLEND_MODES:
            raise SessionError("target must be R, G, B or L")
        source = {"ha": "Ha", "oiii": "OIII", "o3": "OIII", "sii": "SII", "s2": "SII"}.get(str(source).lower(), source)
        if source not in NARROWBAND:
            raise SessionError("source must be Ha, OIII or SII")
        if not self._has_master(source):
            raise SessionError(f"no {source} master yet: {source} subs are needed before blending", 409)
        nb = self.channel_master(source)
        order = (COLOR, target) if target != "L" else ("L", COLOR)
        base_channel = next((c for c in order if self._has_master(c)), None)
        if base_channel is None:
            raise SessionError(f"no {' or '.join(order)} master to blend {source} into", 409)
        base = self.channel_master(base_channel)
        try:
            image = blend_narrowband(base, nb, target=target, strength=strength, mode=mode, source=source)
        except ValueError as exc:
            raise SessionError(str(exc))
        mode = (mode or BLEND_MODES[target][0]).lower()
        key = f"{source}_{target}"
        meta = self._meta(base_channel)
        meta["history"] = meta["history"] + [
            f"{source} blended into {target} of the {base_channel} master: mode {mode}, strength {strength:.2f}."]
        meta["ncombine"] = len(self.accepted_ids(base_channel)) + len(self.accepted_ids(source))
        meta["filter"] = product_name(source, target)
        paths = self._save_product(self.root / "outputs" / "blend" / key, image, meta)
        info = {"source": source, "target": target, "mode": mode, "strength": float(strength), "base": base_channel,
                "name": product_name(source, target), "at": _now(), "version": self.m["version"]}
        with self._locked():
            self.m.setdefault("blends", {})[key] = info
            self._event("blend", **{k: v for k, v in info.items() if k != "at"})
        return {**info, "key": key, "outputs": paths}

    def combine(self, weights=(1.0, 1.0, 1.0), strength: float = 0.5, mode: str | None = None) -> dict:
        """Combine the mono R, G, B masters into an RGB composite, then add it to the color master.

        Writes outputs/combine/rgb/ (the composite) and, when there is a color master,
        outputs/combine/color/ (color master + composite at ``strength``). Missing R, G or B
        raises 409 naming the missing filters. The filter masters are never modified.
        """
        missing = [c for c in ("R", "G", "B") if not self._has_master(c)]
        if missing:
            raise SessionError(f"RGB combine needs R, G and B masters; missing {', '.join(missing)}", 409)
        try:
            rgb = combine_rgb(*(self.channel_master(c) for c in ("R", "G", "B")), weights=weights)
        except ValueError as exc:
            raise SessionError(str(exc))
        mode = (mode or COMBINE_MODES[0]).lower()
        meta = self._meta("R")
        n_rgb = sum(len(self.accepted_ids(c)) for c in ("R", "G", "B"))
        exp_rgb = sum((self.m["subs"][i]["header"] or {}).get("exptime", 0)
                      for c in ("R", "G", "B") for i in self.accepted_ids(c))
        meta.update(ncombine=n_rgb, exptime=float(exp_rgb), filter="RGB")
        meta["history"] = meta["history"] + [
            f"RGB composite of the mono R, G, B masters; background + scale normalized; weights {list(map(float, weights))}."]
        out = {"rgb": self._save_product(self.root / "outputs" / "combine" / "rgb", rgb, meta)}
        info = {"weights": [float(w) for w in weights], "mode": mode, "strength": float(strength),
                "at": _now(), "version": self.m["version"], "base": None}
        if self._has_master(COLOR):
            try:
                image = blend_rgb_into_color(self.channel_master(COLOR), rgb, strength=strength, mode=mode)
            except ValueError as exc:
                raise SessionError(str(exc))
            cmeta = self._meta(COLOR)
            cmeta["ncombine"] = len(self.accepted_ids(COLOR)) + n_rgb
            cmeta["filter"] = "OSC+RGB"
            cmeta["history"] = cmeta["history"] + [
                f"Mono RGB composite added to the color master: mode {mode}, strength {strength:.2f}."]
            out["color"] = self._save_product(self.root / "outputs" / "combine" / "color", image, cmeta)
            info["base"] = COLOR
        with self._locked():
            self.m["combine"] = info
            self._event("combine", mode=mode, strength=float(strength), weights=info["weights"])
        return {**info, "outputs": out}

    def auto_blend(self, target: str | None = None, provider=None, pick: int | None = None) -> dict:
        """Auto: pick a recipe from the masters that exist, score candidates against reference stats
        of the target (AstroBin when a key is configured, else the mock fixture) and save the winner
        to outputs/auto/ as its own FITS (stretched 0..1 data, flagged in HISTORY). ``pick`` saves another
        variant of the winning family instead (index into ``candidates``; the app's chips either side of the best)."""
        from collections import Counter

        from . import auto

        have = {c: self.channel_master(c) for c in CHANNELS if c != OTHER and self._has_master(c)}
        if not have:
            raise SessionError("no masters yet", 409)
        exposure = {c: float(sum((self.m["subs"][i]["header"] or {}).get("exptime", 0) for i in self.accepted_ids(c)))
                    for c in have}
        heads = [(self.m["subs"][i]["header"] or {}) for c in have for i in self.accepted_ids(c)]
        objects = Counter(h.get("object_name") for h in heads if h.get("object_name"))
        color_filters = Counter((self.m["subs"][i]["header"] or {}).get("filter_name")
                                for i in self.accepted_ids(COLOR)) if COLOR in have else Counter()
        color_filter = next((f for f, _ in color_filters.most_common() if f), None)
        solved = (self.m.get("solve") or {}).get("object")
        tname = auto.resolve_target(target, solved, *(o for o, _ in objects.most_common()), self.m["name"])
        if not tname:
            raise SessionError("unknown target: pass target (e.g. M42) or plate-solve the master")
        prov = provider or auto.default_provider(cache_dir=self.root / "cache")
        try:
            res, image, images = auto.auto_search(have, tname, prov, exposure=exposure, color_filter=color_filter)
        except ValueError as exc:
            raise SessionError(str(exc), 409)
        picked = res.best if pick is None else int(pick)
        if not 0 <= picked < len(images):
            raise SessionError(f"pick must be between 0 and {len(images) - 1}", 400)
        if picked != res.best:
            c = res.candidates[picked]
            image = images[picked]
            res.recipe, res.label, res.params, res.score, res.band = (c["recipe"], c["label"], c["params"],
                                                                      int(c["score"] or 0), c["band"])
        meta = self._meta(self.primary_channel())
        meta["filter"] = res.recipe
        meta["ncombine"] = sum(len(self.accepted_ids(c)) for c in have)
        meta["history"] = meta["history"] + [
            f"Auto blend {res.label}; match {res.score}/100 vs {res.compared} {res.provider} reference stats of {tname}.",
            "Display-stretched (0..1), not linear."]
        folder = self.root / "outputs" / "auto"
        folder.mkdir(parents=True, exist_ok=True)
        img = image.astype(np.float32)
        paths = {"fits": str(write_master_fits(folder / "master.fits", img, meta=meta)),
                 "preview": str(write_jpeg(folder / "preview.jpg", img, max_edge=1600))}
        before = auto.auto_before(have, res.recipe)
        (folder / "before.jpg").unlink(missing_ok=True)
        if before is not None:  # same display curve as the preview: the app's Before side for Auto
            paths["before"] = str(write_jpeg(folder / "before.jpg", before.astype(np.float32), max_edge=1600))
        info = {**res.to_dict(), "picked": picked, "at": _now(), "version": self.m["version"]}
        with self._locked():
            self.m["auto"] = info
            self._event("auto", recipe=res.recipe, score=res.score, target=tname)
        return {**info, "outputs": paths}

    def palette(self, name: str = "HOO", ha_in_green: float = 0.0) -> dict:
        """Manual palette (Blend palette editor / Tweak from an Auto HOO or SHO pick): writes
        outputs/palette/<name>/ as its own FITS (display-stretched 0..1)."""
        from . import auto

        have = {c: self.channel_master(c) for c in ("color", "Ha", "OIII", "SII") if self._has_master(c)}
        color_filter = next((f for f in ((self.m["subs"][i]["header"] or {}).get("filter_name")
                                         for i in self.accepted_ids(COLOR)) if f), None) if COLOR in have else None
        if not ({"Ha", "OIII"} <= set(have) or (COLOR in have and color_filter and auto.DUALBAND.search(color_filter))):
            raise SessionError("palettes need Ha and OIII masters (or dual-band color subs)", 409)
        try:
            img = auto.palette_image(have, name, ha_in_green, color_filter).astype(np.float32)
        except ValueError as exc:
            raise SessionError(str(exc), 409 if "needs" in str(exc) else 400)
        meta = self._meta("Ha" if "Ha" in have else COLOR)
        meta["filter"] = name
        meta["history"] = meta["history"] + [f"Palette {name} (Ha in green {ha_in_green:.2f}). Display-stretched (0..1), not linear."]
        folder = self.root / "outputs" / "palette" / name
        folder.mkdir(parents=True, exist_ok=True)
        paths = {"fits": str(write_master_fits(folder / "master.fits", img, meta=meta)),
                 "preview": str(write_jpeg(folder / "preview.jpg", img, max_edge=1600))}
        info = {"name": name, "ha_in_green": float(ha_in_green), "at": _now(), "version": self.m["version"]}
        with self._locked():
            self.m.setdefault("palettes", {})[name] = info
            self._event("palette", name=name, ha_in_green=float(ha_in_green))
        return {**info, "outputs": paths}

    # ------------------------------------------------------------ outputs
    def _clear_outputs(self, *, keep_thumbnails: bool = False) -> None:
        out = self.root / "outputs"
        if keep_thumbnails and out.exists():
            for path in out.iterdir():
                if path.name == "thumbs":
                    continue
                if path.is_dir():
                    shutil.rmtree(path, ignore_errors=True)
                else:
                    path.unlink(missing_ok=True)
        else:
            shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True, exist_ok=True)

    def _meta(self, channel: str | None = None) -> dict:
        channel = channel or self.primary_channel()
        ids = self.accepted_ids(channel)
        contrib = []
        party_enabled = party_accumulator_enabled()
        self.refresh_stack_weights()
        weights = (self._party_weights(channel, ids) if party_enabled
                   else {sid: float(self.m["subs"][sid].get("stack_weight") or self.m["subs"][sid]["weight"]) for sid in ids})
        total_weight = sum(weights.values()) or 1.0
        for c in self.contributions():
            mine = [i for i in ids if self.m["subs"][i]["member"] == c["member"]]
            if mine:
                contrib.append({"name": c["name"], "subs": len(mine),
                                "exposure_s": float(sum((self.m["subs"][i]["header"] or {}).get("exptime", 0) for i in mine)),
                                "weight_pct": round(100.0 * sum(weights[i] for i in mine) / total_weight, 2)})
        exposure = sum((self.m["subs"][i]["header"] or {}).get("exptime", 0) for i in ids)
        params = self.m["integration"]
        hist = [
            "Calibrated (when masters provided), debayered (bilinear), star-registered (triangle match, affine).",
            "Normalized to reference: per-channel background offset and star-flux scale.",
            f"Rejection {params['rejection']} kl={params['kappa_low']} kh={params['kappa_high']}; weights {params['weighting']}.",
            "Linear data. No stretch applied.",
        ]
        if party_enabled:
            weighting = "reference-relative quality" if params["weighting"] == "noise" else params["weighting"]
            hist[2] = f"Spatial background flattened; weighted mean without rejection; weights {weighting}."
        rigs = sorted({(self.m["subs"][i].get("rig_profile") or {}).get("name") or "" for i in ids} - {""})
        if rigs:
            hist.append("Rigs: " + "; ".join(rigs))
        return {
            "object": self.m["name"], "ncombine": len(ids), "exptime": float(exposure),
            "reference": (self.m["reference"] or {}).get("sub"), "version": self.m["version"],
            "session": self.m["id"],
            "contributors": contrib,
            "filter": {COLOR: "OSC", OTHER: None}.get(channel, channel) if channel else None,
            "history": hist,
        }

    def _write_outputs(self, image: np.ndarray) -> dict:
        out = self.root / "outputs"
        out.mkdir(exist_ok=True)
        # Live view first: the small preview lands within a second or two of the integration, before the
        # full-resolution FITS/TIFF/PNG downloads (which take tens of seconds on a 26 MP master).
        paths = {"preview": self.write_preview(image)}
        preempt_check()  # background: the full-resolution files wait for a light that is waiting
        paths["fits"] = str(write_master_fits(out / "master.fits", image, meta=self._meta()))
        preempt_check()
        paths.update(self.render(image, preview=False))
        return paths

    def _save_stf(self, live: dict, models) -> None:
        """QA e8cd59c P2-E: keep the Live preview's exact stretch (and sky model) so full.jpg gets the same look."""
        try:
            tmp = self.root / "outputs" / "live_stf.tmp.npz"
            with open(tmp, "wb") as fh:
                np.savez(fh, models=models if models is not None else np.zeros((0,), np.float32),
                         stf=np.frombuffer(json.dumps({**live, "stretch_version": LIVE_STRETCH_VERSION}).encode(), dtype=np.uint8))
            _replace(tmp, self.root / "outputs" / "live_stf.npz")
        except OSError:
            pass

    def live_look_outdated(self) -> bool:
        """The Live JPEG was rendered by an older Live stretch (P2-F: old parties kept the old blue/unstretched look)."""
        if not (self.root / "outputs" / "preview.png").exists():
            return False
        p = self.root / "outputs" / "live_stf.npz"
        try:
            with np.load(p) as z:
                return int(json.loads(bytes(z["stf"]).decode()).get("stretch_version", 0)) < LIVE_STRETCH_VERSION
        except (OSError, ValueError, KeyError):
            return True

    def refresh_live_look(self) -> dict | None:
        """Re-render the Live view of an existing stack with the current stretch (new version, pushed to the room)."""
        src = self.root / "outputs" / "master_linear.npy"
        arr = load_master_npy(src)
        if arr is None:
            return None
        image = preview_source(arr, self._preview_edge())
        with self._locked():
            self.m["version"] += 1
            self.m["live_look_refreshed"] = {"at": _now(), "version": self.m["version"], "stretch_version": LIVE_STRETCH_VERSION}
        self.write_preview(np.asarray(image, dtype=np.float32))
        return self.m["live_look_refreshed"]

    _last_sweep: dict = {}

    def _sweep_tmp(self) -> None:
        """QA P3a: clear stale temp previews a killed writer left in outputs/ (at most every 5 minutes per session)."""
        now = time.time()
        key = str(self.root)
        if now - StackSession._last_sweep.get(key, 0.0) < 300:
            return
        StackSession._last_sweep[key] = now
        try:
            sweep_stale_tmp(self.root / "outputs")
            stale = self.root / "manifest.json.tmp"
            if stale.exists() and now - stale.stat().st_mtime > 900:
                stale.unlink(missing_ok=True)
        except OSError:
            pass

    def write_preview(self, image: np.ndarray) -> str:
        """The live preview (preview.png, max 1600 px), stretched from a block-averaged copy of the master."""
        # The Live view is ALWAYS auto-stretched (live_autostretch: joint-masked flatten + gentle STF, sky at 0.14), with or
        # without darks/flats/bias, on every refresh. The user's stretch settings apply to the master downloads.
        display, live = live_autostretch(preview_source(image))
        models = live.pop("_models", None)
        self._sweep_tmp()
        # Fast compressed preview first: phones can fetch this while preview.png is still encoding.
        try:
            write_fast_preview(self.root / "outputs" / FAST_PREVIEW_NAME, display)
        except Exception:
            log.exception("fast live preview failed")
        path = str(write_preview_png(self.root / "outputs" / "preview.png", display))
        try:
            from .timelapse import maybe_capture_keyframe
            maybe_capture_keyframe(self)
        except Exception:
            pass
        self._save_stf(live, models)
        report = {"params": StretchParams.from_dict(self.m["stretch"]).to_dict(), "live": live}
        # The party payload's preview URL carries last_render.version: publish it as soon as preview.png is
        # written (render() refreshes the report after the full-resolution files, same version).
        with self._locked():
            self.m["last_render"] = {"at": _now(), "version": self.m["version"], "report": report,
                                     "balance": channel_balance(display), "preview_only": True}
        if self.on_preview:
            try:
                self.on_preview(self)
            except Exception:
                pass
        return path

    def linear_master(self) -> np.ndarray:
        p = self.root / "outputs" / "master_linear.npy"
        arr = load_master_npy(p, mmap_mode=None)
        if arr is None:
            raise SessionError("no master yet", 404)
        return arr

    def render(self, image: np.ndarray | None = None, preview: bool = True) -> dict:
        """(Re)apply the stored stretch parameters to the linear master."""
        if image is None:
            image = self.linear_master()
        params = StretchParams.from_dict(self.m["stretch"])
        display, report = apply_stretch(image, params)
        out = self.root / "outputs"
        desc = json.dumps({"stretch": params.to_dict(), "version": self.m["version"]})
        paths = {
            "tiff16": str(write_tiff16(out / "master_stretched.tif", display, description=desc)),
            "png16": str(write_png16(out / "master_stretched_16bit.png", display)),
            "jpeg": str(write_jpeg(out / "master_share.jpg", display)),
        }
        if preview:
            _disp, _live = live_autostretch(preview_source(image))
            try:
                write_fast_preview(out / FAST_PREVIEW_NAME, _disp)
            except Exception:
                log.exception("fast live preview failed")
            paths["preview"] = str(write_preview_png(out / "preview.png", _disp))
            self._save_stf(_live, _live.pop("_models", None))
        with self._locked():
            self.m["last_render"] = {"at": _now(), "version": self.m["version"], "report": report.to_dict(),
                                     "balance": channel_balance(display)}
        return paths

    def set_quality_gate(self, **changes) -> dict:
        """Host: turn the pre-stack gate or one of its checks on or off, or retune thresholds."""
        allowed = {
            "quality_gate", "quality_gate_hfr", "quality_gate_stars", "quality_gate_satellite",
            "quality_gate_hfr_rel", "quality_gate_hfr_cap_px", "quality_gate_star_rel",
            "quality_gate_min_baseline",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise SessionError(f"unknown quality-gate setting: {sorted(unknown)[0]}", 422)
        merged = {**(self.m.get("live") or {}), **changes}
        params = LiveParams.from_dict(merged)
        if params.quality_gate_hfr_rel <= 1.0:
            raise SessionError("quality_gate_hfr_rel must be greater than 1", 422)
        if params.quality_gate_hfr_cap_px <= 0:
            raise SessionError("quality_gate_hfr_cap_px must be positive", 422)
        if not (0.05 <= params.quality_gate_star_rel <= 0.95):
            raise SessionError("quality_gate_star_rel must be between 0.05 and 0.95", 422)
        if params.quality_gate_min_baseline < 1:
            raise SessionError("quality_gate_min_baseline must be at least 1", 422)
        live = asdict(params)
        with self._locked():
            self.m["live"] = live
            self._event("quality_gate", changes=changes)
        return {"live": live, "quality_gate": GateConfig.from_live(params).__dict__}

    def override_quality_reject(self, sid: str, integrate_now: bool | None = None) -> dict:
        """Host: stack a frame the quality gate rejected, using the retained raw copy."""
        rec = self.m["subs"].get(sid)
        if rec is None:
            raise SessionError("no such sub", 404)
        if rec.get("status") != "rejected" or rec.get("reject_code") not in GATE_CODES:
            raise SessionError("only a quality-gate rejection can be overridden", 409)
        raw = self._raw_path(sid)
        if not raw.exists():
            raise SessionError("raw frame no longer available", 409)
        member, rig = rec["member"], rec.get("rig") or "default"
        filename, digest = rec.get("filename"), rec.get("sha256")
        profile = rec.get("rig_profile")
        with self._locked():
            self.m["subs"].pop(sid, None)
            self._event("quality_override", sub=sid, member=member)
        return self.add_sub(member, raw, rig=rig, filename=filename, integrate_now=integrate_now,
                            rig_profile=profile, content_sha=digest, quality_override=True)

    def set_stretch(self, **changes) -> dict:
        merged = {**self.m["stretch"], **changes}
        params = StretchParams.from_dict(merged)  # validates
        with self._locked():
            self.m["stretch"] = params.to_dict()
            self._event("stretch", changes=changes)
        result = {"stretch": params.to_dict()}
        if ensure_master_npy(self.root / "outputs" / "master_linear.npy"):
            result["outputs"] = self.render()
        return result

    # ------------------------------------------------------------ reporting
    # ------------------------------------------------------------ calibration plan (SPEC 2.1, screen 13)
    def calibration_plan(self, member_id: str, rig: str, kind: str, metas: list[dict]) -> dict:
        """Before anything uploads: which of this member's subs on ``rig`` the new ``kind`` frames would
        re-calibrate, which are skipped and why, and the header checks shown on screen 13. ``metas`` are
        master_library.frame_meta of the calibration frames. Only subs whose raw frame is still on the server
        can be redone ("raw frame no longer available" otherwise)."""
        member_id = str(member_id)
        subs = [(sid, r) for sid, r in self.m["subs"].items()
                if r["member"] == member_id and r.get("rig") == rig and r["status"] == "accepted"]
        f = metas[0] if metas else {}
        def light_shape(h):
            return [int(h.get("width") or 0), int(h.get("height") or 0)]
        checks, skipped, matches = [], [], []
        heads = [r.get("header") or {} for _sid, r in subs]
        if heads and f:
            shapes = {tuple(light_shape(h)) for h in heads}
            ok = shapes == {tuple(f.get("shape") or [])}
            checks.append({"field": "Sensor size", "ok": ok, "detail": "×".join(str(x) for x in (f.get("shape") or []))})
            bins = {int(h.get("binning") or 1) for h in heads}
            gains = {h.get("gain") for h in heads}
            bg_ok = bins == {int(f.get("xbin") or 1)} and (kind == "flat" or f.get("gain") is None or gains <= {f.get("gain"), None})
            checks.append({"field": "Binning · gain", "ok": bg_ok,
                           "detail": f"{int(f.get('xbin') or 1)}×{int(f.get('xbin') or 1)} · {f.get('gain') if f.get('gain') is not None else '?'}"})
            if kind == "flat":
                filters = {}
                for h in heads:
                    filters[h.get("filter_name")] = filters.get(h.get("filter_name"), 0) + 1
                ok = set(filters) <= {f.get("filter")}
                detail = " · ".join(f"{k or 'no filter'} on {v}" for k, v in sorted(filters.items(), key=lambda kv: -kv[1]))
                checks.append({"field": "Filter", "ok": ok, "detail": detail})
            if kind in ("dark", "bias", "darkflat"):
                checks.append({"field": "Exposure · temp", "ok": True,
                               "detail": f"{f.get('exptime') or 0:g}s · {f.get('temp') if f.get('temp') is not None else '?'} C"})
        cleared = self.frames_cleared()
        for sid, r in subs:
            h = r.get("header") or {}
            why = None
            if f:
                if light_shape(h) != list(f.get("shape") or []):
                    why = "different sensor size"
                elif int(h.get("binning") or 1) != int(f.get("xbin") or 1):
                    why = "different binning"
                elif kind == "flat" and h.get("filter_name") != f.get("filter"):
                    why = f"different filter ({h.get('filter_name') or 'none'})"
                elif kind == "dark" and f.get("exptime") and h.get("exptime") and \
                        abs(float(h["exptime"]) - float(f["exptime"])) > max(0.01, 0.005 * float(h["exptime"])) and \
                        not (self.m["calibration"].get(member_id, {}).get(rig) or {}).get("bias"):
                    why = "different exposure (and no bias to scale the dark)"
            if why is None and (cleared or not self._raw_path(sid).exists()):
                why = "raw frame no longer available" if r.get("raw") != "skipped_disk_low" else \
                    "raw frame not saved (server disk was nearly full)"
            if why:
                skipped.append({"sub": sid, "reason": why})
            else:
                matches.append(sid)
        reasons: dict = {}
        for sk in skipped:
            reasons[sk["reason"]] = reasons.get(sk["reason"], 0) + 1
        return {"kind": kind, "rig": rig, "subs": len(subs), "matches": len(matches), "match_ids": matches,
                "skipped": skipped, "skipped_by_reason": reasons, "checks": checks, "frames": len(metas),
                "frames_cleared": cleared, "can_recalibrate": bool(matches)}

    # ------------------------------------------------------------ per-member masters + exclude (SPEC 3)
    def group_preview(self, exclude: list[str] | None = None) -> dict:
        """What the group master holds with ``exclude`` left out: subs, minutes, rigs."""
        ex = set(exclude if exclude is not None else (self.m.get("exclude_members") or []))
        acc = [r for r in self.m["subs"].values() if r["status"] == "accepted" and r["member"] not in ex]
        mins = sum(float((r.get("header") or {}).get("exptime") or 0) for r in acc) / 60.0
        return {"subs": len(acc), "minutes": round(mins, 2), "rigs": len({r["member"] for r in acc})}

    def set_excluded(self, member_id: str, excluded: bool, by: str | None = None) -> dict:
        """Host leaves a member's subs out of the group master (or back in). Their own master, Download all and
        points are unchanged (CDS: an excluded member keeps their points). The caller restacks."""
        member_id = str(member_id)
        if member_id not in self.m["members"]:
            raise SessionError("not a member of this stack", 404)
        self._refuse_if_cleared()
        with self._locked():
            ex = [m for m in (self.m.get("exclude_members") or []) if m != member_id]
            if excluded:
                ex.append(member_id)
            before = self.m.get("exclude_members") or []
            self.m["exclude_members"] = ex
            changed = set(before) != set(ex)
            if changed:
                self.m["version"] += 1
                self._event("group_exclude", member=member_id, excluded=bool(excluded), by=by)
        return {"member": member_id, "excluded": bool(excluded), "changed": changed, "exclude_members": ex,
                "preview": self.group_preview(ex)}

    def _member_dir(self, member_id: str, channel: str) -> Path:
        return self.root / "masters" / "member" / str(member_id) / channel

    def _member_channels(self, mid: str) -> dict:
        """channel -> this member's accepted sub ids (excluded members included: their own master stays)."""
        by_ch: dict = {}
        for i in self.accepted_ids(include_excluded=True):
            if self.m["subs"][i]["member"] == mid:
                by_ch.setdefault(self._channel(self.m["subs"][i]), []).append(i)
        return by_ch

    def _member_sig(self, cids) -> str:
        """QA 9b3ee71 F-2: a member master is stale only when THAT member's accepted subs, or the masters they were
        calibrated with, change (not on every stack version, i.e. not on every other member's light)."""
        return ",".join(f"{i}:{self.m['subs'][i].get('masters_at') or 0}" for i in sorted(cids))

    def _member_input_sig(self, mid: str) -> str:
        """Identity of this member's current accepted input, used so a failed build is not retried until the
        input changes or GET ?retry=true (QA 42aad06 B1)."""
        return "|".join(f"{ch}:{self._member_sig(cids)}" for ch, cids in sorted(self._member_channels(mid).items()))

    def member_masters(self, build: bool = False) -> dict:
        """SPEC 3.1: each member's own master from only their accepted subs (built from the registered subs, i.e. in
        the shared frame; native-frame masters need the raws and are a later step). Returns member -> channel ->
        {subs, minutes, metrics, has_master, fresh}. QA 9b3ee71 F-2: never builds by default; the api builds stale
        ones in a background heavy.slot job (build_member_master) and the GET only reports status."""
        built = self.m.get("member_masters") or {}
        out: dict = {}
        for mid in self.m["members"]:
            for ch, cids in self._member_channels(mid).items():
                info = (built.get(mid) or {}).get(ch) or {}
                folder = self._member_dir(mid, ch)
                has = ensure_master_npy(folder / "master_linear.npy")
                if build and not (info.get("sig") == self._member_sig(cids) and has):
                    self.build_member_master(mid)
                    built = self.m.get("member_masters") or {}
                    info = (built.get(mid) or {}).get(ch) or {}
                    has = ensure_master_npy(folder / "master_linear.npy")
                exp = sum(float((self.m["subs"][i].get("header") or {}).get("exptime") or 0) for i in cids)
                fw = sorted(x for x in (((self.m["subs"][i].get("rating") or {}).get("fwhm_as")) for i in cids) if x)
                out.setdefault(mid, {})[ch] = {
                    "subs": len(cids), "minutes": round(exp / 60.0, 2), "has_master": has,
                    "fresh": bool(has and info.get("sig") == self._member_sig(cids)),
                    "metrics": {**(info.get("metrics") or {}), "fwhm_as": round(fw[len(fw) // 2], 2) if fw else None},
                    "built_at": info.get("at")}
        return out

    def stale_member_masters(self) -> list[str]:
        """Members with at least one channel whose own master is missing or out of date (and buildable)."""
        if self.frames_cleared():
            return []
        st = self.member_masters(build=False)
        return [mid for mid, chans in st.items() if any(not c["fresh"] for c in chans.values())]

    def build_member_master(self, mid: str) -> int:
        """Rebuild one member's stale channel masters. Heavy (GBs at 26 MP): the api runs it in a background
        heavy.slot job, never in a request. The manifest is only touched (under _locked) to record the result; a
        result whose sub set changed while it was integrating is not recorded (the next pass rebuilds it)."""
        if self.frames_cleared():
            return 0
        params = IntegrationParams.from_dict(self.m["integration"])
        n, failed = 0, None
        for ch, cids in self._member_channels(mid).items():
            sig = self._member_sig(cids)
            info = ((self.m.get("member_masters") or {}).get(mid) or {}).get(ch) or {}
            folder = self._member_dir(mid, ch)
            if info.get("sig") == sig and ensure_master_npy(folder / "master_linear.npy"):
                continue
            try:
                res = integrate(self._frames(cids), [self.m["subs"][i]["weight"] for i in cids], params)
            except (OSError, ValueError) as exc:
                # QA 42aad06 B1: do not swallow — the worker persists state=error and will not tight-loop the slot.
                log.warning("member master %s/%s failed: %s", mid, ch, exc)
                failed = exc
                continue
            image = res.image
            if ch != COLOR and ch != OTHER and image.ndim == 3:
                image = np.ascontiguousarray(image[..., 0])
            folder.mkdir(parents=True, exist_ok=True)
            write_npy_atomic(folder / "master_linear.npy", image)
            display, _ = apply_stretch(preview_source(image), StretchParams.from_dict(self.m["stretch"]))
            write_jpeg(folder / "preview.jpg", display, max_edge=1200)
            with self._locked():
                now_ids = self._member_channels(mid).get(ch) or []
                if self._member_sig(now_ids) == sig:
                    self.m.setdefault("member_masters", {}).setdefault(mid, {})[ch] = {
                        "sig": sig, "at": _now(), "subs": len(cids), "metrics": master_metrics(image)}
                    n += 1
        if failed is not None:
            raise failed
        return n

    def group_metrics(self) -> dict:
        primary = self.primary_channel()
        p = self._channel_dir(primary) / "master_linear.npy" if primary else None
        # QA d1df8a5: a truncated master used to 500 the GET (EOFError / SIGBUS from mmap). Treat it as missing
        # (quarantine the file); the caller queues a rebuild and still returns 200.
        arr = load_master_npy(p) if p is not None else None
        m = master_metrics(arr) if arr is not None else {}
        fw = sorted(x for x in (((self.m["subs"][i].get("rating") or {}).get("fwhm_as")) for i in self.accepted_ids()) if x)
        exists = p is not None and p.exists()
        return {**m, "fwhm_as": round(fw[len(fw) // 2], 2) if fw else None, **self.group_preview(),
                "bytes": p.stat().st_size if exists else None, "has_master": bool(arr is not None)}

    def member_master_image(self, member_id: str, channel: str) -> np.ndarray:
        p = self._member_dir(member_id, channel) / "master_linear.npy"
        arr = load_master_npy(p, mmap_mode=None)
        if arr is None:
            raise SessionError("no master for this member and filter yet", 404)
        return arr

    def stack_weight_rows(self) -> list[dict]:
        """Accepted subs with persisted stack weight and the noise / sharpness / overlap breakdown."""
        self.refresh_stack_weights()
        rows = []
        for sid, sub in self.m["subs"].items():
            if sub.get("status") != "accepted":
                continue
            rows.append({
                "id": sid,
                "member": sub.get("member"),
                "filename": sub.get("filename"),
                "rig": sub.get("rig"),
                "stack_weight": sub.get("stack_weight"),
                "stack_weight_pct": sub.get("stack_weight_pct"),
                "weight_breakdown": sub.get("weight_breakdown"),
            })
        rows.sort(key=lambda row: (-(row.get("stack_weight") or 0.0), str(row.get("id") or "")))
        return rows

    def _dark_sky_dir(self) -> Path:
        return self.root / "outputs" / "dark_sky"

    def _sub_dark_sky_weights(self, ids: list[str] | None = None) -> dict[str, float]:
        ids = ids if ids is not None else self.accepted_ids()
        # Base the dark-sky weights on the fair multi-rig stack weights (#123) when they exist.
        self.refresh_stack_weights()
        return dark_sky_weights(self.m["subs"], ids)

    def _dark_sky_weight_pct(self, member_id: str, acc: list[dict]) -> float:
        ids = self.accepted_ids()
        if not ids or not acc:
            return 0.0
        weights = self._sub_dark_sky_weights(ids)
        total = sum(weights.values()) or 1.0
        mine = sum(weights.get(s["id"], 0.0) for s in acc)
        return round(100.0 * mine / total, 2)

    def dark_sky_status(self) -> dict:
        folder = self._dark_sky_dir()
        ids = self.accepted_ids(self.primary_channel())
        weights = self._sub_dark_sky_weights(ids) if ids else {}
        return {
            "available": ensure_master_npy(folder / "master_linear.npy"),
            "subs": len(ids),
            "weights": {sid: round(float(w), 6) for sid, w in weights.items()},
            "outputs": {k: f for k, f in (("fits", "master.fits"), ("preview", "preview.jpg"),
                                          ("live", "preview.png")) if (folder / f).exists()},
            "label": "Dark-sky weighted",
        }

    def dark_sky_master_image(self) -> np.ndarray:
        arr = load_master_npy(self._dark_sky_dir() / "master_linear.npy", mmap_mode=None)
        if arr is None:
            self._write_dark_sky_master()
            arr = load_master_npy(self._dark_sky_dir() / "master_linear.npy", mmap_mode=None)
        if arr is None:
            raise SessionError("no dark-sky master yet", 404)
        return arr

    def _write_dark_sky_master(self, params: IntegrationParams | None = None) -> dict | None:
        """Optional master: same frames as the standard stack, inverse-sky / SNR weights.

        Writes ``outputs/dark_sky/`` and never touches ``outputs/master_linear.npy``
        or the per-filter standard masters.
        """
        primary = self.primary_channel()
        ids = self.accepted_ids(primary) if primary else []
        folder = self._dark_sky_dir()
        if not ids:
            shutil.rmtree(folder, ignore_errors=True)
            return None
        params = params or IntegrationParams.from_dict(self.m["integration"])
        weights = [self._sub_dark_sky_weights(ids)[sid] for sid in ids]
        if not any(w > 0 for w in weights):
            weights = [float(self.m["subs"][sid].get("stack_weight") or self.m["subs"][sid]["weight"]) for sid in ids]
        res = integrate(self._frames(ids), weights, params)
        image = res.image
        folder.mkdir(parents=True, exist_ok=True)
        write_npy_atomic(folder / "master_linear.npy", image)
        meta = self._meta(primary)
        meta["history"] = list(meta.get("history") or []) + [
            "Dark-sky weighted master: standard weights times inverse sky background and SNR.",
        ]
        paths = {"fits": str(write_master_fits(folder / "master.fits", image, meta=meta))}
        display, _ = apply_stretch(preview_source(image), StretchParams.from_dict(self.m["stretch"]))
        paths["preview"] = str(write_jpeg(folder / "preview.jpg", display, max_edge=1600))
        live, _ = live_autostretch(preview_source(image))
        paths["live"] = str(write_preview_png(folder / "preview.png", live))
        with self._locked():
            self.m["dark_sky"] = {
                "at": _now(), "subs": len(ids), "version": self.m["version"],
                "weights": {sid: float(w) for sid, w in zip(ids, weights)},
            }
        return paths

    def _write_dark_sky_live_preview(self, ids: list[str]) -> None:
        """Preview-size dark-sky stack for the live compare toggle. Standard preview.png is unchanged.

        After three lights the sky/SNR reference medians freeze so a new sub folds in O(1)
        without rescaling every previous contribution.
        """
        if not ids:
            return
        weights = self._sub_dark_sky_weights(ids)
        loaded = self._load_running_npz(self._dark_sky_running_path())
        st, have, frozen = None, [], None
        if loaded is not None:
            cand, meta = loaded
            have = [str(i) for i in (meta.get("ids") or [])]
            frozen = meta.get("frozen_weights")
            if meta.get("running_version") == LIVE_RUNNING_VERSION and \
                    int(meta.get("epoch") or 0) == self._live_epoch() and set(have) <= set(ids) and \
                    self._stamps_match(have, meta.get("sig") or {}):
                st = cand
            else:
                st, have = None, []
        if len(ids) >= 3 and isinstance(frozen, dict) and st is not None:
            weights = {sid: float(frozen.get(sid, weights.get(sid, 0.0))) for sid in ids}
            for sid in ids:
                if sid not in frozen:
                    weights[sid] = float(self._sub_dark_sky_weights([sid]).get(sid) or weights.get(sid) or 0.0)
        new = [i for i in ids if i not in set(have)]
        if st is None:
            have, new = [], list(ids)
        if new:
            if st is None:
                st = RunningStack(self._small_cache(new[0]).shape)
            for i in new:
                st.add(np.asarray(self._small_cache(i), dtype=np.float64), float(weights.get(i) or 0.0))
            have = have + [i for i in new if i not in have]
            freeze = dict(frozen or {})
            if len(have) >= 3 and not freeze:
                freeze = {sid: float(weights.get(sid) or 0.0) for sid in have}
            elif freeze:
                for sid in new:
                    freeze[sid] = float(weights.get(sid) or 0.0)
            self._save_running_npz(self._dark_sky_running_path(), st, {
                "ids": have, "sig": {i: self._cache_stamp(i) for i in have}, "count": st.count,
                "running_version": LIVE_RUNNING_VERSION, "epoch": self._live_epoch(),
                "frozen_weights": freeze or None,
            })
        image = st.mean() if st is not None else integrate(
            [self._small_cache(i) for i in ids], [weights[i] for i in ids],
            IntegrationParams.from_dict(self.m["integration"])).image
        live, _ = live_autostretch(preview_source(image))
        folder = self._dark_sky_dir()
        folder.mkdir(parents=True, exist_ok=True)
        write_preview_png(folder / "preview.png", live)

    def contributions(self) -> list[dict]:
        self.refresh_stack_weights()
        subs = self.m["subs"]
        accepted = [s for s in subs.values() if s["status"] == "accepted"]
        excluded = set(self.m.get("exclude_members") or [])
        group = [s for s in accepted if s.get("member") not in excluded]
        total_w = sum(float(s.get("stack_weight") or s.get("weight") or 0.0) for s in group) or 1.0
        rows = []
        for mid, mem in self.m["members"].items():
            mine = [s for s in subs.values() if s["member"] == mid]
            acc = [s for s in mine if s["status"] == "accepted"]
            rej = [s for s in mine if s["status"] in ("rejected", "failed", "flagged")]
            wd = [s for s in mine if s["status"] == WITHDRAWN]
            exp = sum((s["header"] or {}).get("exptime", 0) for s in acc)
            fracs = [s["rejected_pixel_fraction"] for s in acc if s.get("rejected_pixel_fraction") is not None]
            weight_sum = sum(float(s.get("stack_weight") or s.get("weight") or 0.0) for s in acc)
            breakdown = _aggregate_breakdown(acc)
            in_group = mid not in excluded
            share = round(100.0 * weight_sum / total_w, 2) if acc and in_group else 0.0
            rows.append({
                "excluded": mid in excluded,
                "calibration": {**{k: True for s in acc for k in s.get("calibrated", [])},
                                **{k: True for v in (self.m["calibration"].get(mid) or {}).values()
                                   for k in ("flat", "dark", "bias", "darkflat") if v.get(k)}},
                "member": mid, "name": mem["name"], "status": mem["status"], "subs_on_leave": mem["subs_on_leave"],
                "submitted": len(mine), "subs_in_stack": len(acc), "rejected": len(rej), "withdrawn": len(wd),
                "exposure_s": float(exp), "minutes": round(exp / 60.0, 2),
                "weight_pct": share,
                "stack_weight": round(weight_sum, 6) if acc else 0.0,
                "stack_weight_pct": share,
                "weight_breakdown": breakdown,
                "subs": [
                    {
                        "id": s["id"], "filename": s.get("filename"),
                        "stack_weight": s.get("stack_weight"),
                        "stack_weight_pct": s.get("stack_weight_pct"),
                        "weight_breakdown": s.get("weight_breakdown"),
                    }
                    for s in acc
                ],
                "sky": contributor_sky(acc),
                "dark_sky_weight_pct": self._dark_sky_weight_pct(mid, acc),
                "mean_pixel_rejection": round(float(np.mean(fracs)), 5) if fracs else None,
                "rejections": [{"sub": s["id"], "file": s["filename"], "reason": s["reason"],
                                "code": s.get("reject_code")} for s in rej],
                "warnings": [
                    {"sub": s["id"], "file": s["filename"], "code": code}
                    for s in acc for code in (s.get("warnings") or [])
                ],
            })
        rows.sort(key=lambda r: -r["exposure_s"])
        return rows

    def _last_calib_progress(self) -> dict:
        """Screen 14: the newest calib_progress event per member (the phone draws the 4 steps from it)."""
        out: dict = {}
        for e in reversed(self.m.get("events") or []):
            if e.get("kind") == "calib_progress" and str(e.get("member")) not in out:
                out[str(e.get("member"))] = {k: e.get(k) for k in ("phase", "done", "total", "rig", "version", "at")}
        return out

    def status(self) -> dict:
        with self._locked():
            self.refresh_stack_weights()
        subs = self.m["subs"].values()
        counts = {}
        for s in subs:
            counts[s["status"]] = counts.get(s["status"], 0) + 1
        outputs = {}
        for name, fname in (("fits", "master.fits"), ("tiff16", "master_stretched.tif"),
                            ("png16", "master_stretched_16bit.png"), ("jpeg", "master_share.jpg"),
                            ("preview", "preview.png")):
            if (self.root / "outputs" / fname).exists():
                outputs[name] = fname
        return {
            "id": self.m["id"], "name": self.m["name"], "party_id": self.m.get("party_id"),
            "version": self.m["version"], "counts": counts,
            "reference": {k: v for k, v in (self.m["reference"] or {}).items() if k != "stars"} or None,
            "integration": self.m["integration"], "stretch": self.m["stretch"], "live": self.m["live"],
            "last_integration": self.m["last_integration"], "last_render": self.m.get("last_render"),
            "last_sub_timing": self.m.get("last_sub_timing"),
            "live_preview": self.m.get("live_preview"),
            "members": list(self.m["members"].values()), "contributions": self.contributions(),
            "stack_weights": self.stack_weight_rows(),
            "outputs": outputs, "primary_channel": self.primary_channel(), "masters": self.masters(),
            "dark_sky": self.dark_sky_status(),
            "calib_progress": self._last_calib_progress(), "exclude_members": self.m.get("exclude_members") or [],
            "blends": self.m.get("blends") or {}, "combine": self.m.get("combine"),
            "auto": {k: v for k, v in (self.m.get("auto") or {}).items() if k != "candidates"} or None,
            "calibration_state": self.calibration_state(),
            "raw": self.raw_summary(),
            **self._compare_fields(),
        }

    def _compare_fields(self) -> dict:
        try:
            from ..engine_routes import live_preview_token
            from .first_sub_preview import stack_compare_fields

            rendered = int(((self.m.get("last_render") or {}).get("version")) or 0)
            has_preview = (self.root / "outputs" / "preview.png").exists() and rendered > 0
            return stack_compare_fields(
                self,
                preview_token=live_preview_token(self.root.name),
                rendered=rendered,
                has_preview=has_preview,
            )
        except Exception:
            log.exception("compare fields unavailable")
            return {
                "first_sub_preview_available": False,
                "first_sub_preview_url": None,
                "raw_preview_url": None,
                "processed_preview_url": None,
                "compare_mode": None,
                "compare_subs": 0,
            }

    def raw_summary(self, closed_at=None, party_closed: bool = False) -> dict:
        """Raw light retention for the app (plan step 12): kept / partial (disk guard) / deleted, and when."""
        from .raw_retention import summary
        return summary(self.m, closed_at, party_closed)

    def record_calibration_error(self, member_id: str, rig: str, message: str) -> None:
        """Remember that this member/rig's master rebuild failed, so status and the party card say so."""
        with self._locked():
            self.m.setdefault("calibration_errors", {}).setdefault(str(member_id), {})[str(rig)] = {
                "message": str(message)[:300], "at": _now()}

    def clear_calibration_error(self, member_id: str, rig: str) -> None:
        with self._locked():
            errors = self.m.get("calibration_errors") or {}
            rigs = errors.get(str(member_id))
            if rigs and str(rig) in rigs:
                rigs.pop(str(rig), None)
                if not rigs:
                    errors.pop(str(member_id), None)

    def calibration_errors(self) -> list[dict]:
        out = []
        for member, rigs in (self.m.get("calibration_errors") or {}).items():
            for rig, info in (rigs or {}).items():
                out.append({"member": str(member), "rig": str(rig), "message": (info or {}).get("message") or "Calibration failed",
                            "at": (info or {}).get("at")})
        for sid, sub in (self.m.get("subs") or {}).items():
            if isinstance(sub, dict) and sub.get("recalibrate_error") and sub.get("status") == "accepted":
                out.append({"member": str(sub.get("member")), "rig": str(sub.get("rig") or "default"), "sub": sid,
                            "message": f"Recalibration failed: {sub['recalibrate_error']}", "at": None})
        return out

    def calibration_state(self) -> dict:
        """How calibrated the accepted lights are: {'accepted': n, 'by_kinds': {'bias,dark,flat': k, '': m}, ...}."""
        acc = [s for s in self.m["subs"].values() if s["status"] == "accepted"]
        by = {}
        for s in acc:
            key = ",".join(sorted(s.get("calibrated") or []))
            by[key] = by.get(key, 0) + 1
        cal = self.m.get("calibration") or {}

        def stale(s):  # a kept-raw light not yet redone with its member/rig's current masters
            info = (cal.get(s["member"]) or {}).get(s.get("rig")) or {}
            if s.get("full_on_arrival"):
                return False  # never redone on a rebuild (same rule as recalibrate's todo)
            return bool(info) and self._raw_path(s["id"]).exists() and s.get("masters_at") != info.get("generation")
        # which accepted lights still have a raw frame to re-calibrate from (the app offers re-calibration only for
        # those; the rest say "raw frames no longer available")
        raws: dict = {}
        cleared = self.frames_cleared()
        for s in acc:
            r = raws.setdefault(s["member"], {"available": 0, "deleted": 0, "disk_low": 0})
            if not cleared and self._raw_path(s["id"]).exists():
                r["available"] += 1
            elif s.get("raw") == "skipped_disk_low":
                r["disk_low"] += 1
            else:
                r["deleted"] += 1
        return {"accepted": len(acc), "by_kinds": by, "raw": raws, "frames_cleared": cleared,
                "fully_calibrated": sum(1 for s in acc if FULL_CAL <= set(s.get("calibrated") or [])),
                "errors": self.calibration_errors(),
                "failed": bool(self.calibration_errors()),
                "recalibrated": sum(1 for s in acc if s.get("recalibrated_at")),
                "stale": sum(1 for s in acc if stale(s)),
                "masters": {m: {r: {"generation": i.get("generation"), "notes": i.get("notes"),
                                    **({"skipped": i["skipped"]} if i.get("skipped") else {})} for r, i in rigs.items()}
                            for m, rigs in cal.items()},
                # Synthetic calibration (phases 1-3): dither, the per-rig toggle, and a before/after slot.
                # Real masters stay under "masters". master_synth_* is never recorded there.
                "autocal": autocal_block(self.m, self.root),
                "before_after": before_after_state(self.m, self.root)}
