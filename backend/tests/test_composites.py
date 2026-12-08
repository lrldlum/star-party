import struct

import numpy as np
import pytest

from app.engine.composites import render_composite, write_composite
from app.engine.split_masters import SplitMasters


SHAPE = (8, 11)


def _masters(channels):
    masters = SplitMasters(SHAPE)
    for index, channel in enumerate(channels):
        plane = np.full(SHAPE, 100 + 70 * index, dtype=np.float32)
        plane[1:3, index] += (index + 1) * 4
        masters.add("synthetic", plane, np.ones(SHAPE), channel)
    return masters


@pytest.mark.parametrize(
    "palette,channels,locations",
    [
        ("RGB", ("R", "G", "B"), (0, 1, 2)),
        ("SHO", ("Ha", "OIII", "SII"), (2, 0, 1)),
        ("HOO", ("OIII", "Ha"), (1, 0, 0)),
    ],
)
def test_palette_mapping_and_background(palette, channels, locations):
    image = render_composite(_masters(channels), palette)
    assert image.shape == (*SHAPE, 3)
    assert image.dtype == np.float32
    expected = np.zeros_like(image)
    for index, x in enumerate(locations):
        expected[1:3, x, index] = 1
    np.testing.assert_allclose(image, expected)


def test_preview_and_float_array(tmp_path):
    png, array = write_composite(tmp_path, _masters(("R", "G", "B")), "rgb")
    header = png.read_bytes()
    assert header[:8] == b"\x89PNG\r\n\x1a\n"
    assert header[12:16] == b"IHDR"
    assert struct.unpack(">IIBBBBB", header[16:29]) == (SHAPE[1], SHAPE[0], 16, 2, 0, 0, 0)
    image = np.load(array, allow_pickle=False)
    assert image.dtype == np.float32
    assert image.shape == (*SHAPE, 3)
    np.testing.assert_array_equal(image, render_composite(_masters(("R", "G", "B")), "RGB"))


def test_missing_channels(tmp_path):
    masters = _masters(("R", "B"))
    rgb = render_composite(masters, "RGB")
    np.testing.assert_array_equal(rgb[..., 1], 0)
    assert rgb[..., 0].max() == pytest.approx(1)
    assert rgb[..., 2].max() == pytest.approx(1)
    np.testing.assert_array_equal(rgb, render_composite(masters, "LRGB"))
    assert write_composite(tmp_path, masters, "SHO") is None
    assert not list(tmp_path.iterdir())


def test_lrgb_uses_luminance_and_retains_color():
    masters = _masters(("R", "G", "B"))
    luminance = np.full(SHAPE, 400, dtype=np.float32)
    luminance[1, :4] += (4, 8, 20, 0)
    weights = np.ones(SHAPE)
    weights[2, :] = 0
    masters.add("synthetic", luminance, weights, "L")
    l_only = SplitMasters(SHAPE)
    l_only.add("synthetic", luminance, weights, "L")

    image = render_composite(masters, "LRGB")
    grayscale = render_composite(l_only, "LRGB")
    np.testing.assert_array_equal(grayscale[..., 0], grayscale[..., 1])
    np.testing.assert_array_equal(grayscale[..., 1], grayscale[..., 2])
    np.testing.assert_allclose(
        (image @ [0.2126, 0.7152, 0.0722])[weights > 0],
        grayscale[..., 0][weights > 0],
        atol=1e-7,
    )
    assert 0 < grayscale[1, 0, 0] < grayscale[1, 1, 0] < grayscale[1, 2, 0]
    assert image[1, 0, 0] > image[1, 0, 1]
    np.testing.assert_allclose(image[2], render_composite(masters, "RGB")[2], atol=1e-7)


def test_linked_stretch_keeps_color_gain_ratios():
    masters = _masters(())
    plane = np.zeros(SHAPE, dtype=np.float32)
    plane[2:4, 2:4] = 1
    plane[0, 0] = 0.1
    for channel in "RGB":
        masters.add("synthetic", plane, np.ones(SHAPE), channel)
    red, green, blue = render_composite(masters, "RGB", gains=(2, 1, 0.5))[0, 0]
    assert green > 0.1
    assert red == pytest.approx(2 * green)
    assert blue == pytest.approx(0.5 * green)
