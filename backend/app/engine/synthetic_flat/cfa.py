"""Split and join Bayer planes without interpolating across samples."""

from __future__ import annotations

import numpy as np

# (name, row parity, column parity). Names stay R, G1, G2, B so a G1 sample
# is never mixed with G2.
PLANE_OFFSETS = {
    "RGGB": (("R", 0, 0), ("G1", 0, 1), ("G2", 1, 0), ("B", 1, 1)),
    "BGGR": (("B", 0, 0), ("G1", 0, 1), ("G2", 1, 0), ("R", 1, 1)),
    "GRBG": (("G1", 0, 0), ("R", 0, 1), ("B", 1, 0), ("G2", 1, 1)),
    "GBRG": (("G1", 0, 0), ("B", 0, 1), ("R", 1, 0), ("G2", 1, 1)),
    "MONO": (("M", 0, 0),),
}


def normalize_pattern(pattern: str | None) -> str:
    if pattern is None or str(pattern).strip().upper() in {"", "MONO", "NONE"}:
        return "MONO"
    key = str(pattern).strip().upper().replace(" ", "")
    if key not in PLANE_OFFSETS:
        raise ValueError(f"unsupported CFA pattern {pattern!r}")
    return key


def split_planes(image: np.ndarray, pattern: str) -> dict[str, np.ndarray]:
    """Views of each CFA cell. Mono keeps the full frame as plane ``M``."""
    key = normalize_pattern(pattern)
    data = np.asarray(image)
    if key == "MONO":
        return {"M": data}
    if data.shape[0] < 2 or data.shape[1] < 2:
        raise ValueError("CFA frame is smaller than one Bayer cell")
    return {name: data[y::2, x::2] for name, y, x in PLANE_OFFSETS[key]}


def join_planes(planes: dict[str, np.ndarray], pattern: str, shape: tuple[int, int]) -> np.ndarray:
    key = normalize_pattern(pattern)
    out = np.empty(shape, dtype=np.float32)
    if key == "MONO":
        out[:, :] = planes["M"]
        return out
    for name, y, x in PLANE_OFFSETS[key]:
        out[y::2, x::2] = planes[name]
    return out


def plane_names(pattern: str) -> tuple[str, ...]:
    return tuple(name for name, _, _ in PLANE_OFFSETS[normalize_pattern(pattern)])


def even_full_shift(dy: float, dx: float) -> tuple[int, int] | None:
    """Round a full-frame dither. Odd shifts would move a sample onto another CFA cell."""
    iy, ix = int(round(float(dy))), int(round(float(dx)))
    if iy % 2 or ix % 2:
        return None
    return iy, ix


def to_plane_shift(full_dy: int, full_dx: int) -> tuple[int, int]:
    return full_dy // 2, full_dx // 2
