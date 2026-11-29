"""FITS primary-header reader. Port of mobile/src/asiair/fits.ts."""

from __future__ import annotations

import math
from dataclasses import dataclass

FITS_BLOCK = 2880
HEADER_PEEK = FITS_BLOCK * 2  # 5,760 bytes: two blocks, read-only


@dataclass(frozen=True)
class FitsHeader:
    cards: dict[str, str | int | float | bool]
    complete: bool
    header_bytes: int


def _parse_value(raw: str) -> str | int | float | bool:
    value = raw.strip()
    if value.startswith("'"):
        end = value.find("'", 1)
        text = value[1:end] if end > 0 else value[1:]
        return text.replace("''", "'").rstrip()
    no_comment = value.split("/")[0].strip()
    if no_comment == "T":
        return True
    if no_comment == "F":
        return False
    try:
        if any(c in no_comment for c in ".eE"):
            number = float(no_comment)
        else:
            number = int(no_comment)
    except ValueError:
        return no_comment
    if no_comment == "":
        return no_comment
    return number


def parse_fits_header(data: bytes) -> FitsHeader:
    """Parse 80-byte cards until END. The first card must be SIMPLE."""
    cards: dict[str, str | int | float | bool] = {}
    count = len(data) // 80
    for index in range(count):
        raw = data[index * 80 : (index + 1) * 80]
        card = raw.decode("latin-1", errors="replace")
        key = card[:8].strip()
        if index == 0 and key != "SIMPLE":
            raise ValueError("not a FITS file")
        if key == "END":
            used = (index + 1) * 80
            return FitsHeader(cards=cards, complete=True, header_bytes=math.ceil(used / FITS_BLOCK) * FITS_BLOCK)
        if len(card) > 8 and card[8] == "=" and key:
            cards[key] = _parse_value(card[10:])
    return FitsHeader(cards=cards, complete=False, header_bytes=count * 80)


def _number(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def expected_fits_size(header: FitsHeader) -> int | None:
    """Total size from NAXIS and BITPIX, padded to a whole 2,880-byte block."""
    if not header.complete:
        return None
    bitpix = _number(header.cards.get("BITPIX"))
    naxis = _number(header.cards.get("NAXIS"))
    if bitpix is None or naxis is None:
        return None
    pixels = 1 if naxis > 0 else 0
    for axis in range(1, naxis + 1):
        value = _number(header.cards.get(f"NAXIS{axis}"))
        if value is None:
            return None
        pixels *= value
    data = (pixels * abs(bitpix)) / 8
    return header.header_bytes + math.ceil(data / FITS_BLOCK) * FITS_BLOCK
