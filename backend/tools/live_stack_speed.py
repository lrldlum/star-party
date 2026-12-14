"""Time a live party sub before and after the running accumulator.

Four synthetic 26 MP colour frames (6248 x 4176 x 3 float32, the debayered size of
a 6248 x 4176 RGGB uint16 sub). The before path is integrate_after with full
master.fits / 16-bit PNG / TIFF after every sub. The after path folds a running
accumulator and writes only the preview. CPU unless STACK_BACKEND says otherwise.

Nothing here is a real frame. No FITS headers are printed.
"""

from __future__ import annotations

import resource
import tempfile
import time
from pathlib import Path

import numpy as np

from app.engine.outputs import write_npy_atomic
from app.engine.session import StackSession

HEIGHT, WIDTH = 4176, 6248
COUNT = 4


def _record(stack, sid, frame):
    write_npy_atomic(stack.root / "cache" / f"{sid}.npy", frame)
    with stack._locked():
        stack.m["subs"][sid] = {
            "id": sid, "member": "a", "status": "accepted", "rig": "rig",
            "channel": "color", "header": {"exptime": 30}, "weight": 1.0,
        }
        if stack.m["reference"] is None:
            stack.m["reference"] = {"sub": sid, "channel": "color", "shape": [HEIGHT, WIDTH]}


def _frame(index: int) -> np.ndarray:
    # A flat field plus a few bright pixels. Not a photograph and not a FITS header.
    frame = np.full((HEIGHT, WIDTH, 3), 40 + index, dtype=np.float32)
    frame[100:110, 100:110] = 500
    return frame


def _run(defer: bool) -> list[float]:
    times = []
    with tempfile.TemporaryDirectory(prefix="live-speed-") as raw:
        root = Path(raw)
        stack = StackSession.create(root, live={"defer_full_outputs": defer, "write_outputs": True})
        stack.join("a")
        for i in range(COUNT):
            frame = _frame(i)
            _record(stack, str(i), frame)
            del frame
            started = time.perf_counter()
            stack.integrate_after(str(i))
            times.append(time.perf_counter() - started)
    return times


def main() -> None:
    before = _run(False)
    after = _run(True)
    rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(f"subs={COUNT} shape={HEIGHT}x{WIDTH}x3")
    print(f"before_s_per_sub={sum(before) / len(before):.2f} each={['%.2f' % t for t in before]}")
    print(f"after_s_per_sub={sum(after) / len(after):.2f} each={['%.2f' % t for t in after]}")
    print(f"peak_rss_mb={rss_kb / 1024:.0f}")


if __name__ == "__main__":
    main()
