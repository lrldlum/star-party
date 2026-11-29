"""Section 3.9, including every conflict the brief names."""

from host.asiair.fits import FITS_BLOCK
from host.asiair.identify import identify
from host.asiair.tests.support import fits_header


def _header(image_type: str) -> bytes:
    return fits_header(image_type, 0, 0)


CASES = [
    # path, header or None, expected type, conflict
    ("Autorun/Light/M42/Light_M42_60.0s_001.fit", "Light", "light", False),
    ("Autorun/Dark/Dark_60.0s_001.fit", "Light", "light", True),
    ("Autorun/Light/M42/Light_M42_60.0s_001.fit", "Dark", "dark", True),
    ("Autorun/Light/M42/Preview/x.fit", "Light", None, False),
    ("Autorun/Light/M42/MasterDark_001.fit", "Dark", None, False),
    ("Autorun/Light/M42/master_light.fit", None, None, False),
    ("Autorun/Light/M42/Stacked_M42.fit", "Light", None, False),
    ("Autorun/Light/M42/Light_M42_60.0s_001.fit", None, "light", False),
    ("Autorun/Light/M42/Dark_60.0s_001.fit", None, "dark", False),
    ("Autorun/Light/M42/notes.txt", "Light", None, False),
    ("Autorun/Light/M42/.hidden.fit", "Light", None, False),
    ("Autorun/Flat/Flat_1.0s_001.fits", None, "flat", False),
    ("Autorun/Bias/Bias_0.0s_001.fit", None, "bias", False),
    ("Autorun/Light/M42/Light_M42_001.fit", "Snapshot", "light", False),
    ("Autorun/Light/M42/Light_M42_001.fit", "Flat", "flat", True),
    ("Autorun/DarkFlat/DarkFlat_1.0s_001.fit", None, "darkflat", False),
    ("Autorun/Light/M42/Light_M42_001.fit", "Dark Flat", "darkflat", True),
    ("Autorun/Light/M42/Light_M42_001.fit", "Master Dark", None, False),
    ("Autorun/Light/M42/Light_M42_001.fit", "Bias", "bias", True),
    ("Autorun/Biases/frame.fit", None, "bias", False),
    ("Plan/Light_M42_001.fit", None, "light", False),
    ("Autorun/Light/M42/Light_M42_001.fts", "offset", "bias", True),
]


def test_identification_table():
    assert len(CASES) >= 20
    for path, kind, expected, conflict in CASES:
        header = None if kind is None else _header(kind)
        decision = identify(path, header)
        assert decision.frame_type == expected, (path, kind, decision)
        assert decision.conflict is conflict, (path, kind, decision)


def test_header_peek_is_two_blocks():
    assert FITS_BLOCK * 2 == 5760


def test_unreadable_header_falls_back_to_the_name():
    decision = identify("Autorun/Light/M42/Light_x.fit", b"this is not fits")
    assert decision.frame_type == "light"
    assert decision.conflict is False
