"""Parent conftest for the host package.

Loaded before ``host.platform.tests`` because that directory is a package.
Its import loads ``host.platform``, which imports ``fcntl``. On Windows the
stand-in has to be in ``sys.modules`` first.
"""

from __future__ import annotations

from host._fcntl_shim import install_fcntl

install_fcntl()
