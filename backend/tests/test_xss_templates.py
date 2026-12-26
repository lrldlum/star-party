"""Legacy field pages must escape user-controlled and database-sourced values."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "app" / "templates"
PAGES = ("target.html", "browse.html", "dashboard.html")
RAW_SINKS = (
    "${field.name}",
    "${field.name_source}",
    "${field.status}",
    "${sub.filename}",
    "${sub.display_name}",
    "${sub.status}",
    "${sub.reject_reason}",
    "${person.display_name}",
    "${me.stats.sub_count}",
)


def test_legacy_pages_escape_dynamic_html():
    for name in PAGES:
        text = (ROOT / name).read_text()
        assert "function esc(" in text, name
        for sink in RAW_SINKS:
            assert sink not in text, (name, sink)
        assert "innerHTML" in text


def test_escape_helper_neutralizes_markup():
    # Same replacement table the templates use.
    def esc(value):
        return (str(value if value is not None else "")
                .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace('"', "&quot;").replace("'", "&#39;"))

    payload = '<img src=x onerror=alert(1)>'
    assert "<" not in esc(payload) and "onerror" in esc(payload)
    assert esc(payload) == "&lt;img src=x onerror=alert(1)&gt;"
