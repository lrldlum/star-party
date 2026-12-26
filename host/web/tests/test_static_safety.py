"""The host page must stay local, CSP-friendly, and free of inline handlers."""

from __future__ import annotations

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "static"
SUFFIXES = {".html", ".css", ".js", ".mjs"}
FORBIDDEN = (
    "http://",
    "https://",
    "javascript:",
    "sessionStorage",
    "indexedDB",
    "document.cookie",
    "innerHTML",
    "outerHTML",
    "insertAdjacentHTML",
    "document.write",
    "eval(",
    "new Function",
    "console.",
    "style=",
    "@import",
    "__mock",
    "hk_test_fixture",
)
HANDLER = re.compile(r"\son[a-z]+\s*=", re.IGNORECASE)
PROTOCOL_RELATIVE = re.compile(r"""(?:href|src)\s*=\s*["']//""")


def _files() -> list[Path]:
    found = [path for path in STATIC.rglob("*") if path.suffix in SUFFIXES and path.is_file()]
    if not found:
        raise AssertionError("no static files")
    return found


def test_static_files_do_not_reference_the_network_or_unsafe_dom() -> None:
    for path in _files():
        text = path.read_text(encoding="utf-8")
        for token in FORBIDDEN:
            if token in text:
                raise AssertionError(f"{path.name} contains {token}")
        if HANDLER.search(text):
            raise AssertionError(f"{path.name} has an inline event handler")
        if PROTOCOL_RELATIVE.search(text):
            raise AssertionError(f"{path.name} has a protocol-relative URL")
        if "localStorage" in text:
            for key in re.findall(r"localStorage\.(?:get|set)Item\(\s*['\"]([^'\"]+)", text):
                if key not in {"sp-dim", "sp-night", "sp-night-canvas", "sp-appearance"}:
                    raise AssertionError(f"{path.name} stores {key}")


def test_scripts_and_styles_are_external() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    scripts = re.findall(r"<script\b([^>]*)>", html, flags=re.IGNORECASE)
    if not scripts:
        raise AssertionError("the page has no script")
    inline = 0
    for attrs in scripts:
        if "src=" not in attrs:
            inline += 1
            continue
        if "type=\"module\"" not in attrs and "type='module'" not in attrs:
            raise AssertionError("the page script is not a module")
    if inline != 1 or "sp-night" not in html or "documentElement" not in html:
        raise AssertionError("the night boot script must be the only inline script")
    if "<style" in html.lower():
        raise AssertionError("the page has an inline style block")
    if 'href="css/host.css"' not in html:
        raise AssertionError("the stylesheet is not a local file")
