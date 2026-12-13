"""Windows: os.fsync on a read-only handle raises EBADF, which broke every master write on the native host
(seen on the TUF, Dec 13, with real ASIAIR subs). Files are fsynced through a writable handle. Uses tmp_path only."""
import builtins

import numpy as np

from app.engine import outputs


def test_master_and_publish_fsync_use_writable_handles(tmp_path, monkeypatch):
    modes = []
    real_open = builtins.open

    def recording_open(file, mode="r", *args, **kwargs):
        modes.append(mode)
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(outputs, "open", recording_open, raising=False)
    outputs.write_master_fits(tmp_path / "master.fits", np.zeros((4, 4), dtype=np.float32), meta={})
    target = tmp_path / "x.bin"
    target.write_bytes(b"abc")
    outputs.fsync_file(target)
    assert modes and "rb" not in modes
    assert all("+" in m or "w" in m or "a" in m for m in modes)
    assert (tmp_path / "master.fits").stat().st_size > 0
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith("master.fits.")] == []
