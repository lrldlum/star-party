"""Numpy-backed ``mlx.core`` for ``STACK_FAKE_METAL=1``.

Only the ops ``app.engine.gpu_metal`` calls are implemented. Arrays are real numpy ndarrays wrapped so
allocation size can be capped and counted; arithmetic follows numpy, which is what MLX does for these
ops on finite float32 data (NaNs sort last, remainder of a negative integer matches Python).
"""

from __future__ import annotations

import os
import threading

import numpy as np

FAKE = True
__version__ = "0.32.5-fake"

float32 = np.float32
float16 = np.float16
int32 = np.int32
int64 = np.int64
bool_ = np.bool_


class _State:
    def __init__(self):
        self.lock = threading.Lock()
        self.calls: dict[str, int] = {}
        self.fail_on: str | None = None
        self.nan_on: str | None = None
        self.live = 0
        self.peak = 0

    def reset(self):
        with self.lock:
            self.calls.clear()
            self.fail_on = None
            self.nan_on = None
            self.peak = self.live


_fake = _State()


def _limit_bytes() -> int | None:
    mb = os.environ.get("FAKE_METAL_MEM_LIMIT_MB", "").strip()
    return int(float(mb) * 1024 * 1024) if mb else None


def _alloc(n: int) -> None:
    if n <= 0:
        return
    with _fake.lock:
        lim = _limit_bytes()
        if lim is not None and _fake.live + n > lim:
            raise MemoryError(f"out of memory allocating {n} bytes (allocated so far: {_fake.live} bytes).")
        _fake.live += n
        _fake.peak = max(_fake.peak, _fake.live)


def _free(n: int) -> None:
    if n <= 0:
        return
    with _fake.lock:
        _fake.live = max(0, _fake.live - n)


def _check(name: str) -> None:
    with _fake.lock:
        _fake.calls[name] = _fake.calls.get(name, 0) + 1
        fail = _fake.fail_on
    if fail and fail == name:
        raise RuntimeError(f"fake Metal failure in {name}")


def _poison(name: str, arr):
    if _fake.nan_on != name or not isinstance(arr, FakeArray):
        return arr
    if arr._a.dtype.kind != "f" or arr._a.size == 0:
        return arr
    poisoned = np.array(arr._a, copy=True)
    poisoned.reshape(-1)[::7] = np.nan
    return FakeArray(poisoned)


class FakeArray:
    """A device array. Owns a numpy buffer and counts its bytes while alive."""

    __slots__ = ("_a", "_n")

    def __init__(self, a, count: bool = True):
        if isinstance(a, FakeArray):
            a = a._a
        if not isinstance(a, np.ndarray):
            a = np.asarray(a)
        self._a = a
        self._n = 0
        if count and a.base is None and a.nbytes:
            _alloc(int(a.nbytes))
            self._n = int(a.nbytes)

    def __del__(self):
        n = getattr(self, "_n", 0)
        if n:
            try:
                _free(n)
            except Exception:
                pass
            self._n = 0

    def __repr__(self):
        return f"FakeMetal({self._a!r})"

    @property
    def shape(self):
        return self._a.shape

    @property
    def dtype(self):
        return self._a.dtype

    @property
    def ndim(self):
        return self._a.ndim

    @property
    def size(self):
        return self._a.size

    @property
    def nbytes(self):
        return int(self._a.nbytes)

    def astype(self, dtype, copy=True):
        out = self._a.astype(dtype, copy=copy)
        if out is self._a:
            return self
        return _wrap(out)

    def reshape(self, *shape):
        if len(shape) == 1 and isinstance(shape[0], tuple):
            shape = shape[0]
        return _wrap(np.reshape(self._a, shape))

    def __len__(self):
        return len(self._a)

    def __float__(self):
        return float(self._a)

    def __int__(self):
        return int(self._a)

    def __bool__(self):
        return bool(self._a)

    def __getitem__(self, key):
        out = self._a[_unwrap_key(key)]
        if isinstance(out, np.ndarray):
            return FakeArray(out, count=False)
        return out

    def __setitem__(self, key, value):
        self._a[_unwrap_key(key)] = _u(value)

    def __array__(self, dtype=None, copy=None):
        if dtype is None:
            return np.array(self._a, copy=True)
        return np.array(self._a, dtype=dtype, copy=True)


def _u(x):
    if isinstance(x, FakeArray):
        return x._a
    return x


def _unwrap_key(key):
    if isinstance(key, tuple):
        return tuple(_unwrap_key(k) for k in key)
    if isinstance(key, FakeArray):
        return key._a
    return key


def _wrap(a):
    if isinstance(a, FakeArray):
        return a
    if isinstance(a, np.ndarray):
        return FakeArray(a, count=a.base is None)
    return a


def _op(fn):
    def f(self, other):
        with np.errstate(all="ignore"):
            return _wrap(fn(self._a, _u(other)))
    return f


def _rop(fn):
    def f(self, other):
        with np.errstate(all="ignore"):
            return _wrap(fn(_u(other), self._a))
    return f


FakeArray.__add__ = _op(lambda a, b: a + b)
FakeArray.__radd__ = _rop(lambda a, b: a + b)
FakeArray.__sub__ = _op(lambda a, b: a - b)
FakeArray.__rsub__ = _rop(lambda a, b: a - b)
FakeArray.__mul__ = _op(lambda a, b: a * b)
FakeArray.__rmul__ = _rop(lambda a, b: a * b)
FakeArray.__truediv__ = _op(lambda a, b: a / b)
FakeArray.__rtruediv__ = _rop(lambda a, b: a / b)
FakeArray.__floordiv__ = _op(lambda a, b: a // b)
FakeArray.__rfloordiv__ = _rop(lambda a, b: a // b)
FakeArray.__mod__ = _op(lambda a, b: a % b)
FakeArray.__rmod__ = _rop(lambda a, b: a % b)
FakeArray.__pow__ = _op(lambda a, b: a ** b)
FakeArray.__rpow__ = _rop(lambda a, b: a ** b)
FakeArray.__and__ = _op(lambda a, b: a & b)
FakeArray.__rand__ = _rop(lambda a, b: a & b)
FakeArray.__or__ = _op(lambda a, b: a | b)
FakeArray.__ror__ = _rop(lambda a, b: a | b)
FakeArray.__lt__ = _op(lambda a, b: a < b)
FakeArray.__le__ = _op(lambda a, b: a <= b)
FakeArray.__gt__ = _op(lambda a, b: a > b)
FakeArray.__ge__ = _op(lambda a, b: a >= b)
FakeArray.__eq__ = _op(lambda a, b: a == b)
FakeArray.__ne__ = _op(lambda a, b: a != b)


def _neg(self):
    return _wrap(-self._a)


def _invert(self):
    return _wrap(~self._a)


FakeArray.__neg__ = _neg
FakeArray.__invert__ = _invert


def array(a, dtype=None):
    _check("array")
    if isinstance(a, FakeArray):
        a = a._a
    return FakeArray(np.array(a, dtype=dtype, copy=True))


def zeros(shape, dtype=None):
    _check("zeros")
    return FakeArray(np.zeros(shape, dtype=dtype if dtype is not None else np.float32))


def ones(shape, dtype=None):
    _check("ones")
    return FakeArray(np.ones(shape, dtype=dtype if dtype is not None else np.float32))


def full(shape, vals, dtype=None):
    _check("full")
    return FakeArray(np.full(shape, _u(vals), dtype=dtype if dtype is not None else np.float32))


def arange(*args, dtype=None):
    _check("arange")
    return FakeArray(np.arange(*args, dtype=dtype))


def reshape(a, shape):
    _check("reshape")
    return _wrap(np.reshape(_u(a), shape))


def stack(arrays, axis=0):
    _check("stack")
    return _wrap(np.stack([_u(a) for a in arrays], axis=axis))


def concatenate(arrays, axis=0):
    _check("concatenate")
    return _wrap(np.concatenate([_u(a) for a in arrays], axis=axis))


def _unary(name, np_fn):
    def f(a, *args, **kw):
        _check(name)
        return _wrap(np_fn(_u(a), *args, **kw))
    f.__name__ = name
    return f


floor = _unary("floor", np.floor)
abs = _unary("abs", np.abs)
sqrt = _unary("sqrt", np.sqrt)
isfinite = _unary("isfinite", np.isfinite)
isnan = _unary("isnan", np.isnan)
sort = _unary("sort", np.sort)


def sum(a, axis=None, keepdims=False):
    _check("sum")
    return _wrap(np.sum(_u(a), axis=axis, keepdims=keepdims))


def maximum(a, b):
    _check("maximum")
    return _wrap(np.maximum(_u(a), _u(b)))


def where(condition, x, y):
    _check("where")
    return _wrap(np.where(_u(condition), _u(x), _u(y)))


def take(a, indices, axis=None):
    _check("take")
    return _wrap(np.take(_u(a), _u(indices), axis=axis))


def take_along_axis(a, indices, axis):
    _check("take_along_axis")
    return _wrap(np.take_along_axis(_u(a), _u(indices), axis=axis))


def remainder(a, b):
    _check("remainder")
    return _wrap(np.remainder(_u(a), _u(b)))


def clip(a, a_min, a_max):
    _check("clip")
    return _wrap(np.clip(_u(a), _u(a_min), _u(a_max)))


def any(a, axis=None):
    _check("any")
    return _wrap(np.any(_u(a), axis=axis))


def all(a, axis=None):
    _check("all")
    return _wrap(np.all(_u(a), axis=axis))


def eval(*arrays):
    return None


def device_info() -> dict:
    return {"device_name": "FakeMetal (numpy shim, no GPU)", "architecture": "fake"}


def get_active_memory() -> int:
    return _fake.live


def get_peak_memory() -> int:
    return _fake.peak


def get_cache_memory() -> int:
    return 0


def reset_peak_memory() -> None:
    with _fake.lock:
        _fake.peak = _fake.live


def clear_cache() -> None:
    reset_peak_memory()


class metal:  # noqa: N801 — mlx.core.metal is a module-like namespace
    is_available = staticmethod(lambda: int(os.environ.get("FAKE_METAL_DEVICES", "1")) > 0)
    device_info = staticmethod(device_info)
    get_active_memory = staticmethod(get_active_memory)
    get_peak_memory = staticmethod(get_peak_memory)
    get_cache_memory = staticmethod(get_cache_memory)
    reset_peak_memory = staticmethod(reset_peak_memory)
    clear_cache = staticmethod(clear_cache)

    @staticmethod
    def set_cache_limit(*_a, **_k):
        return None

    @staticmethod
    def set_memory_limit(*_a, **_k):
        return None
