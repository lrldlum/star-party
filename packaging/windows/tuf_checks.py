"""Windows-only checks Justin runs from the unzipped folder.

The busy-port test lives in app/host/tests/test_busy_port.py. This file is the
job-object kill and the console-close handler. run_tests_windows.bat runs both.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def _benchmark_path() -> Path:
    candidates = [
        HERE / "app" / "backend" / "tools" / "cuda_bench" / "benchmark.py",
        HERE.parents[1] / "backend" / "tools" / "cuda_bench" / "benchmark.py",
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError("benchmark.py is not in the zip or the repo")


def _load_benchmark():
    path = _benchmark_path()
    spec = importlib.util.spec_from_file_location("starparty_cuda_benchmark", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_console_close_handler_cleans_up_on_close_but_not_on_ctrl_c():
    """CTRL_CLOSE_EVENT runs cleanup. Ctrl-C does not, so Python can raise KeyboardInterrupt."""
    bench = _load_benchmark()
    done: list[int] = []

    class Kernel:
        def __init__(self) -> None:
            self.handler = None

        def SetConsoleCtrlHandler(self, handler, add):
            self.handler = handler
            return 1

    kernel = Kernel()
    handler = bench.install_console_close_handler(lambda: done.append(1), kernel32=kernel)
    assert handler is kernel.handler
    assert handler(2) == 1 and done == [1]
    assert handler(0) == 0 and done == [1]


@pytest.mark.skipif(sys.platform != "win32", reason="job objects are Windows-only")
def test_job_object_kills_the_child_when_the_job_handle_closes():
    """Closing the job kills the child. That is how a console close must not leave cloudflared running."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    job_object_extended = 9
    kill_on_job_close = 0x2000
    process_set_quota = 0x0100
    process_terminate = 0x0001

    class Basic(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IoCounters(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class Extended(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", Basic),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
    ]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]

    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    info = Extended()
    info.BasicLimitInformation.LimitFlags = kill_on_job_close
    if not kernel.SetInformationJobObject(
        job, job_object_extended, ctypes.byref(info), ctypes.sizeof(info)
    ):
        kernel.CloseHandle(job)
        raise ctypes.WinError(ctypes.get_last_error())

    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    handle = kernel.OpenProcess(process_set_quota | process_terminate, False, child.pid)
    try:
        if not handle or not kernel.AssignProcessToJobObject(job, handle):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        if handle:
            kernel.CloseHandle(handle)
    # Dropping the last job handle is the console-close case.
    kernel.CloseHandle(job)
    try:
        child.wait(timeout=10)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait(timeout=5)
        raise AssertionError("child survived closing the job object")
    assert child.returncode is not None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process-tree kill")
def test_terminate_windows_kills_a_cloudflared_stand_in():
    """The product kill path stops a process started in its own group, the same way cloudflared is spawned."""
    from host.network.tunnel import _spawn, _terminate_windows

    # A long-lived stand-in. cloudflared.exe --version exits before the kill can be observed.
    cmd = [sys.executable, "-c", "import time; time.sleep(120)"]
    proc = _spawn(cmd)
    assert proc.poll() is None
    _terminate_windows(proc)
    assert proc.poll() is not None
