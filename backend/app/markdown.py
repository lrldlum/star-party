"""A small markdown renderer for the in-app guides."""

from __future__ import annotations

from pathlib import Path

import html
import re


def render_markdown(source: str) -> str:
    lines = source.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    paragraph: list[str] = []
    in_code = False
    code: list[str] = []
    list_tag = ""

    def flush_paragraph() -> None:
        nonlocal paragraph
        if paragraph:
            out.append(f"<p>{inline(' '.join(paragraph))}</p>")
            paragraph = []

    def close_list() -> None:
        nonlocal list_tag
        if list_tag:
            out.append(f"</{list_tag}>")
            list_tag = ""

    for line in lines:
        if line.startswith("```"):
            if in_code:
                out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
                code = []
                in_code = False
            else:
                flush_paragraph()
                close_list()
                in_code = True
            continue
        if in_code:
            code.append(line)
            continue
        if not line.strip():
            flush_paragraph()
            close_list()
            continue
        if line.startswith("#"):
            flush_paragraph()
            close_list()
            level = len(line) - len(line.lstrip("#"))
            level = min(max(level, 1), 3)
            text = inline(line[level:].strip())
            out.append(f"<h{level}>{text}</h{level}>")
            continue
        if line.startswith("> "):
            flush_paragraph()
            close_list()
            out.append(f"<blockquote><p>{inline(line[2:].strip())}</p></blockquote>")
            continue
        if re.match(r"^[-*] ", line):
            flush_paragraph()
            if list_tag != "ul":
                close_list()
                out.append("<ul>")
                list_tag = "ul"
            out.append(f"<li>{inline(line[2:].strip())}</li>")
            continue
        if re.match(r"^\d+\. ", line):
            flush_paragraph()
            if list_tag != "ol":
                close_list()
                out.append("<ol>")
                list_tag = "ol"
            out.append(f"<li>{inline(re.sub(r'^\d+\. ', '', line))}</li>")
            continue
        paragraph.append(line.strip())
    flush_paragraph()
    close_list()
    return "\n".join(out)


def inline(text: str) -> str:
    escaped = html.escape(text)
    escaped = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", _image, escaped)
    escaped = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", lambda match: f'<a href="{html.escape(match.group(2))}">{match.group(1)}</a>', escaped)
    escaped = re.sub(r"`([^`]+)`", lambda match: f"<code>{match.group(1)}</code>", escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", lambda match: f"<strong>{match.group(1)}</strong>", escaped)
    return escaped


_GUIDE_IMAGES = Path(__file__).resolve().parents[2] / "docs" / "images"


def _image(match: re.Match) -> str:
    alt = match.group(1)
    src = match.group(2)
    if src.startswith("images/"):
        name = src[len("images/") :]
        if not (_GUIDE_IMAGES / name).is_file():
            # The guide refers to an image that is not shipped: skip it instead of a broken image.
            return ""
        src = "/guide-media/" + name
    return (f'<figure><img src="{html.escape(src)}" alt="{alt}" '
            f'onerror="this.closest(\'figure\').style.display=\'none\'"><figcaption>{alt}</figcaption></figure>')
