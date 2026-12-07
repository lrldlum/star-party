"""The installer payload, laid on the TUF package 60bb9dd, must import create_app.

Config and data that already live beside that package are not part of the payload.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DESKTOP = REPO / "packaging" / "windows" / "desktop"
BASE = "60bb9dd3cb5b3afe3b67b0586fa09b4dbc95ebe4"


def _apply(checkout: Path, overlay: Path) -> None:
    for src in overlay.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(overlay).as_posix()
        if rel.startswith("python/"):
            continue
        dest_rel = rel[4:] if rel.startswith("app/") else rel
        parts = dest_rel.split("/")
        if parts[-1] in {"config.json", "secrets.json"}:
            continue
        if any(part in {"data", "spool", "logs", "stacks"} for part in parts):
            continue
        dest = checkout / dest_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)


def test_overlay_on_60bb9dd_runs_create_app(tmp_path):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    archive = subprocess.check_output(["git", "-C", str(REPO), "archive", BASE])
    subprocess.run(["tar", "-x", "-C", str(checkout)], input=archive, check=True)
    config = checkout / "config.json"
    config.write_text('{"asiair":{"manual_host":"192.168.40.200"}}\n', encoding="utf-8")
    kept = checkout / "data" / "spool" / "keep.txt"
    kept.parent.mkdir(parents=True)
    kept.write_text("keep", encoding="utf-8")

    overlay = tmp_path / "overlay"
    subprocess.check_call(["node", "overlay.js", str(REPO), str(overlay)], cwd=DESKTOP)
    assert (overlay / "app" / "host" / "core" / "app.py").is_file()
    assert (overlay / "app" / "backend" / "app" / "static" / "host" / "sky.html").is_file()
    assert not (overlay / "app" / "host" / "tests").exists()
    _apply(checkout, overlay)
    assert "192.168.40.200" in config.read_text(encoding="utf-8")
    assert kept.read_text(encoding="utf-8") == "keep"

    script = textwrap.dedent(
        """
        import os, sys
        from pathlib import Path
        root = Path(sys.argv[1])
        os.chdir(root)
        sys.path[:0] = [str(root), str(root / "backend")]
        os.environ["HOST_MODE"] = "1"
        os.environ["JWT_SECRET"] = "unit-test-secret-not-the-default"
        os.environ["DATABASE_URL"] = "sqlite:///" + str(root / "t.db")
        os.environ["DATA_DIR"] = str(root / "data")
        os.environ["STORAGE_BACKEND"] = "local"
        os.environ["STACK_BACKEND"] = "cpu"
        from host.core.app import build_state, create_app
        from host.core.config import default_config
        from host.platform.fake import FakePlatform
        cfg = default_config()
        cfg["port"] = 8765
        state = build_state(
            root=root, config=cfg, secrets_data={"host_key": "k" * 16},
            port=8765, platform=FakePlatform(), stubs=True, data_dir=root / "data",
        )
        app = create_app(state, mount_backend=True)
        paths = [getattr(route, "path", "") for route in app.router.routes]
        assert "/host/dashboard" in paths
        assert any(getattr(route, "path", "") == "/dashboard" for route in app.router.routes)
        print("create_app-ok")
        """
    )
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    done = subprocess.run(
        [sys.executable, "-c", script, str(checkout)],
        cwd=checkout,
        env=env,
        text=True,
        capture_output=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stdout + "\n" + done.stderr
    assert "create_app-ok" in done.stdout
