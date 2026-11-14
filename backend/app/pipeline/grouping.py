"""Group exposures by sky overlap, never by filename or OBJECT keyword."""

from __future__ import annotations

import numpy as np
from astropy.wcs import WCS


def angular_separation_deg(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    r1, d1, r2, d2 = np.radians([ra1, dec1, ra2, dec2])
    dra = (r2 - r1) * np.cos(0.5 * (d1 + d2))
    return float(np.degrees(np.hypot(dra, d2 - d1)))


def overlap_fraction(wcs_a: WCS, shape_a: tuple[int, int], wcs_b: WCS, shape_b: tuple[int, int], n: int = 9) -> float:
    """Fraction of a grid on image A that lands inside image B."""
    height, width = shape_a
    ys = np.linspace(0, height - 1, n)
    xs = np.linspace(0, width - 1, n)
    xx, yy = np.meshgrid(xs, ys)
    ra, dec = wcs_a.pixel_to_world_values(xx.ravel(), yy.ravel())
    xb, yb = wcs_b.world_to_pixel_values(ra, dec)
    other_h, other_w = shape_b
    inside = (
        np.isfinite(xb)
        & np.isfinite(yb)
        & (xb >= 0)
        & (yb >= 0)
        & (xb < other_w)
        & (yb < other_h)
    )
    return float(np.mean(inside))


def symmetric_overlap(wcs_a, shape_a, wcs_b, shape_b) -> float:
    return max(
        overlap_fraction(wcs_a, shape_a, wcs_b, shape_b),
        overlap_fraction(wcs_b, shape_b, wcs_a, shape_a),
    )


class _Node:
    def __init__(self, item):
        self.item = item
        self.parent = self

    def find(self):
        if self.parent is not self:
            self.parent = self.parent.find()
        return self.parent


def group_by_overlap(items: list, threshold: float = 0.30) -> list[list]:
    """Cluster items that carry ``.wcs`` and ``.shape`` (height, width)."""
    nodes = [_Node(item) for item in items]
    for i, left in enumerate(nodes):
        for right in nodes[i + 1 :]:
            score = symmetric_overlap(left.item.wcs, left.item.shape, right.item.wcs, right.item.shape)
            if score >= threshold:
                left.find().parent = right.find()
    buckets: dict[int, list] = {}
    for node in nodes:
        buckets.setdefault(id(node.find()), []).append(node.item)
    return list(buckets.values())
