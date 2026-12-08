"""Light pollution from the Lorenz atlas tiles: zone colour -> LPI -> SQM -> Bortle, with a fake tile (no network)."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app import light_pollution as lp


def _tile(color):
    buf = io.BytesIO()
    Image.new("RGB", (1024, 1024), color).save(buf, "PNG")
    return buf.getvalue()


def test_zone_lpi_and_sqm_follow_the_atlas_scale():
    assert lp.zone_lpi("4a") == pytest.approx(3 ** 0.25)  # middle of 1 .. 1.73
    assert lp.zone_lpi("3b") < 1 < lp.zone_lpi("4a")
    assert lp.lpi_to_sqm(0) == pytest.approx(22.0)
    assert lp.lpi_to_sqm(1) == pytest.approx(22.0 - 2.5 * 0.30103, abs=1e-3)
    sqms = [lp.lpi_to_sqm(lp.zone_lpi(name)) for name, _ in lp.ZONES]
    assert sqms == sorted(sqms, reverse=True)


@pytest.mark.parametrize("zone,bortle", [("0", 1), ("2b", 3), ("4a", 5), ("6a", 7), ("7b", 9)])
def test_lookup_reads_the_tile_colour(tmp_path, zone, bortle):
    color = dict(lp.ZONES)[zone]
    urls = []
    result = lp.lookup(10.0, 20.0, http_get=lambda url: urls.append(url) or _tile(color), cache_dir=tmp_path, now=1_800_000_000)
    assert result["zone"] == zone
    assert result["bortle"] == bortle
    assert result["source"].startswith("World Atlas of Artificial Night Sky Brightness 2025")
    assert result["fetched_at"] == "2027-01-15T08:00:00Z"
    assert urls and "tiles2025/tile_6_" in urls[0]


def test_tile_is_cached_and_used_when_the_atlas_is_down(tmp_path):
    color = dict(lp.ZONES)["3a"]
    lp.lookup(1.0, 2.0, http_get=lambda url: _tile(color), cache_dir=tmp_path, now=1_800_000_000)

    def down(url):
        raise OSError("offline")

    assert lp.lookup(1.0, 2.0, http_get=down, cache_dir=tmp_path)["zone"] == "3a"
    with pytest.raises(lp.LightPollutionError):
        lp.lookup(1.0, 2.0, http_get=down, cache_dir=tmp_path / "empty")


def test_anti_aliased_pixels_snap_to_the_nearest_zone():
    assert lp.nearest_zone((35, 85, 210)) == "2b"
    assert lp.nearest_zone((1, 2, 0)) == "0"
    with pytest.raises(lp.LightPollutionError):
        lp.tile_pixel(89.0, 0.0)
