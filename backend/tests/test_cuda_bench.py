"""tools/cuda_bench/benchmark.py end to end on the numpy CuPy shim (no GPU here): results, parity, out-of-memory stop,
and that every temporary file is deleted, also on an error."""

from __future__ import annotations

import importlib.util
import json
import re
import os
import shutil
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
BENCH = BACKEND / "tools" / "cuda_bench" / "benchmark.py"
SHIM = BACKEND / "tests" / "fake_cupy"


def _run(tmp_path, *extra, env_extra=None):
    out, tdir = tmp_path / "out", tmp_path / "tmp"
    tdir.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("STACK_", "FAKE_CUPY"))}
    env.update(env_extra or {})
    cmd = [sys.executable, str(BENCH), "--fake-cupy", "--width", "640", "--height", "480", "--out", str(out),
           "--temp-dir", str(tdir), *extra]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env, cwd=str(tmp_path))
    runs = sorted(out.glob("*/results.json"))
    res = json.loads(runs[-1].read_text()) if runs else None
    summary = (runs[-1].parent / "summary.txt").read_text() if runs else ""
    return p, res, summary, tdir


def _bench_module():
    spec = importlib.util.spec_from_file_location("sp_cuda_benchmark", BENCH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/status").read_text()
    except OSError:
        return False
    return "\nState:\tZ" not in state  # a zombie waiting for init to reap it is gone for our purposes


def _assert_clean(res, tdir):
    assert res["temp_deleted"] is True
    assert not any(tdir.iterdir()), list(tdir.iterdir())


def test_benchmark_cpu_vs_gpu_levels_parity_and_cleanup(tmp_path):
    p, res, summary, tdir = _run(tmp_path, "--frames", "4", "--concurrency", "1,2", "--cpu-concurrency", "1")
    assert p.returncode == 0, p.stdout[-3000:] + p.stderr[-3000:]
    assert res["gpu"]["cuda_available"] and res["gpu"]["cupy_fake_shim"]
    got = {(lv["backend"], lv["concurrency"]): lv for lv in res["levels"]}
    assert set(got) == {("cpu", 1), ("cuda", 1), ("cuda", 2)}
    for lv in got.values():
        assert lv["ok"] and lv["wall_s"] > 0 and lv["throughput_frames_per_min"] > 0
        assert all(s["ok"] and s["frames"] == 4 for s in lv["stacks"])
    assert got[("cuda", 2)]["gpu_pool_peak_per_stack_bytes"] > 0
    assert got[("cuda", 2)]["gpu_pool_peak_sum_bytes"] >= got[("cuda", 2)]["gpu_pool_peak_per_stack_bytes"]
    assert res["parity"]["pass"] and res["parity"]["psnr_db"] == float("inf")
    assert res["parity"]["transform_max_px"] == 0.0
    assert res["max_gpu_concurrency_ok"] == 2
    assert "estimate_3060" not in res and "3060" not in summary  # QA P3-7: no guessed numbers in his summary
    assert all(lv["comparable"] for lv in got.values())
    assert "Parity GPU vs CPU: PASS" in summary and "FAKE numpy shim" in summary
    assert res["exit_code"] == 0 and "driver_version" in res and "Sysmem Fallback" in res["sysmem_fallback_policy"]
    assert res["python_base_executable"] == getattr(sys, "_base_executable", sys.executable)  # QA e6ff72b N2
    assert res["python_executable"] == sys.executable
    assert f"Python        {res['python_base_executable']}" in summary
    assert res["kit_version"] not in ("", None) and res["synthetic_data_version"] == 2
    assert "numbers from older zips are NOT comparable" in summary
    latest = tmp_path / "out" / "latest.txt"  # QA P3-5: run_benchmark.bat opens exactly this run's summary
    assert Path(latest.read_text().strip()) == sorted((tmp_path / "out").glob("*/summary.txt"))[-1].resolve()
    _assert_clean(res, tdir)


def test_benchmark_stops_cleanly_at_gpu_out_of_memory(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    p, res, _, tdir = _run(tmp_path / "a", "--frames", "3", "--concurrency", "1", "--skip-cpu")
    assert p.returncode == 0, p.stdout[-3000:]
    peak = res["levels"][-1]["gpu_pool_peak_per_stack_bytes"]
    assert peak > 0
    shared = tmp_path / "shared"
    shared.mkdir()
    limit_mb = peak * 1.3 / 1024 / 1024  # one stack fits, four at once cannot
    p, res, summary, tdir = _run(tmp_path / "b", "--frames", "3", "--concurrency", "1,4,6", "--skip-cpu",
                                 env_extra={"FAKE_CUPY_MEM_LIMIT_MB": f"{limit_mb:.3f}",
                                            "FAKE_CUPY_SHARED_DIR": str(shared)})
    assert p.returncode == 0, p.stdout[-3000:]
    levels = [(lv["concurrency"], lv["ok"], lv["oom"]) for lv in res["levels"]]
    assert levels == [(1, True, False), (4, False, True)]  # stopped at the first OOM, never tried 6
    assert res["max_gpu_concurrency_ok"] == 1 and res["gpu_oom_at"] == 4
    assert "stopped at the first out-of-memory" in summary
    _assert_clean(res, tdir)


def test_benchmark_deletes_temp_data_on_error(tmp_path):
    p, res, summary, tdir = _run(tmp_path, "--frames", "2", "--concurrency", "1", "--skip-cpu",
                                 env_extra={"STARPARTY_BENCH_TEST_FAIL": "after_frames"})
    assert p.returncode == 1
    assert any("test failure after the frames" in n for n in res["notes"])
    assert "Temporary data deleted: yes" in summary
    _assert_clean(res, tdir)


def test_benchmark_without_cuda_runs_cpu_only(tmp_path):
    env = {"FAKE_CUPY_DEVICES": "0"}
    p, res, summary, tdir = _run(tmp_path, "--frames", "2", "--concurrency", "1", "--cpu-concurrency", "1",
                                 env_extra=env)
    assert p.returncode == 0, p.stdout[-3000:]
    assert not res["gpu"]["cuda_available"] and res["gpu"]["cuda_reason"] == "no CUDA device"
    assert [(lv["backend"], lv["ok"]) for lv in res["levels"]] == [("cpu", True)]
    assert "parity" not in res and "GPU           not used" in summary
    _assert_clean(res, tdir)


# ---------------------------------------------------------------------------------------------------------------
# QA 90334e1 fixes
# ---------------------------------------------------------------------------------------------------------------
def test_level_that_fills_the_card_is_flagged_spilled_and_not_counted(tmp_path):
    """P2-3: with Windows' sysmem fallback a full card spills into system RAM instead of failing; such a level's
    times are not GPU times and must not count as 'stacks that fit'."""
    p, res, summary, tdir = _run(tmp_path, "--frames", "3", "--concurrency", "1,2", "--skip-cpu",
                                 env_extra={"FAKE_CUPY_TOTAL_MB": "8"})
    assert p.returncode == 0, p.stdout[-3000:]
    assert [(lv["concurrency"], lv.get("spilled")) for lv in res["levels"]] == [(1, True)]  # stopped there
    assert res["max_gpu_concurrency_ok"] == 0 and res["gpu_spill_at"] == 1
    assert "SPILLED/INVALID" in summary and "stopped at the first spilled level" in summary
    _assert_clean(res, tdir)


def _fake_smi(tmp_path, used, total):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    smi = bindir / "nvidia-smi"
    smi.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys, pathlib
        q = [a.split("=", 1)[1] for a in sys.argv if a.startswith("--query-gpu=")][0].split(",")
        c = pathlib.Path(__file__).with_suffix(".n")
        n = int(c.read_text()) if c.exists() else 0
        c.write_text(str(n + 1))
        v = {{"name": "NVIDIA GeForce RTX 4060 Laptop GPU", "driver_version": "566.36", "memory.total": "{total}",
             "memory.used": "{used}", "temperature.gpu": str(70 + n % 12), "clocks.sm": ("1500", "2100")[n % 2],
             "power.draw": "[N/A]"}}
        print(", ".join(v[f] for f in q))
        """))
    smi.chmod(0o755)
    return {"PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}"}


def test_nvidia_smi_full_card_temperature_and_clocks_are_recorded(tmp_path):
    """P2-3 (VRAM ~97 % full per nvidia-smi = spilled), P3-7 (temperature / SM clock / power per level), driver."""
    env = _fake_smi(tmp_path, used=6000, total=6141)
    p, res, summary, tdir = _run(tmp_path, "--frames", "3", "--concurrency", "1,2", "--skip-cpu", env_extra=env)
    assert p.returncode == 0, p.stdout[-3000:]
    lv = res["levels"][0]
    assert lv["spilled"] and "6000 of 6141 MiB" in lv["spill_reason"] and len(res["levels"]) == 1
    assert 70 <= lv["gpu_temp_max_c"] <= 81 and lv["gpu_clock_sm_min_mhz"] == 1500 and lv["gpu_clock_sm_max_mhz"] == 2100
    assert lv["gpu_power_max_w"] is None  # "[N/A]" on many laptops
    assert res["driver_version"] == "566.36"
    assert "SM clock 1500.0-2100.0 MHz" in summary
    _assert_clean(res, tdir)


def test_nvidia_smi_with_room_is_not_spilled(tmp_path):
    env = _fake_smi(tmp_path, used=2000, total=6141)
    p, res, summary, tdir = _run(tmp_path, "--frames", "3", "--concurrency", "1,2", "--skip-cpu", env_extra=env)
    assert p.returncode == 0, p.stdout[-3000:]
    assert [lv.get("spilled") for lv in res["levels"]] == [None, None] and res["max_gpu_concurrency_ok"] == 2
    _assert_clean(res, tdir)


def test_mid_size_frames_align(tmp_path):
    """P3-4: 1280x960 (and 1920x1440, 3124x2088) synthetic frames failed with 'star match too weak'."""
    p, res, summary, tdir = _run(tmp_path, "--frames", "3", "--concurrency", "1", "--skip-cpu",
                                 "--width", "1280", "--height", "960")
    assert p.returncode == 0, p.stdout[-3000:]
    assert res["width"] == 1280 and res["levels"][0]["ok"], res["levels"][0].get("errors")
    _assert_clean(res, tdir)


def test_a_failed_level_gives_a_non_zero_exit(tmp_path):
    """P3-4: a level that fails (not an out-of-memory stop) must not end with exit code 0."""
    p, res, summary, tdir = _run(tmp_path, "--frames", "2", "--cpu-only", "--cpu-concurrency", "1",
                                 env_extra={"STARPARTY_BENCH_TEST_FAIL": "stack"})
    assert p.returncode == 4, p.stdout[-3000:]
    assert res["exit_code"] == 4 and any("FAILED levels: CPU x1" in n for n in res["notes"])
    _assert_clean(res, tdir)


def test_killed_run_leaves_no_workers_and_the_next_run_sweeps_its_temp(tmp_path):
    """P2-4: closing the window / killing the parent left GPU workers running and ~11 GB per stack in TEMP."""
    out, tdir = tmp_path / "out", tmp_path / "tmp"
    tdir.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("STACK_", "FAKE_CUPY"))}
    cmd = [sys.executable, str(BENCH), "--fake-cupy", "--width", "1280", "--height", "960", "--frames", "12",
           "--concurrency", "2", "--skip-cpu", "--out", str(out), "--temp-dir", str(tdir)]
    proc = subprocess.Popen(cmd, env=env, cwd=str(tmp_path), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pids, t0 = [], time.time()
    try:
        while time.time() - t0 < 180 and proc.poll() is None:
            pf = [f for f in tdir.glob("spcb-run-*/worker-*.pid")]
            if len(pf) >= 3:  # warm-up worker + the two level workers
                pids = [int(f.read_text()) for f in pf]
                live = [x for x in pids if _alive(x)]
                if len(live) >= 2:
                    pids = live
                    break
            time.sleep(0.2)
        assert pids, "workers never started"
        os.kill(proc.pid, signal.SIGKILL)  # like closing the console window on Windows (no cleanup in the parent)
        proc.wait(timeout=10)
        deadline = time.time() + 20
        while time.time() < deadline and any(_alive(x) for x in pids):
            time.sleep(0.2)
        assert not any(_alive(x) for x in pids), "worker processes survived the parent"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    stale = list(tdir.glob("spcb-run-*"))
    assert len(stale) == 1 and (stale[0] / "owner.pid").read_text() == str(proc.pid)
    p, res, summary, _ = _run(tmp_path, "--frames", "2", "--concurrency", "1", "--skip-cpu")
    assert p.returncode == 0, p.stdout[-3000:]
    assert res["stale_temp_freed_bytes"] > 0 and "Removed a leftover temp folder" in p.stdout
    _assert_clean(res, tdir)


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def _backdate(d, hours=2):
    t = time.time() - hours * 3600
    for root, dirs, files in os.walk(d):
        for n in dirs + files:
            os.utime(os.path.join(root, n), (t, t))
    os.utime(d, (t, t))


def test_stale_sweep_keeps_folders_of_running_benchmarks(tmp_path):
    bench = _bench_module()
    mine = tmp_path / "spcb-run-live"
    mine.mkdir()
    (mine / "owner.pid").write_text(str(os.getpid()))
    (mine / "f").write_bytes(b"x" * 1000)
    gone = tmp_path / "spcb-run-dead"
    gone.mkdir()
    (gone / "owner.pid").write_text(str(_dead_pid()))
    (gone / "f").write_bytes(b"x" * 5000)
    legacy = tmp_path / "starparty-cuda-bench-abc123"  # temp folder of the e6ff72b zip, owner dead
    legacy.mkdir()
    (legacy / "owner.pid").write_text(str(_dead_pid()))
    young = tmp_path / "spcb-run-nopid"  # being created right now: no owner.pid yet
    young.mkdir()
    garbage = tmp_path / "spcb-run-garbage"
    garbage.mkdir()
    (garbage / "owner.pid").write_text("not a pid")
    other = tmp_path / "something-else"
    other.mkdir()
    for d in (mine, gone, legacy, young, garbage, other):
        _backdate(d)
    freed = bench.sweep_stale_temp(tmp_path, log=lambda m: None)
    assert freed >= 5000 and not gone.exists() and not legacy.exists()
    assert mine.exists() and young.exists() and garbage.exists() and other.exists()


def test_stale_sweep_never_deletes_the_unzipped_kit(tmp_path):
    """QA e6ff72b N1: the kit folder is named starparty-cuda-bench-<sha>; with --temp-dir pointing at the folder
    it was unzipped into (or the kit unzipped into %TEMP%), the old sweep age-deleted it, venv and results too."""
    kit = tmp_path / "starparty-cuda-bench-e6ff72b"
    (kit / "venv" / "Scripts").mkdir(parents=True)
    (kit / "venv" / "Scripts" / "python.exe").write_bytes(b"MZ")
    (kit / "results" / "20261127-120000").mkdir(parents=True)
    (kit / "results" / "20261127-120000" / "summary.txt").write_text("earlier run")
    _backdate(kit)
    p, res, summary, _ = _run(tmp_path, "--frames", "2", "--cpu-only", "--cpu-concurrency", "1",
                              "--temp-dir", str(tmp_path))
    assert p.returncode == 0, p.stdout[-3000:]
    assert (kit / "venv" / "Scripts" / "python.exe").exists() and (kit / "results" / "20261127-120000").exists()
    assert res["stale_temp_freed_bytes"] == 0 and "Removed a leftover" not in p.stdout
    assert not list(tmp_path.glob("spcb-run-*"))  # its own temp folder was cleaned


def test_stale_sweep_skips_its_own_folder_and_parents(tmp_path, monkeypatch):
    bench = _bench_module()
    kit = tmp_path / "starparty-cuda-bench-kit"  # even a dead owner.pid inside the script's own folder doesn't make it stale
    (kit / "sub").mkdir(parents=True)
    (kit / "owner.pid").write_text(str(_dead_pid()))
    monkeypatch.setattr(bench, "HERE", kit / "sub")
    assert bench.sweep_stale_temp(tmp_path, log=lambda m: None) == 0 and kit.exists()


def test_stale_sweep_keeps_out_of_range_owner_pids(tmp_path):
    """QA eb4ece1 M1: 0, a negative PID, or anything above 2**31-1 (e.g. 99999999999) must be kept, not crash."""
    bench = _bench_module()
    for name, pid in (("zero", "0"), ("neg", "-5"), ("huge", "99999999999")):
        d = tmp_path / f"spcb-run-{name}"
        d.mkdir()
        (d / "owner.pid").write_text(pid)
        (d / "f").write_bytes(b"x" * 100)
    assert bench.sweep_stale_temp(tmp_path, log=lambda m: None) == 0
    assert (tmp_path / "spcb-run-zero").exists()
    assert (tmp_path / "spcb-run-neg").exists()
    assert (tmp_path / "spcb-run-huge").exists()
    bench.pid_alive(0)
    bench.pid_alive(-5)
    bench.pid_alive(99999999999)


def test_stale_sweep_keeps_the_folder_when_liveness_check_raises(tmp_path, monkeypatch):
    bench = _bench_module()
    d = tmp_path / "spcb-run-err"
    d.mkdir()
    (d / "owner.pid").write_text("1234")
    (d / "f").write_bytes(b"keep-me")
    def boom(pid):
        raise OverflowError("signed integer is greater than maximum")
    monkeypatch.setattr(bench, "pid_alive", boom)
    assert bench.sweep_stale_temp(tmp_path, log=lambda m: None) == 0 and d.exists()


def test_huge_owner_pid_does_not_crash_a_later_run(tmp_path):
    """The original crash: every later run died in os.kill / OpenProcess before doing any work."""
    d = tmp_path / "tmp" / "spcb-run-x"
    d.mkdir(parents=True)
    (d / "owner.pid").write_text("99999999999")
    (d / "payload").write_text("keep")
    p, res, summary, tdir = _run(tmp_path, "--frames", "2", "--cpu-only", "--cpu-concurrency", "1")
    assert p.returncode == 0, p.stdout[-4000:] + p.stderr[-2000:]
    assert (d / "payload").exists() and "Traceback" not in p.stdout and "OverflowError" not in (p.stderr + p.stdout)
    assert res["temp_deleted"] is True
    assert d.exists()  # the corrupt leftover is kept


def test_a_sweep_failure_is_a_warning_and_the_run_continues(tmp_path):
    p, res, summary, tdir = _run(tmp_path, "--frames", "2", "--cpu-only", "--cpu-concurrency", "1",
                                 env_extra={"STARPARTY_BENCH_TEST_SWEEP_FAIL": "1"})
    assert p.returncode == 0, p.stdout[-4000:]
    assert "WARNING: could not look for leftover temp folders" in p.stdout
    assert "test sweep failure" in p.stdout
    assert res["stale_temp_freed_bytes"] == 0
    _assert_clean(res, tdir)



class _FakeKernel32:
    def __init__(self):
        self.calls = []

    def SetThreadExecutionState(self, flags):
        self.calls.append(("state", flags))
        return 1

    def SetConsoleCtrlHandler(self, handler, add):
        self.calls.append(("ctrl", handler, add))
        return 1


def test_keep_awake_sets_and_resets_the_execution_state():
    """P2-2: Windows sleeps on battery/idle timers even under full CPU/GPU load; ES_SYSTEM_REQUIRED stops that."""
    bench = _bench_module()
    k = _FakeKernel32()
    with bench.keep_awake(kernel32=k):
        assert k.calls == [("state", 0x80000001)]
    assert k.calls[-1] == ("state", 0x80000000)
    k2 = _FakeKernel32()
    with pytest.raises(KeyboardInterrupt):
        with bench.keep_awake(kernel32=k2):
            raise KeyboardInterrupt
    assert k2.calls[-1] == ("state", 0x80000000)  # reset after Ctrl-C too
    src = BENCH.read_text()
    assert "with keep_awake():" in src


def test_console_close_handler_cleans_up_on_close_but_not_on_ctrl_c():
    bench = _bench_module()
    k, done = _FakeKernel32(), []
    h = bench.install_console_close_handler(lambda: done.append(1), kernel32=k)
    assert k.calls[0][0] == "ctrl" and k.calls[0][2] == 1
    assert h(0) == 0 and not done  # CTRL_C_EVENT -> Python's KeyboardInterrupt path
    assert h(2) == 1 and done == [1]  # CTRL_CLOSE_EVENT (window closed) -> stop workers, delete temp


def _pwsh():
    for c in (os.environ.get("STARPARTY_PWSH"), shutil.which("pwsh"), "/tmp/sp-pwsh/pwsh"):
        if c and os.path.exists(c):
            return c
    return None


FAKE_PY = r"""#!/bin/sh
if [ "$1" = "-c" ]; then echo "3 12 1"; exit 0; fi
if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then
  if [ -n "$MAKE_VENV" ]; then
    mkdir -p venv/Scripts
    cat > venv/Scripts/python.exe << 'VENVPY'
#!/bin/sh
for a in "$@"; do
  case "$a" in *--check*)
    if [ -n "$CHECK_OK" ]; then echo "CUDA OK: fake"; exit 0; fi
    echo "CUDA NOT usable: no CUDA device"; exit 1
  ;; esac
done
if [ "$1" = "-c" ]; then
  dest=""; for a in "$@"; do dest="$a"; done
  if [ -n "$dest" ] && [ "$dest" != "-c" ]; then
    python3 -c "import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('C:\\\\Users\\\\Jérôme\\\\AppData\\\\Local\\\\Programs\\\\Python\\\\Python312\\\\python.exe', encoding='utf-8-sig')" "$dest"
    exit $?
  fi
fi
exit 0
VENVPY
    chmod +x venv/Scripts/python.exe
  fi
  exit 0
fi
exit 0
"""


@pytest.mark.skipif(_pwsh() is None, reason="PowerShell (pwsh) not installed")
@pytest.mark.parametrize("make_venv, message", [("", "has no venv"), ("1", "CUDA does not work from Python")])
def test_setup_ps1_stops_when_the_venv_or_cuda_is_broken(tmp_path, make_venv, message):
    """P2-1: setup used to print 'Setup finished' after a missing venv python or a failed CUDA check."""
    shutil.copy(BACKEND / "tools" / "cuda_bench" / "setup.ps1", tmp_path / "setup.ps1")
    (tmp_path / "bin").mkdir()
    py = tmp_path / "bin" / "python"
    py.write_text(FAKE_PY)
    py.chmod(0o755)
    env = {"PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin", "HOME": str(tmp_path), "MAKE_VENV": make_venv}
    p = subprocess.run([_pwsh(), "-NoProfile", "-File", str(tmp_path / "setup.ps1")], capture_output=True, text=True,
                       env=env, cwd=str(tmp_path), timeout=120)
    assert p.returncode == 1, p.stdout
    assert "SETUP STOPPED" in p.stdout and message in p.stdout and "Setup finished" not in p.stdout


def test_setup_and_run_scripts_and_readme():
    d = BACKEND / "tools" / "cuda_bench"
    ps = (d / "setup.ps1").read_text()
    assert "Test-Path -LiteralPath $vpy" in ps
    assert re.search(r"& \$vpy benchmark\.py --check\s*\n\s*if \(\$LASTEXITCODE -ne 0\) \{\s*\n\s*Fail", ps)
    assert "3.14" in ps and "python-3.12.10-amd64.exe" in ps
    bat = (d / "run_benchmark.bat").read_text()
    assert "results\\latest.txt" in bat and "set /p SUMMARY=" in bat and "dir /b /ad" not in bat  # P3-5
    assert "Ctrl-C" in bat
    rd = (d / "README.txt").read_text()
    for must in ("https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe", "3.14 will NOT work",
                 "pinned NumPy 2.1.3 has no build for 3.14", "Global Settings", "Driver Default",
                 "python-for-nvidia-setting.txt", "Do NOT pick venv\\Scripts\\python.exe", "93 %",
                 "older zips", "NOT comparable with this one",
                 "More info", "Run anyway", "Unblock", "45-90 minutes", "log.txt, summary.txt, results.json",
                 "back to the project", "58 GB", "CUDA - Sysmem Fallback Policy", "Prefer No Sysmem Fallback",
                 "press Ctrl-C", "don't close the window", "NOT comparable"):
        assert must in rd, must
    assert "deleted at the end, also after an error or Ctrl-C. To remove" not in rd  # the old over-promise
    assert "CuPy has no" not in rd and "CuPy has no" not in ps  # QA e6ff72b N5: the blocker is the NumPy pin
    assert "NumPy 2.1.3 has no 3.14 build" in ps
    assert "pick  venv\\Scripts\\python.exe" not in rd  # QA e6ff72b N2: that file is only a launcher
    assert "sys._base_executable" in ps and "python-for-nvidia-setting.txt" in ps
    assert "utf-8-sig" in ps and "Encoding ASCII" not in ps  # QA eb4ece1 M3
    assert "1.3 x k" in rd and "Neither is counted as \"fits\"" in rd
    assert "the run stops there" in rd and "2x slower" not in rd


def test_not_comparable_levels_are_marked_in_the_summary():
    """P3-7: a level that had to use fewer frames (disk) is not comparable; say so next to its numbers."""
    bench = _bench_module()
    lv = {"backend": "cuda", "concurrency": 6, "ok": True, "oom": False, "frames_per_stack": 12, "wall_s": 10.0,
          "mean_stack_s": 9.0, "throughput_frames_per_min": 400.0, "throughput_stacks_per_hour": 30.0,
          "comparable": False, "gpu_pool_peak_per_stack_bytes": 1, "gpu_pool_peak_sum_bytes": 6}
    R = {"started": "x", "elapsed_min": 1.0, "frames": 30, "width": 640, "height": 480, "levels": [lv],
         "system": {"platform": "p", "cpus": 1, "ram_bytes": 1}, "gpu": {"cuda_available": False, "cuda_reason": "r"},
         "notes": [], "temp_deleted": True}
    assert "NOT comparable" in bench.summary_text(R)


# ---------------------------------------------------------------------------------------------------------------
# QA e6ff72b N3: spill detection = simultaneous pool use + CUDA contexts, 93 %, and a slow-down signal
# ---------------------------------------------------------------------------------------------------------------
class _Smi:
    def __init__(self, peak, total):
        self.peak, self.total, self.samples = peak, total, 3
        self.temp_max = self.clock_min = self.clock_max = self.power_max = None


def _level(k, pool_sum, pool_now=None, ctx=None):
    lv = {"backend": "cuda", "concurrency": k, "frames_per_stack": 3, "wall_s": 1.0, "ok": True, "oom": False,
          "stacks": []}
    if pool_now is not None:
        lv["gpu_pool_peak_concurrent_bytes"] = int(pool_now)
    if ctx is not None:
        lv["cuda_context_bytes_measured"] = int(ctx)
    per = int(pool_sum / k)
    results = [{"gpu_pool_peak_bytes": per, "ok": True, "frames": 3, "total_s": 1.0,
                "times": {"debayer": 0.1, "warp": 0.1, "integrate": 0.1}} for _ in range(k)]
    return lv, results


GB, MIB = 1024 ** 3, 1024 ** 2


def _finish(lv, results, smi, total_mib=8188):
    import argparse
    bench = _bench_module()
    args = argparse.Namespace(device_total_bytes=total_mib * MIB, gpu_x1_phase_s=None)
    return bench._finish_level(lv, results, results, "cuda", smi, 300.0, lv["concurrency"], 1.0, lambda m: None, args)


def test_spill_check_uses_simultaneous_pool_use_not_the_sum_of_peaks():
    """4 x 2 GB peaks that never coincide (5 GB at once, nvidia-smi 5000 of 8188 MiB) is not a spill."""
    lv, res = _level(4, pool_sum=8 * GB, pool_now=4.5 * GB, ctx=1.2 * GB)
    out = _finish(lv, res, _Smi(5000, 8188))
    assert not out.get("spilled"), out.get("spill_reason")


def test_spill_check_counts_the_cuda_contexts():
    lv, res = _level(4, pool_sum=7.0 * GB, pool_now=6.6 * GB, ctx=1.6 * GB)  # 6.6 + 1.6 GB of 8 GB
    out = _finish(lv, res, _Smi(6000, 8188))
    assert out["spilled"] and "4 CUDA context(s) 1.60 GB of a 8.00 GB card" in out["spill_reason"]


def test_spill_check_flags_vram_at_93_percent():
    """WDDM keeps headroom: a spilling card levelled off at 7800 of 8188 MiB (95 %) in QA's probe."""
    lv, res = _level(4, pool_sum=7.6 * GB, pool_now=5 * GB, ctx=0.1 * GB)
    out = _finish(lv, res, _Smi(7800, 8188))
    assert out["spilled"] and "VRAM 7800 of 8188 MiB" in out["spill_reason"]


def test_spill_check_assumes_a_context_size_when_it_cannot_measure():
    lv, res = _level(6, pool_sum=5.0 * GB, pool_now=5.0 * GB)  # + 6 x 0.5 GB assumed = 8 GB of 8 GB
    out = _finish(lv, res, None)
    assert out["spilled"] and "(assumed)" in out["spill_reason"] and out["cuda_context_measured"] is False


def _finish_times(k, phase_s, x1_phase_s=10.0, pool_now=1):
    """Run _finish_level with synthetic GPU-phase times (seconds per stack)."""
    import argparse
    bench = _bench_module()
    results = [{"ok": True, "frames": 3, "total_s": phase_s,
                "times": {"debayer": 0.0, "warp": 0.0, "integrate": phase_s},
                "gpu_pool_peak_bytes": pool_now} for _ in range(k)]
    lv = {"backend": "cuda", "concurrency": k, "frames_per_stack": 3, "wall_s": 1.0, "ok": True, "oom": False,
          "stacks": results, "gpu_pool_peak_concurrent_bytes": pool_now}
    args = argparse.Namespace(device_total_bytes=12 * GB, gpu_x1_phase_s=x1_phase_s)
    return bench._finish_level(lv, results, results, "cuda", None, 0, k, 1.0, lambda m: None, args)


def test_linear_slowdown_at_x4_is_not_suspect():
    """QA eb4ece1 M2: a healthy saturated GPU slows about linearly with k; x4 at 4x the x1 time is fine."""
    out = _finish_times(4, phase_s=40.0, x1_phase_s=10.0)
    assert not out.get("suspect_spill"), out.get("suspect_reason")


def test_6x_slowdown_at_x4_is_suspect():
    """x4 at 6x the x1 time is slower than 1.3 x 4 x x1 (52 s), so it is SUSPECT."""
    out = _finish_times(4, phase_s=60.0, x1_phase_s=10.0)
    assert out["suspect_spill"] and "1.3x" in out["suspect_reason"]
    assert out["gpu_phase_s_per_stack"] == 60.0


def test_much_slower_gpu_steps_when_sharing_are_flagged_suspect(tmp_path):
    """End to end: a large added delay at x2 is more than 1.3 x 2 x x1, is SUSPECT, and is not counted as a fit."""
    p, res, summary, tdir = _run(tmp_path, "--frames", "3", "--concurrency", "1,2", "--skip-cpu",
                                 env_extra={"STARPARTY_BENCH_TEST_SLOW_GPU": "30"})
    assert p.returncode == 0, p.stdout[-3000:]
    x1, x2 = res["levels"]
    assert not x1.get("suspect_spill") and x2["suspect_spill"]
    assert "1.3x" in x2["suspect_reason"]
    assert x2["gpu_phase_s_per_stack"] > 1.3 * 2 * x1["gpu_phase_s_per_stack"]
    assert "SUSPECT" in summary
    assert res["max_gpu_concurrency_ok"] == 1 and res["gpu_suspect_at"] == 2
    assert "without spilling or a suspect slow-down" in summary
    assert 0 < x2["gpu_pool_peak_concurrent_bytes"] <= x2["gpu_pool_peak_sum_bytes"]
    _assert_clean(res, tdir)


def test_write_nvidia_python_path_keeps_non_ascii_characters(tmp_path):
    """QA eb4ece1 M3: a path with a non-ASCII user name must be written as UTF-8, not ASCII '?'."""
    bench = _bench_module()
    dest = tmp_path / "python-for-nvidia-setting.txt"
    path = r"C:\Users\Jérôme\AppData\Local\Programs\Python\Python312\python.exe"
    assert bench.write_nvidia_python_path(dest, path) == path
    raw = dest.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert dest.read_text(encoding="utf-8-sig") == path
    assert b"?" not in raw[3:]


@pytest.mark.skipif(_pwsh() is None, reason="PowerShell (pwsh) not installed")
def test_setup_ps1_prints_the_base_python_for_the_nvidia_setting(tmp_path):
    """QA e6ff72b N2: venv\\Scripts\\python.exe only launches the base python.exe, which is what CUDA runs in."""
    shutil.copy(BACKEND / "tools" / "cuda_bench" / "setup.ps1", tmp_path / "setup.ps1")
    (tmp_path / "bin").mkdir()
    py = tmp_path / "bin" / "python"
    py.write_text(FAKE_PY)
    py.chmod(0o755)
    env = {"PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin", "HOME": str(tmp_path), "MAKE_VENV": "1", "CHECK_OK": "1"}
    p = subprocess.run([_pwsh(), "-NoProfile", "-File", str(tmp_path / "setup.ps1")], capture_output=True, text=True,
                       env=env, cwd=str(tmp_path), timeout=120)
    assert p.returncode == 0, p.stdout
    assert "the program to add is:" in p.stdout and "Python312" in p.stdout and "Setup finished" in p.stdout
    note = tmp_path / "python-for-nvidia-setting.txt"
    raw = note.read_bytes()
    text = note.read_text(encoding="utf-8-sig")
    assert raw.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM so PS 5.1 Get-Content -Encoding UTF8 is correct
    assert "Jérôme" in text and "Jérôme" in p.stdout and "?" not in text
