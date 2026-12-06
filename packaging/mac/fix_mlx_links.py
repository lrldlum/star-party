"""Point mlx's @rpath dependencies at the libraries shipped next to them.

The extension asks dyld for @rpath/libmlx.dylib. In the .app that library lives
in mlx/lib next to the extension (@loader_path/lib) or in the same directory.
This runs on macOS after PyInstaller. It does not use a Developer ID.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

LINKED = {"libmlx.dylib", "libjaccl.dylib"}


def replacement(dep: str, here: set[str], in_lib: set[str]) -> str | None:
    base = Path(dep).name
    if base not in LINKED:
        return None
    if base in in_lib:
        return f"@loader_path/lib/{base}"
    if base in here:
        return f"@loader_path/{base}"
    return None


def _otool_deps(path: Path) -> list[str]:
    completed = subprocess.run(["otool", "-L", str(path)], check=True, capture_output=True, text=True)
    lines = completed.stdout.splitlines()[1:]
    return [line.split()[0] for line in lines if line.strip()]


def retarget(path: Path) -> list[tuple[str, str]]:
    directory = path.parent
    here = {item.name for item in directory.iterdir()} if directory.is_dir() else set()
    lib = directory / "lib"
    in_lib = {item.name for item in lib.iterdir()} if lib.is_dir() else set()
    changes: list[tuple[str, str]] = []
    for dep in _otool_deps(path):
        new = replacement(dep, here, in_lib)
        if new is None or new == dep:
            continue
        subprocess.run(["install_name_tool", "-change", dep, new, str(path)], check=True)
        changes.append((dep, new))
    return changes


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        raise SystemExit("usage: fix_mlx_links.py APP")
    app = Path(argv[0])
    changed = 0
    for path in app.rglob("*"):
        if not path.is_file():
            continue
        if "mlx" not in path.parts:
            continue
        if path.suffix not in {".so", ".dylib"}:
            continue
        changed += len(retarget(path))
    print(f"mlx load commands retargeted: {changed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
