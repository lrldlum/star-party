"""Test package so this conftest is not the bare module ``conftest``.

``pytest host backend`` imports an unpackaged ``conftest.py`` as ``conftest``.
``backend/tests/test_test_cleanup.py`` then imports that name and expects
``backend/tests/conftest.py``. This directory is a package so pytest loads
``host.platform.tests.conftest`` instead.
"""
