"""Synthetic demo field and a small bright-object naming catalog.

The demo field is planted on M42's coordinates so the name lookup has a real
object to attach. The stars themselves are synthetic, which is why plate
solving uses the index built from this same list.
"""

from __future__ import annotations

import numpy as np

TRUE_RA = 83.822083
TRUE_DEC = -5.391111

# Photometry star, close to the field center so both demo rigs cover it.
PHOT_RA = TRUE_RA - 0.02
PHOT_DEC = TRUE_DEC + 0.015


def demo_stars() -> list[tuple[float, float, float]]:
    """Return (ra_deg, dec_deg, mag) for the demo field. Deterministic."""
    rng = np.random.default_rng(7)
    anchors = [
        (PHOT_RA, PHOT_DEC, 6.4),
        (TRUE_RA + 0.03, TRUE_DEC - 0.02, 6.8),
        (TRUE_RA - 0.05, TRUE_DEC - 0.04, 7.1),
        (TRUE_RA + 0.06, TRUE_DEC + 0.05, 7.3),
        (TRUE_RA + 0.00, TRUE_DEC - 0.06, 7.6),
        (TRUE_RA - 0.07, TRUE_DEC + 0.03, 7.9),
        (TRUE_RA + 0.04, TRUE_DEC + 0.07, 8.1),
        (TRUE_RA - 0.03, TRUE_DEC - 0.08, 8.4),
        (TRUE_RA + 0.08, TRUE_DEC - 0.01, 8.6),
        (TRUE_RA - 0.01, TRUE_DEC + 0.08, 8.8),
        (TRUE_RA + 0.02, TRUE_DEC + 0.02, 9.0),
        (TRUE_RA - 0.06, TRUE_DEC + 0.06, 9.2),
        (TRUE_RA + 0.01, TRUE_DEC - 0.03, 9.4),
        (TRUE_RA - 0.04, TRUE_DEC + 0.01, 9.6),
    ]
    rows = list(anchors)
    for _ in range(36):
        rows.append(
            (
                TRUE_RA + float(rng.uniform(-0.16, 0.16)),
                TRUE_DEC + float(rng.uniform(-0.13, 0.13)),
                float(rng.uniform(9.2, 12.4)),
            )
        )
    for _ in range(24):
        rows.append(
            (
                TRUE_RA + float(rng.uniform(-0.75, 0.75)),
                TRUE_DEC + float(rng.uniform(-0.55, 0.55)),
                float(rng.uniform(8.2, 11.8)),
            )
        )
    return rows


# Approximate ICRS positions, good to a few arcminutes, for naming only.
BRIGHT_OBJECTS: list[tuple[str, str, float, float]] = [
    ("M42", "Orion Nebula", 83.8221, -5.3911),
    ("M43", "De Mairan's Nebula", 83.8796, -5.2711),
    ("M78", "Casper the Friendly Ghost", 86.6908, 0.0792),
    ("M1", "Crab Nebula", 83.6331, 22.0145),
    ("M31", "Andromeda Galaxy", 10.6847, 41.2690),
    ("M33", "Triangulum Galaxy", 23.4621, 30.6602),
    ("M45", "Pleiades", 56.8500, 24.1167),
    ("M51", "Whirlpool Galaxy", 202.4696, 47.1953),
    ("M13", "Hercules Cluster", 250.4235, 36.4613),
    ("M57", "Ring Nebula", 283.3961, 33.0292),
    ("M27", "Dumbbell Nebula", 299.9016, 22.7212),
    ("M8", "Lagoon Nebula", 270.9042, -24.3867),
    ("M20", "Trifid Nebula", 270.5960, -23.0317),
    ("M16", "Eagle Nebula", 274.7000, -13.8067),
    ("M17", "Omega Nebula", 275.1083, -16.1717),
    ("M81", "Bode's Galaxy", 148.8882, 69.0653),
    ("M82", "Cigar Galaxy", 148.9675, 69.6797),
    ("M101", "Pinwheel Galaxy", 210.8023, 54.3489),
    ("M104", "Sombrero Galaxy", 189.9976, -11.6231),
    ("M3", "Globular in Canes Venatici", 205.5484, 28.3773),
    ("M5", "Globular in Serpens", 229.6384, 2.0810),
    ("M15", "Globular in Pegasus", 322.4930, 12.1670),
    ("NGC 7000", "North America Nebula", 314.821, 44.529),
    ("NGC 1499", "California Nebula", 60.958, 36.417),
    ("NGC 2237", "Rosette Nebula", 98.383, 4.950),
    ("IC 434", "Horsehead Nebula", 85.250, -2.458),
]
