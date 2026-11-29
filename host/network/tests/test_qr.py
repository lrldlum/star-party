"""SVG QR codes: closed XML, and a decode that matches the input."""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET

import pytest

from host.network import create_manager
from host.network.qr import qr_modules, qr_svg, version_bits
from host.network.tests.fakes import FakePlatform, free_port

zxingcpp = pytest.importorskip("zxingcpp")


def _invite(length: int) -> str:
    prefix = "http://10.1.2.3:49152/join?invite=spi_"
    return prefix + ("a" * (length - len(prefix)))


CASES = [
    "Star Party",
    "café party",
    _invite(100),
    "M42-guest",
    "Q" * 512,
]


def _assert_closed(svg: str) -> list[list[bool]]:
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    lowered = svg.lower()
    for banned in (
        "href",
        "xlink",
        "<image",
        "<script",
        "url(",
        "<!doctype",
        "<!entity",
        "foreignobject",
    ):
        assert banned not in lowered
    view = root.attrib["viewBox"].split()
    size = int(float(view[2]))
    assert size == int(float(view[3]))
    grid = [[False] * size for _ in range(size)]
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag != "rect" or element.attrib.get("width") != "1":
            continue
        fill = element.attrib.get("fill", "").lower()
        assert fill == "#000000"
        grid[int(element.attrib["y"])][int(element.attrib["x"])] = True
    return grid


def _decode(grid: list[list[bool]]) -> str:
    scale = 4
    height = len(grid) * scale
    width = len(grid[0]) * scale
    buffer = bytearray([255]) * (height * width)
    for row, line in enumerate(grid):
        for col, dark in enumerate(line):
            if not dark:
                continue
            for dy in range(scale):
                for dx in range(scale):
                    y = row * scale + dy
                    x = col * scale + dx
                    buffer[y * width + x] = 0
    view = memoryview(buffer).cast("B", (height, width))
    found = zxingcpp.read_barcodes(
        view,
        formats=zxingcpp.BarcodeFormat.QRCode,
        is_pure=True,
        try_rotate=False,
        try_downscale=False,
    )
    assert found, "QR did not decode"
    assert not found[0].error
    return found[0].text


@pytest.mark.parametrize("text", CASES)
def test_svg_decodes_to_the_input(text: str) -> None:
    assert len(text) <= 512
    started = time.monotonic()
    svg = qr_svg(text)
    elapsed = time.monotonic() - started
    assert elapsed < 2
    decoded = _decode(_assert_closed(svg))
    assert decoded == text


def test_manager_qr_matches_the_module_helper() -> None:
    port = free_port()
    manager = create_manager({"port": port}, FakePlatform(), port)
    text = _invite(100)
    assert len(text) == 100
    assert manager.qr_svg(text) == qr_svg(text)
    modules = qr_modules(text)
    assert modules and len(modules) == len(modules[0])


def test_over_512_characters_is_rejected() -> None:
    with pytest.raises(ValueError, match="512"):
        qr_svg("Z" * 513)


def test_version_information_matches_the_iso_table() -> None:
    assert version_bits(7) == 0x07C94
    assert version_bits(40) == 0x28C69
