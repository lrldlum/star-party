import numpy as np

from app.engine.integrate import nanmedian0


def test_matches_numpy_nanmedian_with_nans_and_all_nan_columns():
    rng = np.random.default_rng(1)
    for n in (1, 2, 3, 4, 5, 8):
        a = rng.normal(size=(n, 37, 23, 3)).astype(np.float32)
        a[rng.random(a.shape) < 0.3] = np.nan
        a[:, 0, 0, :] = np.nan
        with np.errstate(all="ignore"):
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                want = np.nanmedian(a, axis=0)
        got = nanmedian0(a)
        assert got.dtype == np.float32 and got.shape == want.shape
        np.testing.assert_allclose(got, want, rtol=1e-6, equal_nan=True)
