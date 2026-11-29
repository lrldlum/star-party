"""`python -m host.uploader.run` — guest uploader status page on 127.0.0.1.

The port is STARPARTY_UPLOADER_PORT, else config uploader.status_port, else 8742.
"""

from __future__ import annotations

import argparse
import json
import signal
from pathlib import Path

from host.uploader.http_uploader import HttpUploader, create_uploader


def main(argv: list[str] | None = None, *, serve: bool = True) -> HttpUploader:
    parser = argparse.ArgumentParser(description="Star Party guest uploader")
    parser.add_argument("--root", type=Path, default=None, help="STARPARTY_HOME (default: the platform root)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the status page in a browser")
    args = parser.parse_args(argv)
    platform = _platform()
    home = Path(args.root) if args.root else platform.root_dir()
    home.mkdir(parents=True, exist_ok=True)
    uploader = create_uploader(home / "uploader", platform, _load_config(home))
    uploader.start()
    url = uploader.open_page()
    print(f"Star Party uploader: {url}", flush=True)
    if not args.no_browser:
        try:
            platform.open_browser(url)
        except Exception:
            pass
    uploader.connect_asiair(manual_host=(uploader.config.get("asiair") or {}).get("manual_host"))
    if not serve:
        return uploader
    stopped = False

    def _handle(_signum: int, _frame: object) -> None:
        nonlocal stopped
        stopped = True
        uploader.stop()

    signal.signal(signal.SIGINT, _handle)
    signal.signal(signal.SIGTERM, _handle)
    try:
        while not stopped:
            signal.pause()
    except KeyboardInterrupt:
        uploader.stop()
    return uploader


def _platform():
    try:
        from host.platform import get_platform
        return get_platform()
    except ImportError:
        from host.uploader.fallback_platform import FallbackPlatform
        return FallbackPlatform()


def _load_config(home: Path) -> dict:
    path = home / "config.json"
    if not path.exists():
        return {
            "schema_version": 1,
            "uploader": {"target": None, "source": "asiair", "folder": None},
            "asiair": {},
        }
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"schema_version": 1, "uploader": {"source": "asiair"}, "asiair": {}}
    if not isinstance(loaded, dict):
        return {"schema_version": 1, "uploader": {"source": "asiair"}, "asiair": {}}
    return loaded


if __name__ == "__main__":
    main()
