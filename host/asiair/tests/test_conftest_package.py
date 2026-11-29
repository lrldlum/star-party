"""A host conftest that is not a package is imported as the bare name `conftest`.

`pytest host backend` then binds backend/tests/test_test_cleanup.py to that module, which has
neither SESSION_TMP nor live_target_refusal.
"""

from pathlib import Path


def test_every_host_conftest_is_inside_a_package():
    host = Path(__file__).resolve().parents[2]
    bare = [
        path
        for path in host.rglob("conftest.py")
        if not (path.parent / "__init__.py").is_file()
    ]
    assert bare == []
