"""Test package so this tree's conftest is not imported as the bare name ``conftest``.

``pytest host backend`` loads every ``conftest.py`` that is not inside a package
under the module name ``conftest``. The backend suite does ``import conftest``
and expects ``backend/tests/conftest.py``. A second bare module replaces it.
"""
