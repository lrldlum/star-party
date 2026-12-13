"""Real flat calibration for a matching dark flat.

Not wired into the live stack. Synthetic self-calibration (issue #86) should
call these functions and should not reimplement the dark-flat subtraction:

* ``match_dark_flat(flat_meta, dark_meta)``
* ``select_matching_dark_flats(dark_flats, flat_meta)``
* ``build_master_dark_flat(dark_flats, flat_meta=flat_meta)``
* ``build_master_flat(raw_flats, master_dark_flat, bayer=True)``
* ``apply_flat(light, master_flat, light_dark)``
* ``compare_flats(f_hat, master_flat, bayer=True, pattern="RGGB", star_mask=mask)``

``f_hat`` is already normalized throughput. Pass it to ``compare_flats`` only.
``build_master_flat`` raises ``UnitMismatch`` if a normalized flat is combined
with an ADU dark flat.
"""

from .compare import (
    DONUT_ABS_FLOOR,
    DONUT_LOWPASS_PX,
    DONUT_MIN_PIXELS,
    DONUT_SIGMA,
    LEGACY_DONUT_ABS_FLOOR,
    LEGACY_DONUT_MIN_PIXELS,
    LEGACY_DONUT_SIGMA,
    FlatComparison,
    compare_flats,
)
from .masters import (
    NO_MATCHING_DARK_FLAT,
    CalibrationError,
    MasterDarkFlat,
    MasterFlat,
    UnitMismatch,
    apply_flat,
    build_master_dark_flat,
    build_master_flat,
    builder_bytes,
    frame_meta,
    match_dark_flat,
    naive_float64_stack_bytes,
    select_matching_dark_flats,
)

__all__ = [
    "DONUT_ABS_FLOOR",
    "DONUT_LOWPASS_PX",
    "DONUT_MIN_PIXELS",
    "DONUT_SIGMA",
    "LEGACY_DONUT_ABS_FLOOR",
    "LEGACY_DONUT_MIN_PIXELS",
    "LEGACY_DONUT_SIGMA",
    "NO_MATCHING_DARK_FLAT",
    "CalibrationError",
    "FlatComparison",
    "MasterDarkFlat",
    "MasterFlat",
    "UnitMismatch",
    "apply_flat",
    "build_master_dark_flat",
    "build_master_flat",
    "builder_bytes",
    "compare_flats",
    "frame_meta",
    "match_dark_flat",
    "naive_float64_stack_bytes",
    "select_matching_dark_flats",
]
