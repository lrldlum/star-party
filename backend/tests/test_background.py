import numpy as np

from app.engine.background import subtract_spatial_background


def test_removes_member_gradients_and_preserves_star_flux():
    rng = np.random.default_rng(1729)
    y, x = np.mgrid[-1:1:192j, -1:1:256j]
    stars = np.zeros_like(x)
    apertures = []
    for cx, cy, peak in [(-0.65, -0.7, 700), (-0.25, 0.1, 350), (0.7, 0.6, 900)]:
        radius2 = ((x - cx) * 127.5) ** 2 + ((y - cy) * 95.5) ** 2
        stars += peak * np.exp(-radius2 / (2 * 2.2**2))
        apertures.append(radius2 < 8**2)

    for sky, gradient in [
        (1300, 120 * x - 75 * y + 45 * x * y + 60 * x**2),
        (2500, -180 * x + 40 * y - 90 * y**2),
    ]:
        noise = rng.normal(0, 3, x.shape)
        frame = (sky + gradient + stars + noise).astype(np.float32)
        flattened, model = subtract_spatial_background(frame)

        np.testing.assert_allclose(model, gradient - gradient.mean(), atol=0.3)
        np.testing.assert_array_equal(flattened, frame - model)
        for aperture in apertures:
            measured = (flattened[aperture] - sky - gradient.mean()).sum()
            np.testing.assert_allclose(measured, stars[aperture].sum(), rtol=0.01)


def test_flat_color_frame_stays_unchanged():
    frame = np.full((29, 51, 3), [20, 70, 140], dtype=np.float32)

    flattened, model = subtract_spatial_background(frame)

    np.testing.assert_array_equal(flattened, frame)
    np.testing.assert_array_equal(model, 0)
    assert flattened.dtype == frame.dtype


def test_color_planes_fit_independently_with_masked_and_nonfinite_pixels():
    y, x = np.mgrid[-1:1:33j, -1:1:41j]
    gradient = np.stack([10 * x, 35 * y, 20 * x * y], axis=-1)
    frame = 100 + gradient
    mask = x**2 + y**2 < 0.4
    frame[mask] += 500
    frame[0, 0] = np.nan
    original = frame.copy()

    flattened, model = subtract_spatial_background(frame, star_mask=mask)

    np.testing.assert_allclose(model, gradient, atol=1e-10)
    np.testing.assert_allclose(flattened[mask], 600)
    assert np.isnan(flattened[0, 0]).all()
    np.testing.assert_array_equal(frame, original)
