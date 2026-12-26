# Engine API tests check the stack right after each upload: stack inline (the server stacks in the background).
import os
import sys

# CUDA code path without a GPU: STACK_FAKE_CUPY=1 puts the numpy-backed CuPy shim (tests/fake_cupy) on sys.path, so
# STACK_BACKEND=cuda (or auto) runs the engine's GPU branches. Without it, CuPy is absent here and everything is CPU.
# STACK_FAKE_METAL=1 does the same for the MLX shim (tests/fake_metal). Metal tests insert that path themselves too.
if os.environ.get("STACK_FAKE_CUPY") == "1":
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_cupy"))
if os.environ.get("STACK_FAKE_METAL") == "1":
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_metal"))
if os.environ.get("STACK_FAKE_MPS") == "1":
    os.environ.setdefault("FAKE_MPS_DEVICES", "1")

os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-0123456789abcdef0123456789abcdef")  # tests only; real deploys must set their own
os.environ.setdefault("BACKGROUND_INTEGRATE", "0")
os.environ.setdefault("ASYNC_INGEST", "0")  # most API tests check the sub right after upload; async has its own tests
os.environ.setdefault("REFRESH_LIVE_LOOKS", "0")  # the startup Live-look refresh has its own test
# Recalibration tests need retained lights even on small test volumes. Disk guard tests set their own threshold.
os.environ.setdefault("RAW_DISK_MIN_FREE_GB", "0")
os.environ.setdefault("PARTY_IDLE_SWEEP", "0")  # tests call sweep_idle_parties with their own clock
# Shared TestClient addresses would otherwise share login/signup/pair buckets across unrelated tests.
os.environ.setdefault("STARPARTY_AUTH_RATE_LIMIT", "0")
# Keep party join tests independent of the runner's RAM/GPU. Hardware-tier tests override this.
os.environ.setdefault(
    "STARPARTY_HARDWARE_JSON",
    '{"gpu_model":"Test GPU 12GB","vram_bytes":12884901888,"ram_bytes":68719476736,'
    '"cpu_cores":16,"free_disk_bytes":536870912000,"stack_backend_requested":"cuda",'
    '"stack_backend_active":"cuda"}',
)

# ---- automatic end-of-run cleanup (Justin, Nov 23 2026): no test run leaves data behind, pass or fail.
# Everything a test writes goes under ONE session directory (DATA_DIR, STACKS_DIR unset -> DATA_DIR/stacks, TMPDIR,
# tempfile.tempdir and so pytest's own tmp_path base); it is removed at the end of the session (pytest_unconfigure),
# on Ctrl-C (KeyboardInterrupt runs the same teardown), on SIGTERM (turned into KeyboardInterrupt) and at exit.
# Guards: refuse to run against a non-sqlite DATABASE_URL or a live data dir (never the live Postgres or /data).
import atexit  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

LIVE_DATA_MARKERS = ("/workspace/astro/data",)
PROTECTED_STACK = "fc32ed885bdb"


def live_target_refusal(env, markers=None) -> str | None:
    """Why this environment would point tests at live data (None if safe). Pure, so it is tested directly.

    ``markers`` overrides the built-in live prefixes. Both the path as given and
    its realpath are checked, so a symlink of /workspace still matches the marker.
    """
    marks = tuple(markers) if markers is not None else LIVE_DATA_MARKERS
    db = env.get("DATABASE_URL", "")
    if db and not db.startswith("sqlite") and env.get("SP_TEST_ALLOW_DB") != "1":
        return f"DATABASE_URL is not sqlite ({db.split('@')[-1]}); backend tests never use a real Postgres"
    for k in ("DATA_DIR", "STACKS_DIR"):
        v = env.get(k)
        if not v:
            continue
        rp = os.path.realpath(v)
        candidates = [v, rp]
        for candidate in candidates:
            if any(candidate == m or candidate.startswith(m.rstrip("/") + "/") for m in marks):
                return f"{k}={v} is the live data dir"
        if os.path.exists(os.path.join(rp, "stacks", PROTECTED_STACK)) or os.path.exists(os.path.join(rp, PROTECTED_STACK)):
            return f"{k}={v} holds Justin's party-3 stack"
    return None


_why = live_target_refusal(os.environ)
if _why:
    raise SystemExit(f"refusing to run backend tests: {_why}")

SESSION_TMP = Path(tempfile.mkdtemp(prefix="sp-pytest-"))
(SESSION_TMP / "tmp").mkdir()
os.environ["DATA_DIR"] = str(SESSION_TMP / "data")
os.environ.pop("STACKS_DIR", None)
os.environ["TMPDIR"] = str(SESSION_TMP / "tmp")
tempfile.tempdir = str(SESSION_TMP / "tmp")


def _cleanup_session_tmp() -> None:
    shutil.rmtree(SESSION_TMP, ignore_errors=True)


atexit.register(_cleanup_session_tmp)


def _sigterm(signum, frame):
    raise KeyboardInterrupt("SIGTERM")


try:
    signal.signal(signal.SIGTERM, _sigterm)
except ValueError:  # not the main thread
    pass


def pytest_unconfigure(config):
    _cleanup_session_tmp()


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_party_end_cache():
    """engine_routes caches "has this party ended" per party for 60 s (phones poll GET /stacks); party ids repeat
    across tests (fresh sqlite each time), so each test starts with an empty cache."""
    import sys
    er = sys.modules.get("app.engine_routes")
    if er is not None and hasattr(er, "_party_end_cache"):
        er._party_end_cache.clear()
    yield


@pytest.fixture(autouse=True)
def _clear_host_party_hooks():
    """Host tests register Go Live / close hooks on a process-wide slot. Backend tests must not inherit them."""
    from app.party_logic import set_party_closed_hook, set_party_live_hook

    set_party_closed_hook(None)
    set_party_live_hook(None)
    yield
    set_party_closed_hook(None)
    set_party_live_hook(None)
