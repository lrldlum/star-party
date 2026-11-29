"""WIN-1: Windows job-object calls are fully typed and the handle is closed."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from host.network import tunnel as tunnel_mod


class _Fn:
    def __init__(self, result) -> None:
        self.result = result
        self.argtypes = None
        self.restype = None
        self.calls: list[tuple] = []

    def __call__(self, *args):
        self.calls.append(args)
        return self.result


class _Kernel:
    def __init__(self) -> None:
        self.CreateJobObjectW = _Fn(0x100000001)
        self.SetInformationJobObject = _Fn(1)
        self.AssignProcessToJobObject = _Fn(1)
        self.TerminateJobObject = _Fn(1)
        self.CloseHandle = _Fn(1)


def test_win1_shutdown_command_and_workflow_are_dispatch_or_tag() -> None:
    from host.network.tests.win_tunnel_shutdown import assert_no_cloudflared, taskkill_force

    command = taskkill_force(42)
    assert command[:3] == ["taskkill", "/F", "/PID"]
    assert "/T" not in command
    try:
        assert_no_cloudflared([{"name": "cloudflared.exe", "pid": 7}])
    except SystemExit as exc:
        assert "cloudflared.exe still running" in str(exc)
    else:
        raise AssertionError("a leftover cloudflared.exe was accepted")
    assert_no_cloudflared([{"name": "python.exe", "pid": 1}])
    workflow = (Path(__file__).resolve().parents[3] / ".github" / "workflows" / "windows.yml").read_text(
        encoding="utf-8"
    )
    source = Path(__file__).read_text(encoding="utf-8")
    assert "Path(" + '"/workspace/' not in source
    assert "tunnel-shutdown:" in workflow
    assert "win_tunnel_shutdown.py" in workflow
    assert "github.event_name == 'workflow_dispatch'" in workflow
    assert "refs/tags/v" in workflow
    assert "refs/tags/host-alpha-" in workflow


def test_win1_kernel32_prototypes_and_close_handle() -> None:
    kernel = _Kernel()
    tunnel_mod._bind_kernel32(kernel)
    handle = ctypes_handle = kernel.CreateJobObjectW.restype
    assert handle is not None
    assert kernel.CreateJobObjectW.argtypes
    assert kernel.CloseHandle.argtypes
    assert kernel.TerminateJobObject.restype is not None
    assert kernel.AssignProcessToJobObject.argtypes
    assert kernel.SetInformationJobObject.argtypes
    del ctypes_handle

    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        proc._handle = 7  # type: ignore[attr-defined]
        job = tunnel_mod._assign_windows_job(proc, kernel32=kernel)
        assert job == 0x100000001
        tunnel_mod._remember_job(proc, job)
        assert tunnel_mod._terminate_job(job, kernel32=kernel) is True
        assert kernel.TerminateJobObject.calls
        assert kernel.CloseHandle.calls
        assert kernel.CloseHandle.calls[-1][0] == job
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
