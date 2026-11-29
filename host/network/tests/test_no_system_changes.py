"""Static scan: the network package must not change the OS or the router."""

from __future__ import annotations

import re
from pathlib import Path

# Whole-word commands and library names. Short tokens use a word boundary so
# "registry" and "description" are not false hits.
_FORBIDDEN = (
    r"\bnetsh\b",
    r"New-NetFirewallRule",
    r"\bpfctl\b",
    r"\bsocketfilterfw\b",
    r"\blaunchctl\b",
    r"\breg\b",
    r"\bsc\b",
    r"\bupnp\b",
    r"miniupnpc",
    r"natpmp",
    r"upnpy",
    r"async_upnp_client",
)


def test_network_package_does_not_call_system_or_upnp_tools() -> None:
    root = Path(__file__).resolve().parents[1]
    offenders: list[str] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if "tests" in path.parts or "__pycache__" in path.parts:
            continue
        if path.suffix not in {".py", ".md", ".txt"}:
            continue
        text = path.read_text(encoding="utf-8")
        for pattern in _FORBIDDEN:
            if re.search(pattern, text):
                offenders.append(f"{path.relative_to(root)}: {pattern}")
    assert offenders == []
