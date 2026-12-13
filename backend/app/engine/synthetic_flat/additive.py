"""Separate additive bias and dark current from multiplicative throughput.

A light percentile is never reported as a known bias. A uniform electronic
offset is fitted only when exposure actually varies, and only as a single
scalar shared by the frame. Spatially structured dark current has to come
from a measured master.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .cfa import normalize_pattern, split_planes


@dataclass
class AdditiveModel:
    """``A`` in the issue #86 model, in raw ADU (already including bias)."""

    kind: str  # master_dark, bias_dark, uniform_bias, zero, unconstrained
    frame: np.ndarray | None = None
    bias: float | None = None
    rate: np.ndarray | float | None = None
    high_confidence: bool = False
    notes: list[str] = field(default_factory=list)

    def image(self, shape: tuple[int, ...], exptime: float) -> np.ndarray | None:
        if self.kind == "unconstrained":
            return None
        if self.kind == "master_dark":
            value = None if self.frame is None else self.frame
        elif self.kind == "bias_dark":
            bias = 0.0 if self.bias is None else float(self.bias)
            rate = 0.0 if self.rate is None else self.rate
            value = bias + np.asarray(rate, dtype=np.float64) * float(exptime)
        elif self.kind == "uniform_bias":
            value = 0.0 if self.bias is None else float(self.bias)
        elif self.kind == "zero":
            value = 0.0
        else:
            return None
        if value is None:
            return None
        array = np.asarray(value, dtype=np.float32)
        if array.shape != tuple(shape):
            array = np.broadcast_to(array, shape).astype(np.float32, copy=True)
        return array


def from_master_dark(dark: np.ndarray, *, note: str = "measured master dark") -> AdditiveModel:
    """A master dark already contains bias. Do not subtract bias again."""
    return AdditiveModel(kind="master_dark", frame=np.asarray(dark, dtype=np.float32),
                         high_confidence=True, notes=[note, "bias is inside the master dark and is not subtracted twice"])


def from_bias_and_rate(bias: np.ndarray | float, rate: np.ndarray | float) -> AdditiveModel:
    """``A(t) = bias + rate * t``. ``rate`` is ADU per second, not a header OFFSET."""
    bias_arr = np.asarray(bias, dtype=np.float32)
    scalar = float(np.nanmedian(bias_arr)) if bias_arr.shape else float(bias_arr)
    return AdditiveModel(kind="bias_dark", bias=scalar, rate=np.asarray(rate, dtype=np.float32),
                         frame=None, high_confidence=True,
                         notes=["bias plus measured dark rate; header OFFSET was not converted to ADU"])


def zero_additive() -> AdditiveModel:
    return AdditiveModel(kind="zero", high_confidence=True, notes=["caller stated the additive term is zero"])


def unconstrained(reason: str) -> AdditiveModel:
    return AdditiveModel(kind="unconstrained", high_confidence=False, notes=[reason])


def _center_and_corner(plane: np.ndarray) -> tuple[float, float]:
    h, w = plane.shape
    k = max(2, min(h, w) // 8)
    cy, cx = h // 2, w // 2
    center = plane[cy - k:cy + k, cx - k:cx + k]
    corners = np.concatenate([
        plane[:k, :k].ravel(), plane[:k, -k:].ravel(),
        plane[-k:, :k].ravel(), plane[-k:, -k:].ravel(),
    ])
    return float(np.nanmedian(center)), float(np.nanmedian(corners))


def fit_uniform_bias(frames, pattern: str) -> AdditiveModel:
    """Shared intercept of center and corner medians versus exposure.

    Identifiable only when exposures differ enough that a constant offset is
    not degenerate with sky. The spatial shape of ``F`` is recovered later,
    after this scalar is removed. A uniform dark rate that scales with
    exposure is degenerate with sky brightness and is left in the
    multiplicative term, where normalization removes it.
    """
    exposures = np.array([float(getattr(f, "exptime", 0.0) or 0.0) for f in frames], dtype=np.float64)
    if exposures.size < 4 or np.nanmax(exposures) < 1.5 * max(np.nanmin(exposures), 1e-6):
        return unconstrained(
            "lights-only offset is unconstrained: exposures do not vary, so a percentile of the lights is not a bias"
        )
    key = normalize_pattern(pattern if getattr(frames[0], "pattern", None) in (None, "") else frames[0].pattern or pattern)
    # Average the electronic offset across CFA cells. It is not a per-filter flat.
    centers, corners, times = [], [], []
    for frame, exp in zip(frames, exposures):
        planes = split_planes(np.asarray(frame.data, dtype=np.float32), key)
        cs, ks = [], []
        for plane in planes.values():
            c, k = _center_and_corner(plane)
            cs.append(c)
            ks.append(k)
        centers.append(float(np.median(cs)))
        corners.append(float(np.median(ks)))
        times.append(float(exp))
    t = np.asarray(times)
    y_c = np.asarray(centers)
    y_k = np.asarray(corners)
    # y = b + slope * t, one shared intercept, two slopes.
    rows = []
    ys = []
    for i in range(t.size):
        rows.append([1.0, t[i], 0.0])
        ys.append(y_c[i])
        rows.append([1.0, 0.0, t[i]])
        ys.append(y_k[i])
    coef, *_ = np.linalg.lstsq(np.asarray(rows), np.asarray(ys), rcond=None)
    bias = float(coef[0])
    if not np.isfinite(bias):
        return unconstrained("lights-only offset fit did not converge")
    # An intercept above the darkest corner still contains sky. Refuse it.
    darkest = float(min(np.min(y_c), np.min(y_k)))
    if bias < -0.05 * darkest or bias > darkest:
        return unconstrained("lights-only offset left the range supported by the frames; refusing a high-confidence flat")
    return AdditiveModel(
        kind="uniform_bias", bias=bias, high_confidence=True,
        notes=[f"uniform bias {bias:.2f} ADU from varied exposures; not a light percentile and not a header OFFSET"],
    )
