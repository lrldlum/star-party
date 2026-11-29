"""Drop files the Mac host app does not need, then report the largest paths.

The PyInstaller bundle collects whole scientific stacks, including tests and
static archives, and MLX's metallib is large enough that extra copies dominate
the .app. This keeps one copy of a duplicated library and removes the rest.
"""

from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path

_JUNK_PARTS = {
    "tests",
    "test",
    "__pycache__",
    "testing",
}
_JUNK_PREFIXES = (
    "torch",
    "cupy",
    "cupyx",
    "nvidia",
    "astrometry",
    "pyqt",
    "pyside",
    "tkinter",
    "qt",
)


def _astropy_tests_package(relative: Path) -> bool:
    """True for astropy/tests itself, which astropy/__init__.py imports."""
    parts = [part.lower() for part in relative.parts]
    for index in range(len(parts) - 1):
        if parts[index] == "astropy" and parts[index + 1] == "tests":
            return True
    return False


def should_drop(relative: Path) -> bool:
    """True for test trees, CUDA/Qt leftovers, and static archives.

    astropy/__init__.py imports astropy.tests.runner while loading, so that
    package stays. numpy, scipy, and nested astropy test data still go.
    """
    if relative.suffix == ".a":
        return True
    if _astropy_tests_package(relative):
        name = relative.name.lower()
        return name.startswith("test_") or relative.suffix.lower() in {".fits", ".npy", ".dat"}
    for part in relative.parts:
        lowered = part.lower()
        if lowered in _JUNK_PARTS or lowered.endswith(".tests"):
            return True
        if lowered.startswith(_JUNK_PREFIXES):
            return True
        if "astrometry" in lowered:
            return True
    return False


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def duplicate_libraries(app: Path) -> list[Path]:
    """Extra copies of the same .dylib, .so, or .metallib.

    Keep the Frameworks copy. Never remove the bundled cloudflared under
    Contents/Resources/bin.
    """
    groups: dict[tuple[str, str], list[Path]] = {}
    for path in app.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix not in {".dylib", ".so"}:
            continue
        rel = path.relative_to(app)
        if rel.parts[:3] == ("Contents", "Resources", "bin") and path.name == "cloudflared":
            continue
        key = (path.name, _hash(path))
        groups.setdefault(key, []).append(path)
    extras: list[Path] = []
    for copies in groups.values():
        if len(copies) < 2:
            continue
        copies.sort(key=lambda item: (0 if "Frameworks" in item.parts else 1, len(item.parts), str(item)))
        extras.extend(copies[1:])
    return extras


def largest_files(root: Path, limit: int = 20) -> list[tuple[int, str]]:
    rows: list[tuple[int, str]] = []
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        rows.append((path.stat().st_size, str(path.relative_to(root))))
    rows.sort(reverse=True)
    return rows[:limit]


def tree_bytes(root: Path) -> int:
    total = 0
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        total += path.stat().st_size
    return total


def _real_libmlx(directory: Path) -> bool:
    dylib = directory / "libmlx.dylib"
    return dylib.is_file() and not dylib.is_symlink()


def anchor_metallib(app: Path) -> Path | None:
    """Put one mlx.metallib beside each real libmlx.dylib.

    The loader looks in the dylib's own directory. PyInstaller stores the
    metallib as data and the dylib as a binary, so those directories differ.
    """
    sources = [path for path in app.rglob("mlx.metallib") if path.is_file() and not path.is_symlink()]
    dylibs = [path for path in app.rglob("libmlx.dylib") if path.is_file() and not path.is_symlink()]
    if not sources or not dylibs:
        return None
    source = max(sources, key=lambda path: path.stat().st_size)
    for dylib in dylibs:
        dest = dylib.parent / "mlx.metallib"
        if dest.is_file() and not dest.is_symlink():
            continue
        if dest.is_symlink():
            dest.unlink()
        shutil.copyfile(source, dest)
    beside = [path for path in app.rglob("mlx.metallib") if path.is_file() and not path.is_symlink() and _real_libmlx(path.parent)]
    if not beside:
        return None
    beside.sort(key=lambda item: (0 if "Frameworks" in item.parts else 1, len(item.parts)))
    return beside[0]


def extra_metallibs(app: Path) -> list[Path]:
    """Keep the metallib next to libmlx.dylib. Further copies are the same file."""
    found = [path for path in app.rglob("mlx.metallib") if path.is_file() and not path.is_symlink()]
    if len(found) < 2:
        return []
    found.sort(
        key=lambda item: (
            0 if _real_libmlx(item.parent) else 1,
            0 if "Frameworks" in item.parts else 1,
            len(item.parts),
        )
    )
    return found[1:]


def prune(app: Path) -> tuple[int, int]:
    """Delete junk and extra metallibs. Returns (removed_files, removed_bytes)."""
    kept = anchor_metallib(app)
    if kept is not None:
        print(f"metallib_kept={kept.relative_to(app)}")
    removed_files = 0
    removed_bytes = 0
    victims: list[Path] = []
    for path in list(app.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        if should_drop(path.relative_to(app)):
            victims.append(path)
    victims.extend(extra_metallibs(app))
    seen: set[Path] = set()
    for path in victims:
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        size = path.stat().st_size
        path.unlink()
        removed_files += 1
        removed_bytes += size
    for directory in sorted((p for p in app.rglob("*") if p.is_dir()), key=lambda item: len(item.parts), reverse=True):
        try:
            directory.rmdir()
        except OSError:
            pass
    return removed_files, removed_bytes


def report(root: Path, label: str) -> None:
    print(f"{label}_bytes={tree_bytes(root)}")
    for size, name in largest_files(root):
        print(f"{label}_path\t{size}\t{name}")


def main(argv: list[str]) -> int:
    if not argv:
        raise SystemExit("usage: prune_app.py APP [--report-only]")
    app = Path(argv[0])
    if argv[1:] == ["--report-only"]:
        report(app, "size")
        return 0
    report(app, "before")
    files, nbytes = prune(app)
    print(f"pruned_files={files}")
    print(f"pruned_bytes={nbytes}")
    report(app, "after")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
