"""Write a macOS .icns from a Star Party PNG. Uses PNG payloads (macOS 10.7+).

The approved frames-and-star icons ship as starparty_app.icns and
starparty_installer.icns. This helper rebuilds an .icns from
starparty_app_icon.png or starparty_installer_icon.png when a build needs it.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

# OSType -> pixel size. PNG data is accepted for these types.
TYPES = (
    (b"icp4", 16),
    (b"icp5", 32),
    (b"icp6", 64),
    (b"ic07", 128),
    (b"ic08", 256),
    (b"ic09", 512),
    (b"ic10", 1024),
    (b"ic11", 32),
    (b"ic12", 64),
    (b"ic13", 256),
    (b"ic14", 512),
)


def _png_bytes(src: Path, size: int) -> bytes:
    from io import BytesIO

    from PIL import Image

    image = Image.open(src).convert("RGBA")
    image = image.resize((size, size), Image.Resampling.LANCZOS)
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def write_icns(src: Path, dest: Path) -> None:
    chunks = []
    for ostype, size in TYPES:
        data = _png_bytes(src, size)
        chunks.append(ostype + struct.pack(">I", 8 + len(data)) + data)
    body = b"".join(chunks)
    dest.write_bytes(b"icns" + struct.pack(">I", 8 + len(body)) + body)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        raise SystemExit("usage: make_icns.py SOURCE.png DEST.icns")
    write_icns(Path(argv[0]), Path(argv[1]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
