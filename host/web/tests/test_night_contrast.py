"""Night muted text stays at least 4.5:1 after the red multiply overlay."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _channel(value: int) -> float:
    s = value / 255
    return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4


def _luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = rgb
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def _contrast(fg: tuple[int, int, int], bg: tuple[int, int, int]) -> float:
    lighter = max(_luminance(fg), _luminance(bg))
    darker = min(_luminance(fg), _luminance(bg))
    return (lighter + 0.05) / (darker + 0.05)


def _hex(text: str) -> tuple[int, int, int]:
    return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _multiply(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    return (rgb[0], 0, 0)


def _muted(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.search(r"html\.night[^{]*\{[^}]*--muted:\s*#([0-9a-fA-F]{6})", text)
    assert match, path
    return match.group(1).lower()


def test_shared_night_muted_clears_aa_under_the_red_overlay() -> None:
    host = _muted(ROOT / "host" / "web" / "static" / "css" / "host.css")
    uploader = _muted(ROOT / "host" / "uploader" / "static" / "index.html")
    assert host == uploader == "f03a2a"
    seen = _multiply(_hex(host))
    assert _contrast(seen, (0, 0, 0)) >= 4.5


def test_night_buttons_clear_aa_under_the_red_overlay() -> None:
    css = (ROOT / "host" / "web" / "static" / "css" / "host.css").read_text(encoding="utf-8")
    match = re.search(r"html\.night button:not\(\.primary\):not\(\.danger-fill\) \{[^}]*background:\s*#([0-9a-fA-F]{6})", css)
    text = re.search(r"html\.night[^{]*\{[^}]*--text:\s*#([0-9a-fA-F]{6})", css)
    assert match and text
    seen_bg = _multiply(_hex(match.group(1)))
    seen_fg = _multiply(_hex(text.group(1)))
    assert _contrast(seen_fg, seen_bg) >= 4.5


def test_night_idle_badge_clears_aa_under_the_red_overlay() -> None:
    css = (ROOT / "host" / "web" / "static" / "css" / "host.css").read_text(encoding="utf-8")
    block = re.search(r"html\.night \.badge-idle \{([^}]*)\}", css)
    text = re.search(r"html\.night[^{]*\{[^}]*--text:\s*#([0-9a-fA-F]{6})", css)
    assert block and text
    bg = re.search(r"background:\s*#([0-9a-fA-F]{6})", block.group(1))
    assert bg
    assert _contrast(_multiply(_hex(text.group(1))), _multiply(_hex(bg.group(1)))) >= 4.5


def test_day_live_badge_uses_dark_text_on_coral() -> None:
    theme = (ROOT / "mobile" / "src" / "theme.ts").read_text(encoding="utf-8")
    ui = (ROOT / "mobile" / "src" / "v5" / "ui.tsx").read_text(encoding="utf-8")
    coral = re.search(r'live:\s*\{[^}]*backgroundColor:\s*"#([0-9A-Fa-f]{6})"', ui)
    ink = re.search(r'liveText:\s*\{[^}]*color:\s*"#([0-9A-Fa-f]{6})"', ui)
    assert coral and ink
    assert _contrast(_hex(ink.group(1)), _hex(coral.group(1))) >= 4.5
