"""Fake cupyx.scipy.ndimage: scipy.ndimage on FakeArray 'device' arrays (strict: host arrays are refused)."""

from __future__ import annotations

import scipy.ndimage as _nd

import cupy as _cp

_CUPY_ONLY_KW = ("texture_memory", "float64_coords")


def _device_fn(name):
    fn = getattr(_nd, name)

    def f(*args, **kw):
        _cp._check(name)
        for k in _CUPY_ONLY_KW:
            kw.pop(k, None)
        if not args or not isinstance(args[0], _cp.FakeArray):
            raise TypeError(f"cupyx.scipy.ndimage.{name}: input must be a cupy.ndarray")
        return _cp._wrap(_cp._poison(name, _cp._call(fn, args, kw, strict=True)))
    f.__name__ = name
    return f


for _name in ("convolve", "correlate", "affine_transform", "spline_filter", "spline_filter1d", "map_coordinates",
              "gaussian_filter", "uniform_filter", "median_filter", "shift", "zoom", "rotate"):
    globals()[_name] = _device_fn(_name)
