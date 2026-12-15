"""Log redaction and the lines the entry point prints. The key is not written to the log."""

from pathlib import Path

from host.core.log import configure_host_log
from host.core.run import console_lines

ROOT = Path(__file__).resolve().parents[2]


def test_prepare_uses_an_ephemeral_port_and_hides_the_key(tmp_path):
    """Runs in a child process so importing the backend cannot leak into other tests."""
    import os
    import subprocess
    import sys
    code = r"""
import os, sys
os.environ["STARPARTY_PORT"] = "0"
os.environ["STARPARTY_PLATFORM"] = "fake"
os.environ["STACK_BACKEND"] = "cpu"
os.environ["REFRESH_LIVE_LOOKS"] = "0"
from host.core.ports import chosen_port
from host.core.run import _prepare
root = sys.argv[1]
prepared = _prepare(["--root", root, "--no-browser", "--stubs"])
assert prepared is not None
_args, _app, sock, state = prepared
try:
    bound = chosen_port(sock)
    assert bound != 8741, bound
    assert state.port == bound
    from pathlib import Path
    log = Path(root) / "logs" / "host.log"
    text = log.read_text(encoding="utf-8") if log.exists() else ""
    assert state.secrets["host_key"] not in text
    assert (Path(root) / "config.json").is_file()
    assert (Path(root) / "secrets.json").is_file()
finally:
    sock.close()
"""
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + str(ROOT / "backend")
    env["STARPARTY_PLATFORM"] = "fake"
    completed = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout


def test_puller_lines_reach_the_host_log(tmp_path):
    import logging

    configure_host_log(tmp_path, ["super-secret-host-key"])
    logging.getLogger("host.asiair").info("asiair idle -> searching target=192.0.2.10 pulled=0")
    logging.getLogger("host.asiair").info("sign-in super-secret-host-key")
    text = (tmp_path / "host.log").read_text(encoding="utf-8")
    assert "asiair idle -> searching target=192.0.2.10" in text
    assert "super-secret-host-key" not in text


def test_console_line_is_not_the_log_line(tmp_path):
    public, admin = console_lines(32111, "super-secret-host-key")
    assert "32111" in public
    assert "super-secret-host-key" not in public
    assert admin.endswith("#key=super-secret-host-key")
    logger = configure_host_log(tmp_path, ["super-secret-host-key"])
    logger.info("Sign in at %s", admin)
    text = (tmp_path / "host.log").read_text(encoding="utf-8")
    assert "super-secret-host-key" not in text
    assert "[redacted]" in text
