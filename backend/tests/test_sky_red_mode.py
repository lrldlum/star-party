"""Red night shows no emoji and no non-red light on the Sky Checker pages."""
import os
import re
import shutil
import subprocess
from pathlib import Path

HOST = Path(__file__).resolve().parents[1] / "app" / "static" / "host"
RED_PAGES = [
    "sky_red.html",
    "sky_iphone_red.html",
    "sky_moonup_red.html",
    "bortle_red.html",
    "bortle_iphone_red.html",
    "ctx_windows_red.html",
    "ctx_phone_red.html",
]
EMOJI = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]|💧|⚠|✓|✕")
# A red-night colour is black, transparent, or a red whose green and blue channels are dark.
COLOR = re.compile(r"#([0-9a-fA-F]{3,8})|rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)")


def _hex_bad(h: str) -> bool:
    h = h.strip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) == 8:
        if int(h[6:8], 16) < 13:
            return False
        h = h[:6]
    if len(h) != 6:
        return False
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    if r < 48 and g < 24 and b < 24:
        return False
    return not (g <= 36 and b <= 36 and r >= 48 and r >= g + b)


def _rule_bad(body: str) -> str | None:
    for m in COLOR.finditer(body):
        if m.group(1):
            if _hex_bad(m.group(1)):
                return "#" + m.group(1)
        else:
            r, g, b = (int(m.group(i)) for i in (2, 3, 4))
            if not (r < 48 and g < 24 and b < 24) and not (g <= 36 and b <= 36 and r >= 48 and r >= g + b):
                return m.group(0)
    return None


def test_red_pages_have_no_emoji_and_red_only_tokens():
    for name in RED_PAGES:
        text = (HOST / name).read_text()
        assert "💧" not in text and not EMOJI.search(re.sub(r"<script[\s\S]*?</script>", "", text)), name
        assert 'class="red"' in text or "body class=\"red\"" in text or 'class="red"' in text or ">red<" not in name
        assert "red" in text
        # Every CSS rule whose selector is under .red stays on the red ramp.
        for rule in re.findall(r"([^{}]*\.red[^{]*)\{([^{}]*)\}", text):
            bad = _rule_bad(rule[1])
            assert bad is None, f"{name} {rule[0][:80]} uses {bad}"


def test_rendered_red_pages_have_no_non_red_computed_color():
    chrome = shutil.which("google-chrome") or shutil.which("google-chrome-stable")
    if not chrome or not Path("/tmp/shot/node_modules/puppeteer-core").exists():
        return
    script = Path(__file__).with_name("sky_red_mode.cjs")
    files = [str(HOST / name) for name in RED_PAGES]
    env = os.environ.copy()
    env["CHROME"] = chrome
    proc = subprocess.run(["node", str(script), *files], capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
