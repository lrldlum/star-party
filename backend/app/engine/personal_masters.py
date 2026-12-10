"""Paths and integration for personal masters scoped to one member, rig and filter."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .integrate import IntegrationParams, IntegrationResult, integrate


@dataclass(frozen=True)
class PersonalMasterSub:
    """One registered, normalized sub with its source and integration weight."""

    member_id: str
    rig_id: str
    filter_name: str
    frame: np.ndarray
    weight: float = 1.0


def personal_master_key(member_id: str, rig_id: str, filter_name: str) -> str:
    """Return the relative master directory key, preserving the supplied identifiers."""
    segments = (member_id, rig_id, filter_name)
    for segment in segments:
        if segment in ("", ".", "..") or any(char in segment for char in "/\\:\x00"):
            raise ValueError("member, rig and filter must each be a single path component")
    return "/".join(("masters", "member", *segments))


def personal_master_path(
    root: Path, member_id: str, rig_id: str, filter_name: str, *, create: bool = False,
) -> Path:
    """Resolve the master directory under a stack root and optionally create it."""
    path = root / personal_master_key(member_id, rig_id, filter_name)
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def build_personal_master(
    subs: Iterable[PersonalMasterSub],
    member_id: str,
    rig_id: str,
    filter_name: str,
    params: IntegrationParams | None = None,
) -> IntegrationResult | None:
    """Integrate matching subs in input order, or return None when there are none."""
    target = (member_id, rig_id, filter_name)
    matching = [sub for sub in subs if (sub.member_id, sub.rig_id, sub.filter_name) == target]
    if not matching:
        return None
    return integrate([sub.frame for sub in matching], [sub.weight for sub in matching], params)


def add_weighted_sub(
    sums: np.ndarray, weights: np.ndarray, sub: PersonalMasterSub,
) -> None:
    """Fold a registered sub into a personal master's additive statistics."""
    for start in range(0, sub.frame.shape[0], 256):
        rows = slice(start, start + 256)
        pixels = sub.frame[rows]
        valid = np.isfinite(pixels)
        weighted = np.zeros_like(pixels, dtype=np.float32)
        np.multiply(pixels, np.float32(sub.weight), out=weighted, where=valid)
        sums[rows] += weighted
        np.add(weights[rows], np.float32(sub.weight), out=weights[rows], where=valid)
