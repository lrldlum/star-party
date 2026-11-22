import numpy as np
from app.engine import calibration


def test_strip_combine_equals_whole_cube(monkeypatch):
    rng = np.random.default_rng(1)
    frames = [rng.normal(1000, 20, (97, 61)).astype(np.float32) for _ in range(6)]
    frames[2][10, 10] = 60000  # an outlier to clip
    frames[4][50:52, 3] = -500
    whole = calibration._combine_cube(np.stack(frames), 3.0, 3)
    monkeypatch.setattr(calibration, "COMBINE_STRIP_PIXELS", 61 * 7)  # 7-row strips
    strips = calibration.combine(frames)
    np.testing.assert_array_equal(strips, whole)
    two = calibration.combine(frames[:2])
    np.testing.assert_array_equal(two, np.median(np.stack(frames[:2]), axis=0).astype(np.float32))
