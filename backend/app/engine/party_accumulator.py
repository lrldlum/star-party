"""Combine participant contributions already aligned to a shared grid."""

from __future__ import annotations

from collections.abc import Hashable
from threading import Lock

import numpy as np


class PartyAccumulator:
    """Store float32 weighted sums and weight sums on a fixed grid."""

    def __init__(self, shape: tuple[int, ...]) -> None:
        self._shape = tuple(shape)
        self._contributions: dict[
            tuple[Hashable, Hashable], tuple[np.ndarray, np.ndarray]
        ] = {}
        self._lock = Lock()

    def _validate_pair(self, values: np.ndarray, weights: np.ndarray) -> None:
        if values.shape != self._shape or weights.shape != self._shape:
            raise ValueError(
                f"Expected both arrays to have grid shape {self._shape}, "
                f"got {values.shape} and {weights.shape}"
            )

    def add(
        self,
        participant: Hashable,
        filter: Hashable,
        frame: np.ndarray,
        weight_map: np.ndarray,
    ) -> None:
        """Accumulate one new frame for this participant and filter."""
        frame = np.asarray(frame, dtype=np.float32)
        weights = np.asarray(weight_map, dtype=np.float32)
        self._validate_pair(frame, weights)
        weighted = np.zeros(self._shape, dtype=np.float32)
        np.multiply(frame, weights, out=weighted, where=weights != 0)
        key = (participant, filter)
        with self._lock:
            previous = self._contributions.get(key)
            if previous is None:
                self._contributions[key] = (weighted, weights.copy())
            else:
                self._contributions[key] = (previous[0] + weighted, previous[1] + weights)

    def replace(
        self, participant: Hashable, filter: Hashable, S: np.ndarray, W: np.ndarray, *, copy: bool = True
    ) -> None:
        """Set the complete contribution. With copy=False the arrays must stay immutable."""
        weighted = np.asarray(S, dtype=np.float32)
        weights = np.asarray(W, dtype=np.float32)
        self._validate_pair(weighted, weights)
        with self._lock:
            self._contributions[participant, filter] = (weighted.copy(), weights.copy()) if copy else (weighted, weights)

    def remove(self, participant: Hashable, filter: Hashable) -> None:
        """Discard this participant's contribution for the filter, if present."""
        with self._lock:
            self._contributions.pop((participant, filter), None)

    def master(self, filter: Hashable, *, uncovered: float = 0.0) -> np.ndarray:
        """Return the weighted mean, filling pixels with no weight with ``uncovered``."""
        weighted = np.zeros(self._shape, dtype=np.float32)
        weights = np.zeros_like(weighted)
        with self._lock:
            for (_, contribution_filter), (S, W) in self._contributions.items():
                if contribution_filter == filter:
                    weighted += S
                    weights += W
        return np.divide(weighted, weights, out=np.full_like(weighted, uncovered), where=weights != 0)

    def coverage(self, filter: Hashable, *, per_pixel: bool = False) -> np.ndarray:
        """Count participants with positive accumulated weight at each pixel."""
        collapse_color = per_pixel and len(self._shape) == 3
        shape = self._shape[:2] if collapse_color else self._shape
        coverage = np.zeros(shape, dtype=np.int32)
        with self._lock:
            for (_, contribution_filter), (_, W) in self._contributions.items():
                if contribution_filter == filter:
                    covered = W > 0
                    coverage += covered.any(axis=-1) if collapse_color else covered
        return coverage
