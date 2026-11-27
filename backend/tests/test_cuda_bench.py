"""tools/cuda_bench/benchmark.py end to end on the numpy CuPy shim (no GPU here): results, parity, out-of-memory stop,
and that every temporary file is deleted, also on an error."""

from __future__ import annotations

import json
import os
import subprocess
import sys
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
    assert "estimate_3060" in res and res["estimate_3060"]["stacks_by_memory"] >= 1
    assert "Parity GPU vs CPU: PASS" in summary and "FAKE numpy shim" in summary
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
