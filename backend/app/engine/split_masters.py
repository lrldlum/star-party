"""Standalone per-filter masters on a shared two-dimensional grid."""

from __future__ import annotations

from collections.abc import Hashable

import numpy as np

from .channels import COLOR, OTHER, PLANE, classify_sub
from .debayer import BAND_ROWS, debayer
from .party_accumulator import PartyAccumulator


def _osc_filter(filter_name: str | None) -> str:
    name = (filter_name or "").strip().casefold()
    # A physical OSC filter can have a name like L-eXtreme. Keep the full name.
    if name in ("", "l", "lum", "luminance", "clear", "none", "no filter", "nofilter"):
        return "L"
    return name


class SplitMasters:
    """Accumulate calibrated subs with caller-supplied weights in common intensity units.

    Mono subs use the named filter keys. Clear/unfiltered OSC contributes to
    the same R, G and B keys as mono. Other OSC filters stay separate, with
    one key per filter and plane. Every OSC filter has an OSC-only RGB master.
    """

    def __init__(self, shape: tuple[int, int]) -> None:
        self._shape = tuple(shape)
        self._accumulator = PartyAccumulator(self._shape)

    def add(
        self,
        participant: Hashable,
        frame: np.ndarray,
        weight_map: np.ndarray,
        filter_name: str | None = None,
        *,
        bayer_pattern: str | None = None,
    ) -> None:
        """Add a 2-D mono/CFA or channel-last RGB frame on the shared grid.

        Supply a Bayer pattern for CFA data still on its native pixel grid.
        When registration resamples pixels, debayer first and pass aligned RGB.
        The 2-D weight map applies independently to each plane's finite pixels.
        """
        frame = np.asarray(frame, dtype=np.float32)
        weights = np.asarray(weight_map, dtype=np.float32)
        if frame.shape not in (self._shape, (*self._shape, 3)) or weights.shape != self._shape:
            raise ValueError(f"expected frame and weight map on grid {self._shape}")
        if not np.all(np.isfinite(weights) & (weights >= 0)):
            raise ValueError("weights must be finite and nonnegative")

        if bayer_pattern is not None:
            frame = debayer(frame, bayer_pattern, band_rows=BAND_ROWS)
        elif frame.ndim == 2:
            channel = classify_sub(filter_name, is_cfa=False)
            if channel != OTHER:
                self._accumulator.add(participant, channel, frame, np.where(np.isfinite(frame), weights, 0))
            return

        optical_filter = _osc_filter(filter_name)
        for channel, index in PLANE.items():
            plane = frame[..., index]
            plane_weights = np.where(np.isfinite(plane), weights, 0)
            self._accumulator.add(participant, (COLOR, optical_filter, channel), plane, plane_weights)
            if optical_filter == "L":
                self._accumulator.add(participant, channel, plane, plane_weights)

    def master(self, channel: str, *, uncovered: float = 0.0) -> np.ndarray:
        """Return a named filter master, with the given fill for uncovered pixels."""
        return self._accumulator.master(channel, uncovered=uncovered)

    def color_baseline(self, filter_name: str | None = None) -> np.ndarray:
        """Return the OSC-only RGB master for the named optical filter."""
        optical_filter = _osc_filter(filter_name)
        return np.stack(
            [self._accumulator.master((COLOR, optical_filter, channel)) for channel in PLANE],
            axis=-1,
        )
