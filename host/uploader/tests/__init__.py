"""Makes this directory a package so its conftest is not imported as a bare ``conftest`` module.

A bare ``conftest.py`` shares the module name ``conftest`` with ``backend/tests/conftest.py``
and shadows it under ``pytest host backend``.
"""
