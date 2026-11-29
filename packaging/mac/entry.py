"""Double-click entry for Star Party Host.app.

The normal path is `host.core.run` (no Terminal window; the host page opens
the browser). CI sets STARPARTY_CI_SMOKE=1 to exercise the packaged app before
host.core is on the branch. This process writes only under STARPARTY_HOME.
"""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path


def choose_mode() -> str:
    """core when the host app is importable, ci-smoke only for the CI flag, else missing-core."""
    if _core_available():
        return "core"
    if os.environ.get("STARPARTY_CI_SMOKE") == "1":
        return "ci-smoke"
    return "missing-core"


def _core_available() -> bool:
    try:
        import host.core.run  # noqa: F401
    except ImportError:
        return False
    return True


def _root() -> Path:
    from host.platform.macos import MacOSPlatform

    root = MacOSPlatform().root_dir()
    (root / "logs").mkdir(parents=True, exist_ok=True)
    return root


def _log(root: Path, message: str) -> None:
    with (root / "logs" / "host.log").open("a", encoding="utf-8") as handle:
        handle.write(message.rstrip() + "\n")
    if sys.stderr is not None:
        try:
            sys.stderr.write(message + "\n")
        except OSError:
            pass


def _prepare_frozen_path() -> None:
    if not getattr(sys, "frozen", False):
        return
    meipass = Path(getattr(sys, "_MEIPASS"))
    for entry in (meipass, meipass / "backend"):
        text = str(entry)
        if text not in sys.path:
            sys.path.insert(0, text)


def _load_smoke():
    import importlib.util

    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        meipass = Path(getattr(sys, "_MEIPASS"))
        contents = Path(sys.executable).resolve().parent.parent
        candidates.extend(
            [
                meipass / "ci_smoke_server.py",
                contents / "Frameworks" / "ci_smoke_server.py",
                contents / "Resources" / "ci_smoke_server.py",
                contents / "MacOS" / "ci_smoke_server.py",
            ]
        )
    candidates.append(Path(__file__).resolve().parent / "ci_smoke_server.py")
    for path in candidates:
        if not path.is_file():
            continue
        spec = importlib.util.spec_from_file_location("ci_smoke_server", path)
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    raise RuntimeError("CI smoke server is missing from this build")


def main() -> None:
    _prepare_frozen_path()
    os.environ.setdefault("STACK_BACKEND", "auto")
    root = _root()
    pidfile = root / "host.pid"
    pidfile.write_text(str(os.getpid()), encoding="utf-8")
    mode = choose_mode()
    _log(
        root,
        f"Star Party Host 0.1.0 starting ({mode}). "
        "STACK_BACKEND=auto: Metal when the device works, CPU otherwise. One stack at a time.",
    )

    def _exit(signum: int, _frame: object) -> None:
        _log(root, f"signal {signum}")
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _exit)
    try:
        if mode == "core":
            from host.core.run import main as core_main

            core_main()
            return
        if mode == "ci-smoke":
            smoke = _load_smoke()
            smoke.main()
            return
        _log(root, "Star Party Host cannot start: host.core is not in this build yet.")
        raise SystemExit(1)
    finally:
        pidfile.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
