"""numpy-backed fake CuPy for running the CUDA code path without a GPU (see ../README.md)."""

from __future__ import annotations

import os
import threading
import warnings
from collections import Counter

import numpy as _np

FAKE = True
__version__ = "0.0-fake"
ndarray = None  # set below


class _FakeState:
    def __init__(self):
        self.lock = threading.Lock()
        self.calls = Counter()
        self.fail_on: str | None = None
        self.nan_on: str | None = None  # poison that call's float result with NaNs (QA P3-1 tests)
        self.live = 0
        self.peak = 0

    def reset(self):
        with self.lock:
            self.calls.clear()
            self.fail_on = None
            self.nan_on = None
            self.peak = self.live


_fake = _FakeState()

if os.environ.get("FAKE_CUPY_CALL_LOG"):  # evidence for a whole test run: append this process's call counts at exit
    import atexit as _atexit
    import json as _json

    def _dump_calls(path=os.environ["FAKE_CUPY_CALL_LOG"]):
        try:
            with open(path, "a") as f:
                f.write(_json.dumps({"pid": os.getpid(), "calls": dict(_fake.calls)}) + "\n")
        except OSError:
            pass
    _atexit.register(_dump_calls)


def _limit_bytes():
    mb = os.environ.get("FAKE_CUPY_MEM_LIMIT_MB", "").strip()
    return int(float(mb) * 1024 * 1024) if mb else None


def _device_total():
    """Reported device memory (default 12 GB). FAKE_CUPY_TOTAL_MB shrinks it, e.g. to test the benchmark's
    VRAM-full / sysmem-spill detection, without making allocations fail."""
    mb = os.environ.get("FAKE_CUPY_TOTAL_MB", "").strip()
    return int(float(mb) * 1024 * 1024) if mb else 12 * 1024 ** 3


class _Memory:
    class OutOfMemoryError(MemoryError):
        def __init__(self, size=0, total=0):
            super().__init__(f"Out of memory allocating {size:,} bytes (allocated so far: {total:,} bytes).")


def _check(name):
    with _fake.lock:
        _fake.calls[name] += 1
        fail = _fake.fail_on
    if fail and fail == name:
        raise RuntimeError(f"fake CUDA failure in {name}")


_SHARED = os.environ.get("FAKE_CUPY_SHARED_DIR")  # emulate one device shared by several processes (OOM tests)


def _shared_others() -> int:
    if not _SHARED:
        return 0
    total = 0
    me = str(os.getpid())
    try:
        for name in os.listdir(_SHARED):
            if name != me:
                try:
                    with open(os.path.join(_SHARED, name)) as f:
                        total += int(f.read() or 0)
                except (OSError, ValueError):
                    pass
    except OSError:
        pass
    return total


def _shared_write(live: int) -> None:
    if _SHARED:
        try:
            with open(os.path.join(_SHARED, str(os.getpid())), "w") as f:
                f.write(str(live))
        except OSError:
            pass


class FakeArray:
    """A 'device' array. Wraps a numpy array; refuses implicit host conversion like cupy.ndarray."""

    __slots__ = ("_a", "_n", "__weakref__")
    __array_ufunc__ = None  # numpy ufuncs on a FakeArray raise TypeError; binary ops defer to us

    def __init__(self, a):
        a = _np.asarray(a)
        n = 0 if (a.base is not None and not a.flags.owndata) else int(a.nbytes)  # views share their base's memory
        lim = _limit_bytes()
        with _fake.lock:
            others = _shared_others() if lim is not None else 0
            if lim is not None and others + _fake.live + n > lim:
                raise _Memory.OutOfMemoryError(n, others + _fake.live)
            _fake.live += n
            _fake.peak = max(_fake.peak, _fake.live)
            _shared_write(_fake.live)
        self._a = a
        self._n = n

    def __del__(self):
        try:
            with _fake.lock:
                _fake.live -= self._n
                _shared_write(_fake.live)
        except Exception:
            pass

    def __array__(self, *a, **k):
        raise TypeError("Implicit conversion to a NumPy array is not allowed. Please use `.get()` to construct a "
                        "NumPy array explicitly.")

    def get(self):
        return _np.array(self._a)

    # attributes / methods
    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        attr = getattr(self._a, name)
        if callable(attr):
            def method(*args, **kw):
                _check("ndarray." + name)
                return _wrap(_poison("ndarray." + name, _call(attr, args, kw, strict=True)))
            return method
        return _wrap(attr) if isinstance(attr, _np.ndarray) else attr

    @property
    def T(self):
        return FakeArray(self._a.T)

    def __len__(self):
        return len(self._a)

    def __repr__(self):
        return f"FakeArray({self._a!r})"

    def __float__(self):
        return float(self._a)

    def __int__(self):
        return int(self._a)

    def __index__(self):
        return int(self._a)

    def __bool__(self):
        return bool(self._a)

    def __getitem__(self, key):
        return _wrap(self._a[_unwrap_key(key)])

    def __setitem__(self, key, value):
        self._a[_unwrap_key(key)] = _unwrap(value, strict=True)

    def __iter__(self):
        for i in range(len(self._a)):
            yield self[i]


def _binop(name):
    op = getattr(_np.ndarray, name)

    def f(self, other):
        with _np.errstate(all="ignore"):
            return _wrap(op(self._a, _unwrap(other, strict=True)))
    f.__name__ = name
    return f


for _n in ("add", "sub", "mul", "truediv", "floordiv", "mod", "pow", "and", "or", "xor", "lt", "le", "gt", "ge",
           "eq", "ne", "matmul", "radd", "rsub", "rmul", "rtruediv", "rfloordiv", "rmod", "rpow", "rand", "ror",
           "rxor", "rmatmul"):
    setattr(FakeArray, f"__{_n}__", _binop(f"__{_n}__"))


def _inplace(name):
    op = getattr(_np.ndarray, name)

    def f(self, other):
        with _np.errstate(all="ignore"):
            op(self._a, _unwrap(other, strict=True))
        return self
    return f


for _n in ("iadd", "isub", "imul", "itruediv", "iand", "ior"):
    setattr(FakeArray, f"__{_n}__", _inplace(f"__{_n}__"))
FakeArray.__neg__ = lambda self: FakeArray(-self._a)
FakeArray.__invert__ = lambda self: FakeArray(~self._a)
FakeArray.__abs__ = lambda self: FakeArray(_np.abs(self._a))
FakeArray.__hash__ = None
ndarray = FakeArray


def _poison(name, x):
    if _fake.nan_on == name and isinstance(x, _np.ndarray) and x.dtype.kind == "f" and x.size:
        x = _np.array(x, copy=True)
        x.reshape(-1)[::7] = _np.nan
    return x


def _wrap(x):
    if isinstance(x, _np.ndarray):
        return FakeArray(x)
    if isinstance(x, tuple):
        return tuple(_wrap(v) for v in x)
    if isinstance(x, list):
        return [_wrap(v) for v in x]
    return x


def _unwrap(x, strict=False):
    if isinstance(x, FakeArray):
        return x._a
    if strict and isinstance(x, _np.ndarray) and x.ndim > 0:
        raise TypeError(f"Unsupported type {type(x)} (a host numpy array passed to a CuPy call; use cupy.asarray)")
    if isinstance(x, (list, tuple)) and any(isinstance(v, (FakeArray, _np.ndarray)) for v in x):
        return type(x)(_unwrap(v, strict) for v in x)
    return x


def _unwrap_key(key):
    if isinstance(key, tuple):
        return tuple(_unwrap(k, strict=True) for k in key)
    return _unwrap(key, strict=True)


def _call(fn, args, kw, strict=True):
    args = [_unwrap(a, strict) for a in args]
    kw = {k: _unwrap(v, strict) for k, v in kw.items()}
    with _np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return fn(*args, **kw)


# ---- host <-> device -------------------------------------------------------------------------------------------
def asarray(a, dtype=None, order=None):
    _check("asarray")
    if isinstance(a, FakeArray):
        return a if dtype is None or a._a.dtype == _np.dtype(dtype) else FakeArray(a._a.astype(dtype))
    return FakeArray(_np.array(a, dtype=dtype, copy=True))


array = asarray


def asnumpy(a, stream=None, order="C", out=None):
    _check("asnumpy")
    res = _np.array(a._a) if isinstance(a, FakeArray) else _np.asarray(a)
    if out is not None:
        out[...] = res
        return out
    return res


def get_array_module(*args):
    return _np if not any(isinstance(a, FakeArray) for a in args) else __import__(__name__)


# ---- memory pools / cuda ---------------------------------------------------------------------------------------
class _Pool:
    def used_bytes(self):
        return _fake.live

    def total_bytes(self):
        return max(_fake.peak, _fake.live)

    def free_all_blocks(self):
        with _fake.lock:
            _fake.peak = _fake.live

    def set_limit(self, size=None, fraction=None):
        pass

    def get_limit(self):
        return 0


_pool = _Pool()
_pinned = _Pool()


def get_default_memory_pool():
    return _pool


def get_default_pinned_memory_pool():
    return _pinned


class _Runtime:
    @staticmethod
    def getDeviceCount():
        return int(os.environ.get("FAKE_CUPY_DEVICES", "1"))

    @staticmethod
    def getDeviceProperties(i):
        return {"name": b"FakeCuPy (numpy shim, no GPU)", "totalGlobalMem": _device_total()}

    @staticmethod
    def memGetInfo():
        total = _device_total()
        return max(0, total - _fake.live), total

    @staticmethod
    def runtimeGetVersion():
        return 12090

    @staticmethod
    def driverGetVersion():
        return 12090


class _Device:
    def __init__(self, i=0):
        self.id = i

    def synchronize(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class cuda:  # noqa: N801  (module-like namespace, as in cupy)
    runtime = _Runtime
    memory = _Memory
    Device = _Device

    class Stream:
        null = None

        def __init__(self, *a, **k):
            pass

        def synchronize(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False


# ---- everything else: numpy functions on device arrays ---------------------------------------------------------
_HOST_OK = {"zeros", "ones", "empty", "full", "arange", "linspace", "indices", "eye"}


def __getattr__(name):
    attr = getattr(_np, name)
    if isinstance(attr, type) or not callable(attr):
        return attr  # dtypes (float32), constants (nan, pi)

    def fn(*args, **kw):
        _check(name)
        return _wrap(_poison(name, _call(attr, args, kw, strict=name not in _HOST_OK)))
    fn.__name__ = name
    return fn
