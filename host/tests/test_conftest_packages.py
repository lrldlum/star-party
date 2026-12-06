"""CI runs `pytest host backend`. A bare tests/conftest.py is imported as tests.conftest
and shadows backend/tests/conftest.py. Every host tests directory that has a
conftest must be a package, and so must each parent under host/, so pytest
loads it as host.<area>.tests.conftest.

The Windows fcntl stand-in lives in host/platform/tests/test_windows.py.
That directory must not grow a conftest.py again: a bare one shadows the
backend suite.
"""

from __future__ import annotations

import importlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOST = ROOT / "host"


def missing_test_package_inits(host_root: Path) -> list[Path]:
    """Directories that keep a host conftest from loading under its package name."""
    missing: list[Path] = []
    seen: set[Path] = set()
    for conftest in host_root.rglob("conftest.py"):
        tests_dir = conftest.parent
        if tests_dir.name != "tests":
            continue
        current = tests_dir
        while True:
            init = current / "__init__.py"
            if not init.is_file() and current not in seen:
                seen.add(current)
                missing.append(current)
            if current == host_root:
                break
            parent = current.parent
            if parent == current:
                break
            current = parent
    return missing


def test_host_test_dirs_with_conftest_are_packages():
    missing = missing_test_package_inits(HOST)
    assert missing == [], "add __init__.py so these load under host.*: " + ", ".join(
        str(path.relative_to(ROOT)) for path in missing
    )
    found = False
    for conftest in sorted(HOST.rglob("conftest.py")):
        if conftest.parent.name != "tests":
            continue
        found = True
        module_name = ".".join(conftest.relative_to(ROOT).with_suffix("").parts)
        module = importlib.import_module(module_name)
        assert module.__name__ == module_name
    assert found, "host/tests/conftest.py should still load as host.tests.conftest"


def test_missing_init_is_reported(tmp_path: Path):
    host_root = tmp_path / "host"
    bare = host_root / "network" / "tests"
    bare.mkdir(parents=True)
    (bare / "conftest.py").write_text("def pytest_configure(config):\n    pass\n", encoding="utf-8")
    (host_root / "__init__.py").write_text("", encoding="utf-8")
    missing = missing_test_package_inits(host_root)
    assert bare in missing
    assert host_root / "network" in missing
    (bare / "__init__.py").write_text("", encoding="utf-8")
    (host_root / "network" / "__init__.py").write_text("", encoding="utf-8")
    assert missing_test_package_inits(host_root) == []
