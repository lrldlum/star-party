"""Lightweight pre-stack quality gate for live lights.

Runs after star detection and the existing ``assess()`` checks, and before a
frame is registered or folded into the stack. Three cheap tests:

* ``high_hfr`` — star HFR (half-flux radius) is badly worse than this rig's
  rolling session median, or above a hard pixel cap (defocus / bloated stars).
* ``low_star_count`` — detected stars drop sharply below the rig's session
  baseline (cloud, tree, dew, or a slipped cover).
* ``satellite_trail`` — a bright, thin, linear streak crosses a large part of
  the frame (satellite or airplane).

Rejected frames keep a machine code (``reject_code``) and a human-readable
``reason`` so the host UI can show accepted vs rejected counts. The host can
turn the gate or any check off, or override one rejected sub, without
changing the rest of the live stacker.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import sep
from scipy.ndimage import gaussian_filter, rotate

from .stars import StarList, luminance

HIGH_HFR = "high_hfr"
LOW_STAR_COUNT = "low_star_count"
SATELLITE_TRAIL = "satellite_trail"
GATE_CODES = (HIGH_HFR, LOW_STAR_COUNT, SATELLITE_TRAIL)

DEFAULT_HFR_REL = 1.6
DEFAULT_HFR_CAP_PX = 8.0
DEFAULT_STAR_REL = 0.50
DEFAULT_MIN_BASELINE = 3
DEFAULT_BASELINE_WINDOW = 20
SATELLITE_MODES = ("reject", "flag", "off")

# Trail detector: downsample so a 26 MP frame stays cheap, then search angles.
_TRAIL_MAX_EDGE = 480
_TRAIL_ANGLE_STEP = 5
_TRAIL_MIN_SPAN = 0.28
_TRAIL_MIN_THIN = 1.55
_TRAIL_MAX_SKY_DIFF = 20.0
_TRAIL_SIGMA = 6.0


@dataclass
class GateConfig:
    enabled: bool = True
    hfr: bool = True
    star_count: bool = True
    satellite: str = "reject"  # reject | flag | off
    hfr_rel: float = DEFAULT_HFR_REL
    hfr_cap_px: float = DEFAULT_HFR_CAP_PX
    star_rel: float = DEFAULT_STAR_REL
    min_baseline: int = DEFAULT_MIN_BASELINE
    baseline_window: int = DEFAULT_BASELINE_WINDOW

    @classmethod
    def from_live(cls, live) -> "GateConfig":
        sat = str(getattr(live, "quality_gate_satellite", "reject") or "reject").strip().lower()
        if sat not in SATELLITE_MODES:
            sat = "reject"
        return cls(
            enabled=bool(getattr(live, "quality_gate", True)),
            hfr=bool(getattr(live, "quality_gate_hfr", True)),
            star_count=bool(getattr(live, "quality_gate_stars", True)),
            satellite=sat,
            hfr_rel=float(getattr(live, "quality_gate_hfr_rel", DEFAULT_HFR_REL) or DEFAULT_HFR_REL),
            hfr_cap_px=float(getattr(live, "quality_gate_hfr_cap_px", DEFAULT_HFR_CAP_PX) or DEFAULT_HFR_CAP_PX),
            star_rel=float(getattr(live, "quality_gate_star_rel", DEFAULT_STAR_REL) or DEFAULT_STAR_REL),
            min_baseline=int(getattr(live, "quality_gate_min_baseline", DEFAULT_MIN_BASELINE) or DEFAULT_MIN_BASELINE),
        )


@dataclass
class GateBaseline:
    n: int = 0
    hfr_px: float | None = None
    star_count: float | None = None


@dataclass
class TrailHit:
    found: bool
    span: float = 0.0
    thin: float = 0.0
    angle_deg: float = 0.0
    sky_diff: float = 0.0

    def to_dict(self) -> dict:
        return {
            "found": self.found,
            "span": round(self.span, 3),
            "thin": round(self.thin, 2),
            "angle_deg": round(self.angle_deg, 1),
            "sky_diff": round(self.sky_diff, 2),
        }


@dataclass
class GateDecision:
    accept: bool
    code: str | None = None
    reason: str | None = None
    flag: bool = False
    hfr_px: float | None = None
    star_count: int = 0
    trail: TrailHit | None = None
    baseline: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "accept": self.accept,
            "code": self.code,
            "reason": self.reason,
            "flag": self.flag,
            "hfr_px": None if self.hfr_px is None else round(float(self.hfr_px), 3),
            "star_count": int(self.star_count),
            "trail": None if self.trail is None else self.trail.to_dict(),
            "baseline": dict(self.baseline),
        }


def measure_hfr(image: np.ndarray, stars: StarList, radius_px: float = 12.0) -> float | None:
    """Median half-flux radius of the brighter detections, in pixels of ``image``.

    Uses ``sep.flux_radius`` on the already-detected star list so the live
    stacker does not run a second source extraction. A fixed aperture keeps
    defocused stars from shrinking the measurement the way a FWHM-scaled
    aperture would.
    """
    if stars is None or len(stars) < 3:
        return None
    data = np.ascontiguousarray(luminance(image) if image.ndim == 3 else image, dtype=np.float32)
    finite = np.isfinite(data)
    if not finite.all():
        fill = float(np.nanmedian(data)) if finite.any() else 0.0
        data = np.ascontiguousarray(np.where(finite, data, fill), dtype=np.float32)
    try:
        bkg = sep.Background(data, bw=64, bh=64, fw=3, fh=3)
        resid = np.ascontiguousarray(data - bkg.back(), dtype=np.float32)
    except Exception:
        return None
    n = min(len(stars), max(8, len(stars) // 2))
    x = np.asarray(stars.x[:n], dtype=np.float64)
    y = np.asarray(stars.y[:n], dtype=np.float64)
    r = np.full(n, float(radius_px), dtype=np.float64)
    try:
        rr, flag = sep.flux_radius(resid, x, y, r, 0.5, subpix=5)
    except Exception:
        return None
    good = (flag == 0) & np.isfinite(rr) & (rr > 0)
    if not good.any():
        return None
    return float(np.median(rr[good]))


def detect_satellite_trail(image: np.ndarray) -> TrailHit:
    """Find a bright thin streak that spans a large fraction of the frame.

    The luminance is downsampled, high-passed, and rotated through 0–180°. A
    hit needs a long run of bright pixels on one row, a thin profile versus
    rows a few pixels away, and similar sky on both sides of the line so a
    cloud edge is not mistaken for a satellite.
    """
    lum = np.asarray(luminance(image) if np.asarray(image).ndim == 3 else image, dtype=np.float32)
    if lum.ndim != 2 or min(lum.shape) < 32:
        return TrailHit(False)
    h, w = lum.shape
    step = max(1, int(np.ceil(max(h, w) / _TRAIL_MAX_EDGE)))
    small = lum[::step, ::step]
    sh, sw = small.shape
    finite = np.isfinite(small)
    if not finite.all():
        fill = float(np.nanmedian(small)) if finite.any() else 0.0
        small = np.where(finite, small, fill).astype(np.float32)
    hp = small - gaussian_filter(small, 1.6)
    flat = hp.ravel()
    med = float(np.median(flat))
    cut = float(np.percentile(np.abs(flat - med), 99.0))
    core = flat[np.abs(flat - med) <= max(cut, 1e-6)]
    mad = float(1.4826 * np.median(np.abs(core - np.median(core)))) if core.size else 0.0
    if mad <= 0:
        mad = float(np.std(core) or 1.0)
    thr = _TRAIL_SIGMA * mad
    best = TrailHit(False)
    best_key = (False, 0.0, 0.0)
    for ang in range(0, 180, _TRAIL_ANGLE_STEP):
        rot_hp = rotate(hp, ang, reshape=False, order=1, mode="nearest")
        rot_im = rotate(small, ang, reshape=False, order=1, mode="nearest")
        hits = rot_hp > thr
        counts = hits.sum(axis=1).astype(np.float64)
        if counts.size == 0 or float(counts.max()) <= 0:
            continue
        peak_i = int(np.argmax(counts))
        band = hits[max(0, peak_i - 2):min(len(counts), peak_i + 3)].any(axis=0)
        span = float(band.mean())
        far = []
        for d in (6, 7, 8, 9, 10):
            if peak_i - d >= 0:
                far.append(counts[peak_i - d])
            if peak_i + d < len(counts):
                far.append(counts[peak_i + d])
        far_m = float(np.median(far)) if far else 0.0
        thin = float(counts[max(0, peak_i - 1):peak_i + 2].max()) / (far_m + 1.0)
        above = rot_im[max(0, peak_i - 14):max(1, peak_i - 6)]
        below = rot_im[min(sh - 1, peak_i + 7):min(sh, peak_i + 15)]
        if above.size and below.size:
            sky_diff = abs(float(np.median(above)) - float(np.median(below))) / mad
        else:
            sky_diff = 99.0
        found = span >= _TRAIL_MIN_SPAN and thin >= _TRAIL_MIN_THIN and sky_diff <= _TRAIL_MAX_SKY_DIFF
        key = (found, span, thin)
        if key > best_key:
            best_key = key
            best = TrailHit(found, span, thin, float(ang), float(sky_diff))
    return best


def rig_baseline(subs: dict, member: str, rig: str, window: int = DEFAULT_BASELINE_WINDOW,
                 channel: str | None = None) -> GateBaseline:
    """Rolling median HFR and star count of this member/rig's accepted lights.

    When ``channel`` is set, only that filter is used. Narrowband frames
    naturally show fewer stars than broadband ones on the same rig, so a
    mixed-filter baseline would reject good Ha lights as clouds.
    """
    rows = []
    for rec in (subs or {}).values():
        if rec.get("status") != "accepted":
            continue
        if str(rec.get("member")) != str(member) or str(rec.get("rig") or "default") != str(rig or "default"):
            continue
        if channel is not None and rec.get("channel") not in (None, channel):
            continue
        q = rec.get("quality") or {}
        hfr = q.get("hfr_px")
        if hfr is None and q.get("fwhm_px"):
            hfr = 0.5 * float(q["fwhm_px"])
        n = q.get("star_count")
        rows.append((rec.get("received_at") or "", hfr, n))
    rows.sort(key=lambda r: r[0])
    rows = rows[-max(1, int(window)):]
    hfrs = [float(h) for _, h, _ in rows if h is not None and float(h) > 0]
    counts = [int(n) for _, _, n in rows if n is not None]
    return GateBaseline(
        n=len(rows),
        hfr_px=float(np.median(hfrs)) if hfrs else None,
        star_count=float(np.median(counts)) if counts else None,
    )


def evaluate(
    image: np.ndarray,
    stars: StarList,
    *,
    baseline: GateBaseline | None = None,
    config: GateConfig | None = None,
    hfr_px: float | None = None,
) -> GateDecision:
    """Decide whether a light may enter the live stack.

    ``image`` is the debayered (or mono) frame already used for star detection.
    ``stars`` is the matching ``detect_stars`` result. Pass a precomputed
    ``hfr_px`` to skip the flux-radius pass.
    """
    cfg = config or GateConfig()
    n = 0 if stars is None else len(stars)
    hfr = hfr_px if hfr_px is not None else measure_hfr(image, stars)
    base = baseline or GateBaseline()
    decision = GateDecision(
        accept=True,
        hfr_px=hfr,
        star_count=n,
        baseline={"n": base.n, "hfr_px": base.hfr_px, "star_count": base.star_count},
    )
    if not cfg.enabled:
        return decision

    if cfg.satellite != "off":
        trail = detect_satellite_trail(image)
        decision.trail = trail
        if trail.found:
            reason = (
                f"{SATELLITE_TRAIL}: bright linear streak across {trail.span:.0%} of the frame"
            )
            if cfg.satellite == "flag":
                decision.flag = True
                decision.code = SATELLITE_TRAIL
                decision.reason = reason
            else:
                decision.accept = False
                decision.code = SATELLITE_TRAIL
                decision.reason = reason
                return decision

    if cfg.hfr and hfr is not None and hfr > 0:
        limit = float(cfg.hfr_cap_px)
        relative = None
        if base.n >= cfg.min_baseline and base.hfr_px:
            relative = float(cfg.hfr_rel) * float(base.hfr_px)
            limit = min(limit, relative) if limit > 0 else relative
        if hfr > limit:
            decision.accept = False
            decision.code = HIGH_HFR
            vs = (
                f"session median {base.hfr_px:.2f} px × {cfg.hfr_rel:.2f}"
                if relative is not None
                else f"cap {cfg.hfr_cap_px:.2f} px"
            )
            decision.reason = f"{HIGH_HFR}: star HFR {hfr:.2f} px exceeds {vs} (limit {limit:.2f} px)"
            return decision

    if cfg.star_count and base.n >= cfg.min_baseline and base.star_count:
        floor = float(cfg.star_rel) * float(base.star_count)
        if n < floor:
            decision.accept = False
            decision.code = LOW_STAR_COUNT
            decision.reason = (
                f"{LOW_STAR_COUNT}: {n} stars is below {cfg.star_rel:.0%} of the session "
                f"baseline ({base.star_count:.0f})"
            )
            return decision

    return decision
