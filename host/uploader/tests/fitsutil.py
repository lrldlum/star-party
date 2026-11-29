"""Synthetic FITS for uploader tests. Nothing here is committed."""

from __future__ import annotations

import hashlib
from pathlib import Path

REAL_ASIAIR_LIGHT_BYTES = 52_188_480
HEADER_BLOCKS = 8
HEADER_BYTES = HEADER_BLOCKS * 2880


def _card(text: str) -> bytes:
    raw = text.encode("ascii")
    if len(raw) > 80:
        raw = raw[:80]
    return raw.ljust(80)


def write_fits(path: Path, total: int, marker: str) -> str:
    """Write a FITS file of exactly `total` bytes starting with SIMPLE. Returns sha256 hex."""
    if total < HEADER_BYTES + 2880 or total % 2880 != 0:
        raise ValueError("total must be a whole number of 2880-byte blocks and larger than the header")
    cards = [
        _card("SIMPLE  =                    T"),
        _card("BITPIX  =                   16"),
        _card("NAXIS   =                    2"),
        _card("NAXIS1  =                 6248"),
        _card("NAXIS2  =                 4176"),
        _card(f"COMMENT {marker}"),
    ]
    blank = _card("")
    end = _card("END")
    body = b"".join(cards)
    pad_cards = (HEADER_BYTES // 80) - len(cards) - 1
    body += blank * pad_cards
    body += end
    if len(body) != HEADER_BYTES:
        raise RuntimeError(f"header {len(body)} != {HEADER_BYTES}")
    digest = hashlib.sha256()
    path.parent.mkdir(parents=True, exist_ok=True)
    remaining = total - HEADER_BYTES
    zero = b"\0" * (1024 * 1024)
    with open(path, "wb") as handle:
        handle.write(body)
        digest.update(body)
        while remaining:
            block = zero if remaining >= len(zero) else zero[:remaining]
            handle.write(block)
            digest.update(block)
            remaining -= len(block)
    return digest.hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()
