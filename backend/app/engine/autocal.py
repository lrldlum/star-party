"""Synthetic calibration from a member's own lights, when they upload no flats, darks, or bias.

Real frames and library masters always win. Anything this module writes is named ``master_synth_*`` and is
never adopted as a real master (``master_bias``, ``master_dark``, ``master_flat``, ``master_darkflat``).

Phase 1: dither detector and the per-member, per-rig toggle (auto = on when that rig has no real calibration).
Phase 2: a synthetic pedestal (low percentile of star-masked pixels; the FITS OFFSET header is not ADU and
is not read) and, when the lights were dithered, a hot/cold map of pixels fixed in sensor coordinates.
Phase 3: a pre-debayer super-flat. A per-frame plane is removed because the sky gradient changes and the
vignetting does not. With a dither the dust-donut residual is kept. Without one, only the smooth vignetting
model is kept and ``warning`` is ``not_dithering``. Amp glow is additive and is not removed; that needs real darks.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

# A dither is a set of distinct sensor positions, not one recenter and not guiding drift.
# Offsets are where the sensor center moves under the align.py transform, not where the origin lands.
DITHER_MIN_FRAMES = 4
DITHER_MEDIAN_SHIFT_PX = 2.0
DITHER_MIN_POSITIONS = 3
DITHER_CLUSTER_PX = 2.0

REAL_MASTER_FILES = ("master_bias.fits", "master_dark.fits", "master_flat.fits", "master_darkflat.fits")
SYNTH_PREFIX = "master_synth_"

# Low percentile of star-masked pixels. High enough to ignore a few cold pixels, low enough that stars
# and hot pixels (already masked, and bright) cannot lift it. Not the FITS OFFSET card.
PEDESTAL_PERCENTILE = 10.0
HOT_SIGMA = 8.0
COLD_SIGMA = 8.0
# Local median that the persistence map subtracts, so vignetting (smooth, fixed in sensor coordinates)
# is not mistaken for a field of cold pixels. Wide enough that a single hot pixel does not move it.
PERSIST_MEDIAN = 9
GPU_BUDGET_BYTES = 2 * 1024**3
# The live stack builds the first synthetic flat once this many raw lights are in, then again every
# LiveParams.full_restack_every lights after that.
AUTOCAL_MIN_FRAMES = 16
DUST_SMOOTH_SIGMA = 2.0


def is_synthetic_master(name: str) -> bool:
    """True for files this feature writes. Library reuse must ignore them."""
    return Path(name).name.startswith(SYNTH_PREFIX)


def detect_dither(offsets) -> dict:
    """Classify a time-ordered list of sensor-center shifts, in pixels.

    ``dithering`` when there are at least ``DITHER_MIN_FRAMES`` lights and at least
    ``DITHER_MIN_POSITIONS`` places, separated by at least ``DITHER_MEDIAN_SHIFT_PX``.
    ASIAIR often dithers a few pixels and then sits for several frames, so the median
    step between neighbours can be ~0. Those dwells still count: the positions are taken
    over the whole set. A run of large steps (a dither every frame) counts too.
    Guiding drift is a walk of sub-threshold steps, so it stays ``not_dithering``, as does
    one recenter (only two places). Fewer than ``DITHER_MIN_FRAMES`` registrations is ``unknown``.
    """
    pts = [(float(p[0]), float(p[1])) for p in offsets]
    frames = len(pts)
    shifts = [float(np.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])) for i in range(frames - 1)]
    median = float(np.median(shifts)) if shifts else None
    positions, spread = _cluster_spread(pts, DITHER_CLUSTER_PX)
    jumps = sum(1 for step in shifts if step >= DITHER_MEDIAN_SHIFT_PX)
    # A steady walk (2 px every frame, always the same way) has many places and a large
    # median step, but it never turns around or comes back. That is guiding drift, not a dither.
    wandered = _turns_or_revisits(pts)
    settled = (positions >= DITHER_MIN_POSITIONS and spread >= DITHER_MEDIAN_SHIFT_PX
               and jumps >= max(2, positions - 1) and wandered)
    every_frame = (median is not None and median >= DITHER_MEDIAN_SHIFT_PX
                   and positions >= DITHER_MIN_POSITIONS and wandered)
    if frames < DITHER_MIN_FRAMES:
        status = "unknown"
    elif settled or every_frame:
        status = "dithering"
    else:
        status = "not_dithering"
    return {
        "status": status,
        "median_shift_px": None if median is None else round(median, 4),
        "positions": positions,
        "spread_px": round(spread, 4),
        "frames": frames,
    }


def sensor_shift(matrix, width: int | None = None, height: int | None = None) -> tuple[float, float]:
    """Where the sensor center lands, relative to itself, under an align.py transform.

    The translation column is where the origin lands. On a 6248×4176 frame a fraction of a
    degree of rotation swings that origin by many pixels while the center, which is what a
    dither moves, has barely moved. When the frame size is known the center is used.
    """
    a, b, tx = (float(matrix[0][0]), float(matrix[0][1]), float(matrix[0][2]))
    c, d, ty = (float(matrix[1][0]), float(matrix[1][1]), float(matrix[1][2]))
    if width and height and int(width) > 1 and int(height) > 1:
        cx, cy = (int(width) - 1) / 2.0, (int(height) - 1) / 2.0
        return (a * cx + b * cy + tx - cx, c * cx + d * cy + ty - cy)
    return (tx, ty)


def _turns_or_revisits(pts: list[tuple[float, float]]) -> bool:
    """True when the track changes direction, or a later frame returns to an earlier place.

    A colinear monotonic walk (every step the same way) is not a dither, even when each
    step is several pixels. Sub-pixel steps are ignored so a dwell's guiding noise does
    not look like a turn.
    """
    steps = []
    for i in range(len(pts) - 1):
        dx = pts[i + 1][0] - pts[i][0]
        dy = pts[i + 1][1] - pts[i][1]
        if dx * dx + dy * dy >= 0.25:
            steps.append((dx, dy))
    for a, b in zip(steps, steps[1:]):
        na = (a[0] * a[0] + a[1] * a[1]) ** 0.5
        nb = (b[0] * b[0] + b[1] * b[1]) ** 0.5
        if na < 1e-9 or nb < 1e-9:
            continue
        if (a[0] * b[0] + a[1] * b[1]) / (na * nb) < 0.5:
            return True
    for i in range(2, len(pts)):
        p = pts[i]
        for q in pts[:i - 1]:
            if (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 <= DITHER_CLUSTER_PX ** 2:
                return True
    return False


def _cluster_spread(pts: list[tuple[float, float]], tol: float) -> tuple[int, float]:
    """Greedy clusters, and the distance between the two farthest centres (0 if one place)."""
    clusters: list[list[tuple[float, float]]] = []
    for p in pts:
        placed = False
        for cluster in clusters:
            cx = sum(q[0] for q in cluster) / len(cluster)
            cy = sum(q[1] for q in cluster) / len(cluster)
            if float(np.hypot(p[0] - cx, p[1] - cy)) <= tol:
                cluster.append(p)
                placed = True
                break
        if not placed:
            clusters.append([p])
    centers = [(sum(q[0] for q in cluster) / len(cluster), sum(q[1] for q in cluster) / len(cluster))
               for cluster in clusters]
    spread = 0.0
    for i, a in enumerate(centers):
        for b in centers[i + 1:]:
            spread = max(spread, float(np.hypot(a[0] - b[0], a[1] - b[1])))
    return len(clusters), spread


def offsets_from_subs(subs: dict, member_id: str, rig: str) -> list[tuple[float, float]]:
    """Sensor-center shifts of one member's accepted lights on one rig, oldest first.

    align.py stores an affine that maps source pixels onto the reference. The shift used here is
    where the sensor center moves (``sensor_shift``), not the origin, so a small rotation of a
    6248×4176 frame is not mistaken for a dither. Without a frame size the translation column is used.
    """
    member_id = str(member_id)
    rows = []
    for sub in (subs or {}).values():
        if str(sub.get("member")) != member_id or sub.get("rig") != rig or sub.get("status") != "accepted":
            continue
        matrix = (sub.get("transform") or {}).get("matrix")
        if not matrix or len(matrix) < 2 or len(matrix[0]) < 3 or len(matrix[1]) < 3:
            continue
        header = sub.get("header") or {}
        dx, dy = sensor_shift(matrix, header.get("width"), header.get("height"))
        rows.append((str(sub.get("received_at") or ""), dx, dy))
    rows.sort()
    return [(x, y) for _t, x, y in rows]


def has_real_calibration(folder: Path | None, info: dict | None) -> bool:
    """True when this rig has a real bias, dark, flat, or flat dark (file or recorded master flag)."""
    if any((info or {}).get(k) for k in ("bias", "dark", "flat", "darkflat")):
        return True
    if folder is None:
        return False
    return any((folder / name).is_file() for name in REAL_MASTER_FILES)


def applied_picks(manifest: dict | None, member_id: str, rig: str) -> bool:
    """True when this rig's accepted lights were calibrated with saved picks."""
    for sub in ((manifest or {}).get("subs") or {}).values():
        if str(sub.get("member")) != str(member_id) or sub.get("rig") != rig:
            continue
        if sub.get("status") not in (None, "accepted"):
            continue
        kinds = {str(kind) for kind in (sub.get("calibrated") or [])}
        if kinds & {"bias", "dark", "flat", "darkflat"}:
            return True
    return False


def resolve_toggle(enabled, has_real: bool) -> dict:
    """``enabled`` is True (on), False (off), or None (auto: on when there is no real calibration).

    Real calibration wins even when the toggle is forced on. Synthetic files are then not applied.
    """
    if enabled is True:
        toggle = "on"
    elif enabled is False:
        toggle = "off"
    else:
        toggle = "auto"
    if has_real:
        reason, active = "real_calibration", False
    elif enabled is False:
        reason, active = "toggled_off", False
    elif enabled is True:
        reason, active = "toggled_on", True
    else:
        reason, active = "no_real_calibration", True
    return {"toggle": toggle, "active": active, "reason": reason, "has_real": has_real}


def rig_ids(manifest: dict, member_id: str) -> list[str]:
    """Rigs this member has lights, a toggle, or real calibration for."""
    member_id = str(member_id)
    found = set()
    for sub in (manifest.get("subs") or {}).values():
        if str(sub.get("member")) == member_id and sub.get("rig"):
            found.add(str(sub["rig"]))
    for rig in ((manifest.get("autocal") or {}).get(member_id) or {}):
        found.add(str(rig))
    for rig in ((manifest.get("calibration") or {}).get(member_id) or {}):
        found.add(str(rig))
    return sorted(found)


def rig_report(manifest: dict, member_id: str, rig: str, stack_root: Path | None = None) -> dict:
    """One rig's dither status and whether synthetic calibration may run. No pixels are read."""
    member_id = str(member_id)
    subs = manifest.get("subs") or {}
    info = ((manifest.get("calibration") or {}).get(member_id) or {}).get(rig) or {}
    stored = ((manifest.get("autocal") or {}).get(member_id) or {}).get(rig) or {}
    folder = None if stack_root is None else Path(stack_root) / "calib" / member_id / rig
    decision = resolve_toggle(stored.get("enabled", None) if "enabled" in stored else None,
                              has_real_calibration(folder, info) or applied_picks(manifest, member_id, rig))
    dither = detect_dither(offsets_from_subs(subs, member_id, rig))
    synth = stored.get("synthetic") or {}
    return {
        **decision,
        "dither": dither,
        "synthetic": {
            "bias": bool(synth.get("bias")),
            "flat": bool(synth.get("flat")),
            "hot_pixels": int(synth.get("hot_pixels") or 0),
            "warning": synth.get("warning"),
            "flat_mode": synth.get("flat_mode"),
        },
        "notes": list(stored.get("notes") or []),
    }


def autocal_block(manifest: dict, stack_root: Path | None = None) -> dict:
    """member -> rig -> rig_report, for calibration_state and the party payload."""
    members = set()
    for sub in (manifest.get("subs") or {}).values():
        if sub.get("member") is not None:
            members.add(str(sub["member"]))
    for mid in (manifest.get("autocal") or {}):
        members.add(str(mid))
    for mid in (manifest.get("calibration") or {}):
        members.add(str(mid))
    out = {}
    for mid in sorted(members):
        rigs = rig_ids(manifest, mid)
        if rigs:
            out[mid] = {rig: rig_report(manifest, mid, rig, stack_root) for rig in rigs}
    return out


def before_after_state(manifest: dict, stack_root: Path | None = None) -> dict:
    """Whether a before/after preview of synthetic calibration can be shown. The file is written when
    synthetic calibration is first applied (phase 3). The UI is later; the state is here now."""
    info = manifest.get("before_autocal") or {}
    available = bool(stack_root and (Path(stack_root) / "outputs" / "before_autocal.png").is_file())
    return {
        "available": available,
        "version": info.get("version"),
        "member": info.get("member"),
        "rig": info.get("rig"),
        "at": info.get("at"),
        "kinds": list(info.get("kinds") or []),
    }


def strip_rows(width: int, pixels: int | None = None) -> int:
    """Row count of one combine() strip. Same bound the real master builder uses."""
    from .calibration import COMBINE_STRIP_PIXELS
    budget = COMBINE_STRIP_PIXELS if pixels is None else pixels
    return max(1, int(budget) // max(1, int(width)))


def strip_working_set(n_frames: int, shape: tuple[int, int], bytes_per: int = 4) -> int:
    """Bytes for one strip stacked across ``n_frames`` (the cube that is never the whole frame).

    An 89-frame ASI2600 (4176 x 6248) strip is about 0.7 GB, under ``GPU_BUDGET_BYTES``. The synthetic
    path stays on the CPU and never allocates that cube on the GPU."""
    _h, w = shape
    return int(n_frames) * strip_rows(w) * int(w) * int(bytes_per)


def star_mask(frame: np.ndarray, cfa: bool = True) -> np.ndarray:
    """True on stars and a one-pixel halo. An isolated hot pixel does not light its neighbours, so the
    local median stays at the sky and the pixel is not masked."""
    from scipy.ndimage import binary_dilation, median_filter

    data = np.asarray(frame, np.float32)
    eq = np.array(data, dtype=np.float32, copy=True)
    use_cfa = bool(cfa) and data.shape[0] >= 2 and data.shape[1] >= 2
    if use_cfa:
        for r in range(2):
            for c in range(2):
                cell = eq[r::2, c::2]
                m = float(np.median(cell))
                if m > 0:
                    eq[r::2, c::2] = cell / m
    else:
        m = float(np.median(eq))
        if m > 0:
            eq /= m
    med = median_filter(eq, size=3, mode="nearest")
    level = float(np.median(med))
    mad = 1.4826 * float(np.median(np.abs(med - level))) or 1e-6
    return binary_dilation(med > level + 4.0 * mad, iterations=1)


def _frame_array(frame) -> np.ndarray:
    if hasattr(frame, "load"):
        return np.asarray(frame.load(), np.float32)
    return np.asarray(frame, np.float32)


def pedestal_adu(frames, cfa: bool = True, percentile: float = PEDESTAL_PERCENTILE) -> float:
    """Sensor offset in ADU: the low percentile of pixels that are not stars, median across frames.

    One frame at a time. No FITS header is read; ``OFFSET`` is not ADU."""
    if percentile <= 0 or percentile >= 50:
        raise ValueError("pedestal percentile must be a low percentile below 50")
    vals = []
    for frame in frames:
        data = _frame_array(frame)
        mask = star_mask(data, cfa=cfa)
        sky = data[~mask]
        sky = sky[np.isfinite(sky)]
        if sky.size < 16:
            continue
        vals.append(float(np.percentile(sky, percentile)))
    if not vals:
        raise ValueError("no sky pixels for a synthetic pedestal")
    return float(np.median(vals))


def _highpass(band: np.ndarray, cfa: bool) -> np.ndarray:
    """Pixel minus a wide local median. Smooth vignetting cancels; a hot pixel does not."""
    from scipy.ndimage import median_filter

    band = np.asarray(band, np.float32)
    if not cfa or band.shape[0] < 2 or band.shape[1] < 2:
        return band - median_filter(band, size=PERSIST_MEDIAN, mode="nearest")
    out = np.empty_like(band)
    size = max(3, PERSIST_MEDIAN // 2)
    for r in range(2):
        for c in range(2):
            cell = band[r::2, c::2]
            out[r::2, c::2] = cell - median_filter(cell, size=size, mode="nearest")
    return out


def persistence_mask(frames, cfa: bool = True, hot_sigma: float = HOT_SIGMA,
                     cold_sigma: float = COLD_SIGMA) -> np.ndarray:
    """Pixels that are hot or cold in sensor coordinates across dithered frames.

    Stars move, so a star is bright in only a few frames and drops out of the cross-frame median.
    A hot pixel is bright in every frame. Computed in row strips: the frames are never stacked whole
    (an 89 x 26 MP cube is several times the memory budget)."""
    from .integrate import nanmedian0

    if not frames:
        raise ValueError("no frames for a hot-pixel map")
    shape = tuple(frames[0].shape)
    h, w = int(shape[0]), int(shape[1])
    use_cfa = bool(cfa) and h >= 2 and w >= 2
    rows = strip_rows(w)
    halo = PERSIST_MEDIAN
    med = np.empty((h, w), np.float32)
    for y0 in range(0, h, rows):
        y1 = min(h, y0 + rows)
        a0 = max(0, y0 - halo)
        a1 = min(h, y1 + halo)
        planes = []
        for frame in frames:
            band = np.asarray(frame[a0:a1], np.float32)
            hp = _highpass(band, use_cfa)
            sm = star_mask(band, cfa=use_cfa)
            hp = np.where(sm, np.nan, hp)
            planes.append(hp[y0 - a0:y0 - a0 + (y1 - y0)])
        med[y0:y1] = nanmedian0(np.stack(planes, axis=0))
    return _sigma_mask(med, use_cfa, hot_sigma, cold_sigma)


def _sigma_mask(med: np.ndarray, cfa: bool, hot_sigma: float, cold_sigma: float) -> np.ndarray:
    hot = np.zeros(med.shape, dtype=bool)
    cold = np.zeros(med.shape, dtype=bool)
    cells = [(r, c) for r in range(2) for c in range(2)] if cfa else [(0, 0)]
    for r, c in cells:
        sl = med[r::2, c::2] if cfa else med
        finite = np.isfinite(sl)
        if int(finite.sum()) < 16:
            continue
        center = float(np.median(sl[finite]))
        sigma = 1.4826 * float(np.median(np.abs(sl[finite] - center)))
        sigma = max(sigma, 1e-3)
        hi = sl > center + hot_sigma * sigma
        lo = sl < center - cold_sigma * sigma
        if cfa:
            hot[r::2, c::2] = hi
            cold[r::2, c::2] = lo
        else:
            hot = hi
            cold = lo
    return hot | cold


def _detilt_adu(frame, cfa: bool) -> np.ndarray:
    """Subtract the fitted plane's tilt and leave the ADU level. The sky gradient comes out; the offset stays."""
    data = _frame_array(frame)
    coefs = _tilt_and_level(frame, 0.0, cfa)
    h, w = data.shape
    ys = ((np.arange(h) - (h - 1) / 2.0) / (h / 2.0)).astype(np.float32)
    xs = ((np.arange(w) - (w - 1) / 2.0) / (w / 2.0)).astype(np.float32)
    if not (cfa and len(coefs) == 4):
        b, c, _level = coefs[0]
        return (data - (c * ys[:, None] + b * xs[None, :])).astype(np.float32)
    out = data.copy()
    i = 0
    tilt = None
    for r in range(2):
        for col in range(2):
            b, c, _level = coefs[i]
            i += 1
            if tilt is None:
                tilt = c * ys[:, None] + b * xs[None, :]
            else:
                tilt = c * ys[:, None] + b * xs[None, :]
            out[r::2, col::2] = data[r::2, col::2] - tilt[r::2, col::2]
    return out.astype(np.float32)


def calibration_pedestal(frames, cfa: bool = True) -> float:
    """ADU offset used before the synthetic flat.

    A low percentile of a flat field is the offset. On a vignetted field that percentile sits on the
    dark corner (offset plus sky), and subtracting it crushes the corners. When the lights show a real
    illumination pattern, fit the offset from that pattern (``estimate_pedestal``) and keep the result
    only when it is below the percentile. The FITS OFFSET header is not read.
    """
    from .calibration import combine, estimate_pedestal, normalize_flat

    low = pedestal_adu(frames, cfa=cfa)
    try:
        views = [gradient_removed(f, 0.0, cfa=cfa) for f in frames]
        use_cfa = bool(cfa) and frames[0].shape[0] >= 2 and frames[0].shape[1] >= 2
        rough = normalize_flat(combine(views), bayer=use_cfa)
    except (ValueError, FloatingPointError):
        return low
    # A flat field's rough "flat" is noise. The low percentile is the offset then. A real
    # illumination pattern spreads the rough flat by a few percent or more.
    if float(np.percentile(rough, 95) - np.percentile(rough, 5)) < 0.03:
        return low
    stride = 1 if int(np.prod(frames[0].shape)) < 500_000 else 4
    fitted = []
    for frame in frames:
        cleaned = _detilt_adu(frame, cfa)
        est = estimate_pedestal(cleaned, rough, bayer=bool(cfa), stride=stride)
        if est.get("ok") and float(est.get("adu") or 0) > 0:
            fitted.append(float(est["adu"]))
    if not fitted:
        return low
    return float(min(max(float(np.median(fitted)), 0.0), low))


def autocal_due(n_frames: int, every: int, built_frames: int | None, minimum: int = AUTOCAL_MIN_FRAMES) -> bool:
    """True when the live path should (re)build synthetic calibration.

    First build at ``minimum`` lights (16). After that, every ``every`` lights (the stack's
    ``full_restack_every``). A count that was already built is not built again."""
    n = int(n_frames)
    if n < minimum:
        return False
    if built_frames is not None and int(built_frames) == n:
        return False
    return (n - minimum) % max(1, int(every)) == 0


def _tilt_and_level(frame, pedestal: float, cfa: bool) -> list[tuple[float, float, float]]:
    """Per CFA cell, ``(tilt_x, tilt_y, level)`` of ``frame - pedestal``.

    ``x`` and ``y`` are in [-1, 1] across the full frame. The tilt is the additive sky gradient.
    The level is the mean sky, which still carries vignetting. Stars are left out of the fit.
    """
    data = _frame_array(frame)
    residual = data - np.float32(pedestal)
    mask = star_mask(data, cfa=cfa)
    h, w = residual.shape
    xs = ((np.arange(w) - (w - 1) / 2.0) / (w / 2.0)).astype(np.float32)
    ys = ((np.arange(h) - (h - 1) / 2.0) / (h / 2.0)).astype(np.float32)
    cells = [(0, 0)] if not (cfa and h >= 2 and w >= 2) else [(r, c) for r in range(2) for c in range(2)]
    coefs = []
    for r, c in cells:
        if len(cells) == 1:
            pix, sm = residual, mask
            YY, XX = np.meshgrid(ys, xs, indexing="ij")
        else:
            pix = residual[r::2, c::2]
            sm = mask[r::2, c::2]
            YY, XX = np.meshgrid(ys[r::2], xs[c::2], indexing="ij")
        step = 4
        vv = pix[::step, ::step].ravel()
        ok = np.isfinite(vv) & ~sm[::step, ::step].ravel()
        xx = XX[::step, ::step].ravel()
        yy = YY[::step, ::step].ravel()
        if int(ok.sum()) < 12:
            level = float(np.nanmedian(vv)) if np.isfinite(vv).any() else 1.0
            coefs.append((0.0, 0.0, level if abs(level) > 1e-3 else 1.0))
            continue
        A = np.column_stack([np.ones(int(ok.sum())), xx[ok], yy[ok]])
        v = vv[ok].astype(np.float64)
        keep = np.ones(v.size, dtype=bool)
        coef = np.linalg.lstsq(A, v, rcond=None)[0]
        for _ in range(3):
            res = v - A @ coef
            mad = 1.4826 * float(np.median(np.abs(res[keep] - np.median(res[keep])))) or 1e-6
            new = np.abs(res) < 3.5 * mad
            if int(new.sum()) < 12 or bool(np.array_equal(new, keep)):
                break
            keep = new
            coef = np.linalg.lstsq(A[keep], v[keep], rcond=None)[0]
        coefs.append((float(coef[1]), float(coef[2]), float(coef[0])))
    return coefs


class GradientRemoved:
    """``(frame - pedestal - tilt) / level``, stars set to NaN. Row slices only, so combine() stays strip-wise."""

    def __init__(self, frame, pedestal: float, coefs: list[tuple[float, float, float]], cfa: bool):
        self._f = frame
        self.shape = tuple(int(x) for x in frame.shape)
        self.ndim = 2
        self.pedestal = float(pedestal)
        self.coefs = coefs
        self.cfa = bool(cfa) and len(coefs) == 4

    def __getitem__(self, sl):
        if isinstance(sl, tuple):
            band = self.__getitem__(sl[0])
            return band if len(sl) == 1 else band[sl[1]]
        if not isinstance(sl, slice):
            raise TypeError("gradient-removed frames are read in row slices")
        y0, y1, step = sl.indices(self.shape[0])
        if step != 1:
            raise TypeError("gradient-removed frames are read in contiguous row slices")
        band = np.asarray(self._f[y0:y1], np.float32)
        corrected = self._apply(band, y0)
        return np.where(star_mask(band, cfa=self.cfa), np.nan, corrected)

    def _apply(self, band: np.ndarray, y0: int) -> np.ndarray:
        h, w = self.shape
        ys = ((np.arange(y0, y0 + band.shape[0]) - (h - 1) / 2.0) / (h / 2.0)).astype(np.float32)
        xs = ((np.arange(w) - (w - 1) / 2.0) / (w / 2.0)).astype(np.float32)
        corr = band - np.float32(self.pedestal)
        if not self.cfa:
            b, c, level = self.coefs[0]
            level = level if abs(level) > 1e-3 else 1.0
            tilt = c * ys[:, None] + b * xs[None, :]
            return ((corr - tilt) / np.float32(level)).astype(np.float32)
        out = np.empty_like(corr)
        i = 0
        for r in range(2):
            for col in range(2):
                b, c, level = self.coefs[i]
                i += 1
                level = level if abs(level) > 1e-3 else 1.0
                tilt = c * ys[:, None] + b * xs[None, :]
                piece = (corr - tilt) / np.float32(level)
                start = (r - (y0 % 2)) % 2
                out[start::2, col::2] = piece[start::2, col::2]
        return out.astype(np.float32)


def gradient_removed(frame, pedestal: float, cfa: bool = True) -> GradientRemoved:
    """One light with its own sky gradient taken off, normalized by its sky level. Vignetting and dust stay."""
    return GradientRemoved(frame, float(pedestal), _tilt_and_level(frame, float(pedestal), cfa), cfa)


def _radial_flat(image: np.ndarray, cfa: bool) -> np.ndarray:
    """Smooth vignetting from ``stretch._radial_terms``, per CFA cell, in full-frame coordinates.

    Points well below the fit (a dust donut) are rejected, so the model does not swallow the donut.
    """
    from .stretch import _radial_terms

    h, w = image.shape
    out = np.empty((h, w), np.float32)
    cells = [(0, 0)] if not (cfa and h >= 2 and w >= 2) else [(r, c) for r in range(2) for c in range(2)]
    for r, c in cells:
        if len(cells) == 1:
            ys_i, xs_i, sl = np.arange(h), np.arange(w), image
        else:
            ys_i, xs_i, sl = np.arange(r, h, 2), np.arange(c, w, 2), image[r::2, c::2]
        step = max(1, int(max(sl.shape) / 40))
        yy = ((ys_i[::step] + 0.5) - h / 2.0) / (w / 2.0)
        xx = ((xs_i[::step] + 0.5) - w / 2.0) / (w / 2.0)
        YY, XX = np.meshgrid(yy, xx, indexing="ij")
        sample = np.asarray(sl[::step, ::step], np.float64)
        # meshgrid can be one row short of a non-divisible sample; crop to the common shape
        common = (min(sample.shape[0], YY.shape[0]), min(sample.shape[1], YY.shape[1]))
        sample, YY, XX = sample[:common[0], :common[1]], YY[:common[0], :common[1]], XX[:common[0], :common[1]]
        vv, xs, ys = sample.ravel(), XX.ravel(), YY.ravel()
        ok = np.isfinite(vv) & (vv > 0.05)
        if int(ok.sum()) < 12:
            fill = float(np.nanmedian(sl)) if np.isfinite(sl).any() else 1.0
            if len(cells) == 1:
                out[:] = fill
            else:
                out[r::2, c::2] = fill
            continue
        A = np.stack(_radial_terms(ys[ok], xs[ok]), axis=1)
        v = vv[ok]
        keep = np.ones(v.size, dtype=bool)
        coef = np.linalg.lstsq(A, v, rcond=None)[0]
        for _ in range(4):
            res = v - A @ coef
            sd = 1.4826 * float(np.median(np.abs(res[keep]))) or 1e-6
            new = (res > -2.0 * sd) & (res < 3.5 * sd)
            if int(new.sum()) < A.shape[1] + 4 or bool(np.array_equal(new, keep)):
                break
            keep = new
            coef = np.linalg.lstsq(A[keep], v[keep], rcond=None)[0]
        YY, XX = np.meshgrid(((ys_i + 0.5) - h / 2.0) / (w / 2.0), ((xs_i + 0.5) - w / 2.0) / (w / 2.0), indexing="ij")
        terms = _radial_terms(YY, XX)
        model = sum(float(coef[i]) * terms[i] for i in range(len(terms))).astype(np.float32)
        if len(cells) == 1:
            out[:] = model
        else:
            out[r::2, c::2] = model
    fill = float(np.nanmedian(out)) if np.isfinite(out).any() else 1.0
    return np.where(np.isfinite(out) & (out > 0.05), out, fill).astype(np.float32)


def superflat(frames, pedestal: float, cfa: bool = True, keep_dust: bool = True) -> np.ndarray:
    """Master flat from the lights, before debayer.

    Each frame loses its own plane (the sky gradient, which changes) and is normalized. ``combine``
    sigma-clips them in row strips, so an 89 x 26 MP cube is never allocated. A radial model
    (``stretch._radial_terms``) is the vignetting. With a dither, the dust-donut residual of that
    model is kept. Without one, pass ``keep_dust=False``: only the smooth vignetting is safe, because
    dust and leftover stars are fixed in sensor coordinates too.

    Amp glow is not in this flat. It is additive, and a flat only divides. Real darks are required.
    """
    from scipy.ndimage import gaussian_filter

    from .calibration import combine, normalize_flat

    if not frames:
        raise ValueError("no frames for a synthetic flat")
    views = [gradient_removed(f, pedestal, cfa=cfa) for f in frames]
    combined = combine(views)
    radial = _radial_flat(combined, cfa)
    if keep_dust:
        ratio = combined / np.maximum(radial, 1e-3)
        ratio = np.where(np.isfinite(ratio) & (ratio > 0.05), ratio, 1.0).astype(np.float32)
        flat = np.maximum(radial, 1e-3) * gaussian_filter(ratio, DUST_SMOOTH_SIGMA)
    else:
        flat = radial
    use_cfa = bool(cfa) and flat.shape[0] >= 2 and flat.shape[1] >= 2
    return normalize_flat(np.asarray(flat, np.float32), bayer=use_cfa)


def member_activity(manifest: dict, member_id: str, stack_root: Path | None = None) -> dict:
    """One line for the party member list: dithering if any of their rigs is, active if any may run."""
    rigs = rig_ids(manifest, member_id)
    if not rigs:
        return {"active": False, "dither": "unknown", "warning": None}
    reports = [rig_report(manifest, member_id, rig, stack_root) for rig in rigs]
    statuses = [r["dither"]["status"] for r in reports]
    if "dithering" in statuses:
        dither = "dithering"
    elif "not_dithering" in statuses:
        dither = "not_dithering"
    else:
        dither = "unknown"
    warning = next((r["synthetic"]["warning"] for r in reports if r["synthetic"].get("warning")), None)
    return {"active": any(r["active"] for r in reports), "dither": dither, "warning": warning}
