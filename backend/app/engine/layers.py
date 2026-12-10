"""Build standalone wide and detail coadds from registered party frames."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
from astropy.wcs import WCS
from shapely import Polygon, intersection_all, intersects_xy, make_valid

from .party_wcs import _fit_bounds, _fit_union, _project_footprints
from .reprojection import reproject_frame


@dataclass(frozen=True)
class PartyFrame:
    """A solved frame in integrated flux per pixel, with optional pixel weights."""

    data: np.ndarray
    wcs: WCS
    weight_map: np.ndarray | None = None


@dataclass(frozen=True)
class PartyLayer:
    """A coadd in flux per output pixel, with summed weight and fractional coverage."""

    wcs: WCS
    flux: np.ndarray
    weight: np.ndarray
    coverage: np.ndarray


@dataclass(frozen=True)
class PartyLayers:
    wide: PartyLayer
    detail: PartyLayer | None


def _coadd(
    members: list[PartyFrame], grid: WCS, shape: tuple[int, int],
    *, mask: np.ndarray | None = None,
) -> PartyLayer:
    numerator = np.zeros(shape)
    weight = np.zeros(shape)
    coverage = np.zeros(shape)
    for member in members:
        data = np.asarray(member.data, dtype=float)
        if member.weight_map is not None:
            weights = np.asarray(member.weight_map, dtype=float)
            valid = np.isfinite(data) & np.isfinite(weights) & (weights > 0)
            weighted_data = np.multiply(data, weights, where=valid, out=np.full_like(data, np.nan))
        else:
            weighted_data = data
        flux, projected_weight, footprint = reproject_frame(
            weighted_data, member.wcs, grid, shape, weight_map=member.weight_map,
        )
        numerator += flux
        weight += projected_weight
        coverage += footprint

    if mask is not None:
        weight[~mask] = 0
        coverage[~mask] = 0
    flux = np.divide(numerator, weight, out=np.zeros_like(numerator), where=weight > 0)
    return PartyLayer(grid, flux, weight, coverage)


def build_party_layers(frames: Iterable[PartyFrame]) -> PartyLayers:
    """Build a coarsest-scale union and a finest-scale common intersection.

    The detail grid bounds the intersection of all projected member outlines,
    with pixels masked where their centers fall outside that intersection.
    Detail is absent if the intersection contains no detail pixel centers.
    Coverage sums valid fractional member footprints and can exceed one.
    Uncovered pixels have zero flux, weight and coverage.
    """
    members = list(frames)
    fields = []
    for member in members:
        shape = np.shape(member.data)
        if len(shape) != 2 or min(shape) <= 0:
            raise ValueError("Each party frame must be a nonempty 2D image")
        if member.weight_map is not None and np.shape(member.weight_map) != shape:
            raise ValueError("Frame and weight map must have the same 2D shape")
        fields.append((member.wcs.celestial, shape))

    wide_grid, wide_outlines, margins = _project_footprints(fields, coarse=True)
    wide = _coadd(members, wide_grid, _fit_union(wide_grid, wide_outlines, margins))

    detail_grid, outlines, _ = _project_footprints(fields)
    overlap = intersection_all([make_valid(Polygon(outline)) for outline in outlines])
    if overlap.area == 0:
        return PartyLayers(wide, None)

    xmin, ymin, xmax, ymax = overlap.bounds
    lower = np.array([xmin, ymin])
    shape = _fit_bounds(detail_grid, lower, np.array([xmax, ymax]))
    y, x = np.ogrid[:shape[0], :shape[1]]
    mask = intersects_xy(overlap, x + xmin + 0.5, y + ymin + 0.5)
    detail = _coadd(members, detail_grid, shape, mask=mask) if mask.any() else None
    return PartyLayers(wide, detail)
