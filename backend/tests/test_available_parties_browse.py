"""Template C browse tokens and CSS brace balance for Available Star Parties."""
from pathlib import Path

CSS = Path(__file__).resolve().parents[1] / "app" / "static" / "starboard" / "starboard.css"
JOIN = Path(__file__).resolve().parents[2] / "mobile" / "src" / "StarboardJoin.tsx"
TILE = Path(__file__).resolve().parents[2] / "mobile" / "src" / "AlbumPartyTile.tsx"


def test_available_parties_css_braces_stay_balanced():
    css = CSS.read_text(encoding="utf-8")
    assert css.count("{") == css.count("}")


def test_template_c_browse_tokens_are_present():
    css = CSS.read_text(encoding="utf-8")
    assert "--sb-bg: #101216;" in css.split("html.night", 1)[0]
    assert "#101216" in css
    assert "rgba(24, 26, 31, .78)" in css
    assert "blur(40px) saturate(160%)" in css
    assert "--sb-sidebar: 216px" in css
    assert "blur(90px) saturate(185%) brightness(1.12)" in css
    join = JOIN.read_text(encoding="utf-8")
    tile = TILE.read_text(encoding="utf-8")
    assert "Available Star Parties" in join
    assert "Starting Tonight" in join
    assert "join acc" in tile
    assert "LIVE" in tile
    light = (CSS.parent / "light_overrides.css").read_text(encoding="utf-8")
    assert ".sb-browse-filters select" in light
    assert "color: #1D1D1F" in light
