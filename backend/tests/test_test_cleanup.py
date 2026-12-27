"""The backend suite cleans up after itself and refuses live targets (conftest.py)."""
import os
import tempfile
from pathlib import Path

_CONFTEST = Path(__file__).with_name("conftest.py").resolve()


def _backend_conftest(pytestconfig):
    """The suite also loads host and packaging conftest modules named conftest."""
    for plugin in pytestconfig.pluginmanager.get_plugins():
        path = getattr(plugin, "__file__", None)
        if not path:
            continue
        try:
            if Path(path).resolve() == _CONFTEST:
                return plugin
        except OSError:
            continue
    raise AssertionError("backend test conftest is not loaded")


def test_everything_written_goes_to_the_session_dir(tmp_path, pytestconfig):
    root = _backend_conftest(pytestconfig).SESSION_TMP
    assert Path(os.environ["DATA_DIR"]).is_relative_to(root)
    assert Path(tempfile.gettempdir()).is_relative_to(root)
    assert tmp_path.is_relative_to(root)
    assert "STACKS_DIR" not in os.environ


def test_live_targets_are_refused(pytestconfig):
    r = _backend_conftest(pytestconfig).live_target_refusal
    assert r({"DATABASE_URL": "postgresql+psycopg://stack:x@host.docker.internal:5433/stacktogether"})
    assert r({"DATABASE_URL": "postgresql+psycopg://stack:x@127.0.0.1:5432/stacktogether"})
    assert r({"DATA_DIR": "/workspace/astro/data/spool"})
    assert r({"DATA_DIR": "/tmp/lab/spool"}, markers=("/tmp/lab",))
    assert r({"DATA_DIR": "/tmp/lab/spool"}, markers=("/other",)) is None
    assert r({"STACKS_DIR": "/workspace/astro/data/spool/stacks"})
    assert r({"DATABASE_URL": "sqlite://"}) is None
    assert r({}) is None


def test_forced_failure_for_cleanup_proof():
    """SP_FORCE_FAIL=1 makes this fail on purpose, to prove cleanup still runs after a failing session."""
    import pytest

    if os.environ.get("SP_FORCE_FAIL") != "1":
        pytest.skip("only with SP_FORCE_FAIL=1")
    (Path(os.environ["DATA_DIR"]) / "stacks" / "proof").mkdir(parents=True)
    assert False, "forced failure (SP_FORCE_FAIL=1)"
