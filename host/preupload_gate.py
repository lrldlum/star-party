"""Client-side pre-upload quality gate for light frames.

Runs on the capturing device (guest uploader, host ASIAIR/folder ingest, and
the same thresholds as the phone/web gate) *before* a light is sent over the
network. Reuses ``assess()`` and ``frame_gate.evaluate()`` so reject codes stay
aligned with the live stack:

* ``few_stars`` / ``low_star_count`` — blank, cloudy, or a sharp star-count drop
* ``trail`` / ``satellite_trail`` — elongated stars or a satellite streak
* ``high_hfr`` / ``unresolved`` — defocused or bloated stars
* sky-background spike versus the local rolling baseline (clouds)

Calibration frames (dark, flat, bias, dark-flat) always pass. Source files are
only read: this module never writes or deletes a path, and never touches an
ASIAIR share.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

CALIBRATION_TYPES = frozenset({"dark", "flat", "bias", "darkflat", "dark_flat", "flatdark"})
SKIP_PREFIX = "Skipped before upload: "
MIN_ANALYZE_EDGE = 32
SKY_SPIKE_REL = 2.5

# Human labels shown next to the skip count. Codes stay the server's.
REASON_LABELS = {
    "few_stars": "clouds / low star count",
    "low_star_count": "clouds / low star count",
    "trail": "star trails",
    "satellite_trail": "star trails",
    "high_hfr": "defocused / high HFR",
    "unresolved": "defocused / high HFR",
    "sky_spike": "clouds / low star count",
}


def is_calibration(frame_type: str | None) -> bool:
    kind = str(frame_type or "light").strip().lower().replace("-", "").replace("_", "")
    return kind in {"dark", "flat", "bias", "darkflat", "flatdark"}


def skip_message(code: str | None, detail: str | None = None) -> str:
    label = REASON_LABELS.get(str(code or ""), "low quality")
    text = f"{SKIP_PREFIX}{label}"
    if detail:
        return f"{text} ({detail})"
    return text


def gate_enabled_from(config: dict | None = None, default: bool = True) -> bool:
    env = os.environ.get("STARPARTY_PREUPLOAD_GATE")
    if env is not None and str(env).strip() != "":
        return str(env).strip().lower() not in {"0", "false", "off", "no"}
    if not isinstance(config, dict):
        return default
    if "preupload_gate" in config:
        return bool(config.get("preupload_gate"))
    nested = config.get("uploader") if isinstance(config.get("uploader"), dict) else {}
    if "preupload_gate" in nested:
        return bool(nested.get("preupload_gate"))
    return default


@dataclass
class PreuploadDecision:
    accept: bool
    code: str | None = None
    reason: str | None = None
    skip_message: str | None = None
    star_count: int = 0
    hfr_px: float | None = None
    fwhm_px: float | None = None
    eccentricity: float | None = None
    sky_median: float | None = None
    skipped_analysis: bool = False
    metrics: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "accept": self.accept,
            "code": self.code,
            "reason": self.reason,
            "skip_message": self.skip_message,
            "star_count": self.star_count,
            "hfr_px": self.hfr_px,
            "fwhm_px": self.fwhm_px,
            "eccentricity": self.eccentricity,
            "sky_median": self.sky_median,
            "skipped_analysis": self.skipped_analysis,
        }


@dataclass
class _Baseline:
    n: int = 0
    hfr_px: float | None = None
    star_count: float | None = None
    sky_median: float | None = None
    hfrs: list = field(default_factory=list)
    counts: list = field(default_factory=list)
    skies: list = field(default_factory=list)


class PreuploadGate:
    """Local rolling baseline + the same checks the live stacker runs."""

    def __init__(self, *, enabled: bool = True, config: dict | None = None) -> None:
        self.enabled = bool(enabled)
        self.config = dict(config or {})
        self._baselines: dict[tuple[str, str], _Baseline] = {}
        self.skipped: list[dict] = []
        self.force_shas: set[str] = set()

    @classmethod
    def from_config(cls, config: dict | None = None) -> "PreuploadGate":
        return cls(enabled=gate_enabled_from(config, default=True), config=config or {})

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)

    def allow_force(self, sha256: str) -> None:
        digest = str(sha256 or "").lower()
        if digest:
            self.force_shas.add(digest)

    def status(self) -> dict:
        last = self.skipped[-1] if self.skipped else None
        return {
            "enabled": self.enabled,
            "skipped": len(self.skipped),
            "last_reason": None if last is None else last.get("skip_message") or last.get("reason"),
            "last_code": None if last is None else last.get("code"),
            "last_name": None if last is None else last.get("name"),
            "recent": list(self.skipped[-12:]),
        }

    def evaluate_path(
        self,
        path: str | Path,
        *,
        frame_type: str | None = "light",
        rig: str = "default",
        channel: str | None = None,
        sha256: str | None = None,
        name: str | None = None,
        force: bool = False,
    ) -> PreuploadDecision:
        """Read ``path`` and decide whether a light may be uploaded.

        Never writes or deletes ``path``. Calibration frames always accept.
        """
        if is_calibration(frame_type):
            return PreuploadDecision(accept=True, skipped_analysis=True, reason="calibration bypass")
        digest = str(sha256 or "").lower()
        if force or (digest and digest in self.force_shas):
            if digest:
                self.force_shas.discard(digest)
            return PreuploadDecision(accept=True, skipped_analysis=True, reason="force upload")
        if not self.enabled:
            return PreuploadDecision(accept=True, skipped_analysis=True, reason="gate off")
        try:
            decision = self._analyze(Path(path), rig=rig or "default", channel=channel)
        except Exception:
            # Unreadable or unsupported pixels: let the server gate decide.
            return PreuploadDecision(accept=True, skipped_analysis=True, reason="analysis unavailable")
        if not decision.accept:
            self.skipped.append({
                "name": name or Path(path).name,
                "sha256": digest,
                "code": decision.code,
                "reason": decision.reason,
                "skip_message": decision.skip_message,
                "path": str(path),
                "frame_type": frame_type or "light",
                "rig": rig or "default",
            })
        elif not decision.skipped_analysis:
            self._remember(rig or "default", channel, decision)
        return decision

    def _baseline(self, rig: str, channel: str | None) -> _Baseline:
        key = (str(rig or "default"), str(channel or ""))
        if key not in self._baselines:
            self._baselines[key] = _Baseline()
        return self._baselines[key]

    def _remember(self, rig: str, channel: str | None, decision: PreuploadDecision) -> None:
        import numpy as np

        base = self._baseline(rig, channel)
        if decision.hfr_px:
            base.hfrs.append(float(decision.hfr_px))
        base.counts.append(int(decision.star_count))
        if decision.sky_median is not None:
            base.skies.append(float(decision.sky_median))
        window = 20
        base.hfrs = base.hfrs[-window:]
        base.counts = base.counts[-window:]
        base.skies = base.skies[-window:]
        base.n = len(base.counts)
        base.hfr_px = float(np.median(base.hfrs)) if base.hfrs else None
        base.star_count = float(np.median(base.counts)) if base.counts else None
        base.sky_median = float(np.median(base.skies)) if base.skies else None

    def _analyze(self, path: Path, *, rig: str, channel: str | None) -> PreuploadDecision:
        import numpy as np

        from app.engine.debayer import debayer
        from app.engine.frame_gate import GateBaseline, evaluate, measure_hfr
        from app.engine.frameio import load_frame
        from app.engine.sky_background import measure_sky_background
        from app.engine.stars import assess, detect_stars, luminance

        image, header, info = load_frame(path)
        data = np.asarray(image, dtype=np.float32)
        if data.ndim < 2 or min(data.shape[:2]) < MIN_ANALYZE_EDGE:
            return PreuploadDecision(accept=True, skipped_analysis=True, reason="frame too small to score")

        bayer = getattr(info, "bayerpat", None) or (header.get("BAYERPAT") if header is not None else None)
        if data.ndim == 2 and bayer:
            rgb = debayer(data, str(bayer))
        elif data.ndim == 2:
            rgb = np.repeat(data[..., None], 3, axis=2)
        else:
            rgb = data
        lum = luminance(rgb)
        stars = detect_stars(lum)
        quality = assess(stars)
        hfr = measure_hfr(lum, stars)
        sky = measure_sky_background(rgb, getattr(info, "exptime", None))
        sky_median = sky.get("sky_median_adu")
        filt = channel or getattr(info, "filter_name", None)
        base = self._baseline(rig, filt)

        decision = PreuploadDecision(
            accept=True,
            star_count=int(quality.star_count),
            hfr_px=None if hfr is None else float(hfr),
            fwhm_px=float(quality.fwhm) if quality.fwhm else None,
            eccentricity=float(quality.eccentricity) if quality.eccentricity is not None else None,
            sky_median=None if sky_median is None else float(sky_median),
            metrics=quality.to_dict(),
        )

        if quality.status != "accepted":
            code = (quality.flags[0] if quality.flags else "few_stars")
            if code == "few_stars" or quality.star_count < 8:
                code = "few_stars"
            decision.accept = False
            decision.code = code
            decision.reason = quality.reason
            decision.skip_message = skip_message(code, quality.reason)
            return decision

        gate = evaluate(
            lum,
            stars,
            baseline=GateBaseline(n=base.n, hfr_px=base.hfr_px, star_count=base.star_count),
            hfr_px=hfr,
        )
        if not gate.accept:
            decision.accept = False
            decision.code = gate.code
            decision.reason = gate.reason
            decision.skip_message = skip_message(gate.code, gate.reason)
            return decision

        if (
            base.n >= 3
            and sky_median is not None
            and base.sky_median
            and float(sky_median) > SKY_SPIKE_REL * float(base.sky_median)
            and base.star_count
            and quality.star_count < 0.70 * float(base.star_count)
        ):
            decision.accept = False
            decision.code = "low_star_count"
            decision.reason = (
                f"low_star_count: sky background {float(sky_median):.1f} ADU spiked above "
                f"{SKY_SPIKE_REL:.1f}× the session median ({float(base.sky_median):.1f})"
            )
            decision.skip_message = skip_message("sky_spike", decision.reason)
            return decision

        return decision
