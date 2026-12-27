"""Section 3.9 light identification. Header wins on a conflict. Nothing is changed on the share."""

from __future__ import annotations

import re
from dataclasses import dataclass

from host.asiair.fits import FitsHeader, parse_fits_header
from host.asiair.names import fallback_frame_type, is_derived_product


@dataclass(frozen=True)
class Identified:
    frame_type: str | None
    conflict: bool
    header: str | None
    fallback: str | None


def _header_type(cards: dict) -> str | None:
    raw = cards.get("IMAGETYP")
    if raw is None:
        raw = cards.get("FRAME")
    if raw is None:
        return None
    text = str(raw).strip().lower()
    if text == "":
        return None
    if text.startswith("master"):
        return "skip"
    if text.startswith("light"):
        return "light"
    if "dark flat" in text or "flat dark" in text or "darkflat" in text or "flatdark" in text:
        return "darkflat"
    if text.startswith("dark"):
        return "dark"
    if text.startswith("flat"):
        return "flat"
    if text.startswith("bias") or text.startswith("offset"):
        return "bias"
    return None


def _light_vs_calibration(left: str, right: str) -> bool:
    return (left == "light") != (right == "light")


def _xisf_imagetyp(header: bytes) -> str | None:
    text = header.decode("latin-1", "replace")
    match = re.search(r'name=["\']IMAGETYP["\'][^>]*value=["\']([^"\']+)["\']', text, re.I)
    if not match:
        match = re.search(r'value=["\']([^"\']+)["\'][^>]*name=["\']IMAGETYP["\']', text, re.I)
    return match.group(1).strip().strip("'") if match else None


def identify(path: str, header: bytes | None) -> Identified:
    """Decide the frame type of one share-relative path.

    `header` is the first 5,760 bytes from a read-only open, or None when the
    file was not opened. Derived products ignore the header (3.9 step 1).
    """
    if is_derived_product(path):
        return Identified(frame_type=None, conflict=False, header=None, fallback=None)
    fallback = fallback_frame_type(path)
    header_kind: str | None = None
    parsed_cards: dict | None = None
    if header:
        try:
            parsed: FitsHeader = parse_fits_header(header)
            parsed_cards = parsed.cards
            header_kind = _header_type(parsed.cards)
        except ValueError:
            header_kind = None
        if header_kind is None and header.startswith(b"XISF0100"):
            header_kind = _header_type({"IMAGETYP": _xisf_imagetyp(header)})
        stackcnt = None if parsed_cards is None else parsed_cards.get("STACKCNT")
        try:
            stacked = stackcnt is not None and float(stackcnt) > 1
        except (TypeError, ValueError):
            stacked = False
        if stacked:
            return Identified(frame_type=None, conflict=False, header="skip", fallback=fallback)
    if header_kind == "skip":
        return Identified(frame_type=None, conflict=False, header="skip", fallback=fallback)
    if header_kind is not None:
        conflict = (
            fallback is not None
            and fallback != header_kind
            and _light_vs_calibration(header_kind, fallback)
        )
        return Identified(frame_type=header_kind, conflict=conflict, header=header_kind, fallback=fallback)
    return Identified(frame_type=fallback, conflict=False, header=None, fallback=fallback)
