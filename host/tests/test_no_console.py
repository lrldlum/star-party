"""Windows console programs must not flash a terminal. Every host subprocess call hides it."""
from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

HOST = Path(__file__).resolve().parents[1]
FLAG = 0x08000000


def _calls(path: Path) -> list[ast.Call]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in {"run", "Popen"} and isinstance(func.value, ast.Name) and func.value.id == "subprocess":
            found.append(node)
    return found


def test_every_host_subprocess_call_sets_create_no_window():
    missing = []
    for path in sorted(HOST.rglob("*.py")):
        if "tests" in path.parts:
            continue
        source = path.read_text(encoding="utf-8")
        for node in _calls(path):
            segment = ast.get_source_segment(source, node) or ""
            if "CREATE_NO_WINDOW" not in segment:
                missing.append(f"{path.relative_to(HOST)}:{node.lineno}")
    assert missing == []


def test_route_netsh_and_arp_pass_the_flag(monkeypatch):
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", FLAG, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    seen: list[int] = []

    def fake_run(*_args, **kwargs):
        seen.append(int(kwargs.get("creationflags") or 0))

        class Done:
            returncode = 0
            stdout = ""
            stderr = ""

        return Done()

    monkeypatch.setattr(subprocess, "run", fake_run)
    from host.asiair.locate_live import _arp_command
    from host.platform.windows import WindowsPlatform, _powershell_adapter_rows

    WindowsPlatform()._route_rows()
    WindowsPlatform()._wlan_interfaces_text()
    _powershell_adapter_rows()
    _arp_command()
    assert seen, "the host commands did not run"
    assert all(flag & FLAG for flag in seen)
