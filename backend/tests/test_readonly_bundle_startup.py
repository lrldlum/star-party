"""A read-only app bundle must still start. Writable state stays in DATA_DIR."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _make_readonly(path: Path) -> None:
    for current, dirs, files in os.walk(path):
        for name in files:
            target = Path(current) / name
            target.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        for name in dirs:
            target = Path(current) / name
            target.chmod(0o555)
    path.chmod(0o555)


def _make_writable(path: Path) -> None:
    for current, dirs, files in os.walk(path):
        Path(current).chmod(0o755)
        for name in dirs:
            (Path(current) / name).chmod(0o755)
        for name in files:
            (Path(current) / name).chmod(0o644)


def test_guide_media_does_not_mkdir_inside_the_code_tree() -> None:
    source = (ROOT / "backend" / "app" / "main.py").read_text(encoding="utf-8")
    assert "_GUIDE_MEDIA.mkdir" not in source
    assert "guide_media_dir" in source


def test_backend_starts_when_the_bundle_is_read_only(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    data = tmp_path / "data"
    home = tmp_path / "home"
    data.mkdir()
    home.mkdir()
    shutil.copytree(ROOT / "backend" / "app", bundle / "backend" / "app", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copytree(ROOT / "host", bundle / "host", ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests"))
    images = bundle / "docs" / "images"
    images.mkdir(parents=True)
    (images / "guide.png").write_bytes(b"png")
    _make_readonly(bundle)
    script = textwrap.dedent(
        """
        import os
        from pathlib import Path
        bundle = Path(os.environ["BUNDLE"])
        # Importing the backend is the startup path that used to mkdir inside the bundle.
        import app.main as main
        assert main._GUIDE_MEDIA.is_dir()
        assert bundle in main._GUIDE_MEDIA.resolve().parents or main._GUIDE_MEDIA.resolve() == (bundle / "docs" / "images").resolve()
        # The code tree stayed read-only: creating a sibling must fail.
        probe = bundle / "docs" / "should-not-write"
        try:
            probe.mkdir()
        except OSError:
            pass
        else:
            raise SystemExit("bundle was writable")
        print("readonly-ok")
        """
    )
    env = os.environ.copy()
    env.update({
        "BUNDLE": str(bundle),
        "DATA_DIR": str(data),
        "STARPARTY_HOME": str(home),
        "HOST_MODE": "1",
        "STORAGE_BACKEND": "local",
        "STACK_BACKEND": "cpu",
        "JWT_SECRET": "unit-test-secret-not-the-default",
        "DATABASE_URL": "sqlite:///" + str(data / "host.sqlite"),
        "PYTHONPATH": str(bundle) + os.pathsep + str(bundle / "backend"),
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    try:
        done = subprocess.run(
            [sys.executable, "-c", script],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert done.returncode == 0, done.stdout + done.stderr
        assert "readonly-ok" in done.stdout
        assert not (bundle / "docs" / "should-not-write").exists()
    finally:
        _make_writable(bundle)


def test_missing_bundle_images_write_only_under_data_dir(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    data = tmp_path / "data"
    data.mkdir()
    shutil.copytree(ROOT / "backend" / "app", bundle / "backend" / "app", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    _make_readonly(bundle)
    script = textwrap.dedent(
        """
        import os
        from pathlib import Path
        import app.main as main
        media = main._GUIDE_MEDIA.resolve()
        data = Path(os.environ["DATA_DIR"]).resolve()
        assert data in media.parents or media == data / "guide-media"
        assert media.is_dir()
        print("fallback-ok")
        """
    )
    env = os.environ.copy()
    env.update({
        "DATA_DIR": str(data),
        "HOST_MODE": "1",
        "STORAGE_BACKEND": "local",
        "STACK_BACKEND": "cpu",
        "JWT_SECRET": "unit-test-secret-not-the-default",
        "DATABASE_URL": "sqlite:///" + str(data / "host.sqlite"),
        "PYTHONPATH": str(bundle / "backend"),
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    try:
        done = subprocess.run(
            [sys.executable, "-c", script],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert done.returncode == 0, done.stdout + done.stderr
        assert "fallback-ok" in done.stdout
        assert (data / "guide-media").is_dir()
        assert not (bundle / "docs").exists()
    finally:
        _make_writable(bundle)
