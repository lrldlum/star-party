import numpy as np
import pytest
from astropy.io import fits
from scipy.ndimage import gaussian_filter

from research.auto_post.run import process
from research.background_extraction.model import auto_crop, crop, extract
from research.deconvolution.model import deconvolve, stars
from research.synthetic_calibration.io import read, write
from research.synthetic_calibration.models import (
    calibrate, dust_residual, fit_optical, hot_pixel_rate, optical_flat, synth_bias,
    synth_dark, synth_dark_flat, synth_flat,
)


def test_pedestal_corrected_flat_recovers_flux_and_dust():
    shape = (54, 72)
    response = optical_flat(shape, motes=[(15, 22, 6, 2, 0.3)])
    dark = np.full(shape, 1200.)
    darkflat = np.full(shape, 1002.)
    raw = 300*response + dark
    lamp = 800*response + darkflat
    np.testing.assert_allclose(calibrate(raw, dark, lamp, darkflat), 300)
    assert np.std(calibrate(raw, dark, lamp, 0)) > 8
    _, dust = dust_residual(response, fit_optical(response))
    assert dust[22, 21]
    assert not dust[22, 40]


@pytest.mark.parametrize("combine", ["sigma", "median"])
def test_detector_stack_rejects_dithered_sources_and_divides_sky(combine):
    response = optical_flat((34, 30), method="polynomial")
    sky = np.broadcast_to(np.linspace(300, 600, 30), response.shape)
    lights = np.stack([response*sky + 20 for _ in range(7)])
    for frame, data in enumerate(lights):
        data[frame+3, 15] += 3000
    mask = lights > 1000
    np.testing.assert_allclose(synth_flat(lights, dark=20, mask=mask,
                                          sky_models=sky, combine=combine), response)


def test_bias_dark_and_dark_flat_scaling():
    shape = (18, 22)
    overscan = np.broadcast_to(np.arange(shape[0])[:, None], (shape[0], 8))
    expected = np.broadcast_to(np.arange(shape[0])[:, None], shape)
    np.testing.assert_array_equal(synth_bias(shape, overscan=overscan), expected)
    bias = synth_bias(shape, offset=25, adu_per_offset=4)
    np.testing.assert_array_equal(synth_bias(shape, library=[bias-1, bias, bias+2]), bias)
    dark = synth_dark(bias, 10, rate=2, temperature=6, doubling=6)
    np.testing.assert_allclose(dark, 140)
    np.testing.assert_allclose(synth_dark_flat(bias, 0.5, matched_dark=dark,
                                               dark_exposure=10), 102)
    lights = np.full((5, *shape), 200.)
    lights[:, 6, 7] += 40
    assert hot_pixel_rate(lights, 10)[6, 7] == 4


def test_crop_respects_coverage_black_and_nan_borders():
    image = np.ones((50, 60))
    image[:4] = np.nan
    image[:, :5] = 0
    coverage = np.ones_like(image)
    coverage[:, -9:] = .4
    box = auto_crop(image, coverage)
    assert box == (5, 4, 51, 50)
    assert crop(image, box).shape == (46, 46)
    with pytest.raises(ValueError):
        crop(image, (-1, 2, 5, 8))


@pytest.mark.parametrize("method", ["rbf", "spline", "kriging"])
@pytest.mark.parametrize("correction", ["subtract", "divide"])
def test_background_linear_gradient(method, correction):
    y, x = np.mgrid[:104, :111]
    sky = 100 + x*0.7 + y*0.3
    image = np.stack((sky, sky*1.1, sky*0.85), axis=-1)
    result, model, samples = extract(image, box=(7, 8, 103, 100), method=method,
                                     correction=correction)
    assert ((samples >= 0) & (samples < [96, 92])).all()
    np.testing.assert_allclose(model[10:-10, 10:-10], image[18:90, 17:93], atol=0.5)
    assert np.std(result[10:-10, 10:-10, 0]) < 0.6


def test_ai_plugin_receives_crop_and_exclusions():
    class ConstantSky:
        def predict(self, image, valid):
            assert image.shape == (24, 24)
            assert not valid[0, 0]
            return np.full_like(image, 13)
    image = np.full((30, 30), 13.)
    excluded = np.zeros_like(image, dtype=bool)
    excluded[3, 3] = True
    result, _, points = extract(image, box=(3, 3, 27, 27), exclude=excluded,
                                ai=ConstantSky())
    assert not points.size
    np.testing.assert_array_equal(result, 13)


def test_correct_only_reduces_elongation_and_preserves_dc():
    plane = np.full((80, 96), 50.)
    plane[38, 43] += 10_000
    plane = gaussian_filter(plane, (1.5, 2.9))
    before = stars(plane)[0][2]
    corrected = deconvolve(plane, correct_only=True, tile=48)
    after = stars(corrected, [(38, 43)])[0][2]
    def axis_ratio(cov):
        axes = np.linalg.eigvalsh(cov)
        return axes[0]/axes[1]
    assert axis_ratio(after) > axis_ratio(before)
    np.testing.assert_allclose(corrected[0, 0], 50)
    assert np.isclose(after[0, 0], before[0, 0], rtol=.12)


def test_fits_privacy_and_auto_post_snapshot(tmp_path):
    y, x = np.mgrid[:72, :72]
    snapshot = 100.+x+y
    snapshot[:3] = 0
    original = snapshot.copy()
    source = tmp_path/"input.fits"
    header = fits.Header({"OBSERVER": "TEST", "SITELAT": 0, "OBSGEO-X": 0,
                          "OBJECT": "TEST", "CRVAL1": 0, "EXPTIME": 10})
    fits.writeto(source, snapshot, header)
    image, _ = read(source)
    linear, preview, report = process(image)
    assert linear.shape == preview.shape[:2] == (69, 72)
    assert "deconvolution_cpu" in report["seconds"]
    output = tmp_path/"output.fits"
    write(output, linear)
    assert set(fits.getheader(output)) <= {"SIMPLE", "BITPIX", "NAXIS", "NAXIS1",
                                                "NAXIS2", "EXTEND"}
    np.testing.assert_array_equal(image, original)
    np.testing.assert_array_equal(fits.getdata(source), original)
    npy = tmp_path/"source.npy"
    write(npy, original)
    with pytest.raises(FileExistsError):
        write(npy, linear)
    np.testing.assert_array_equal(read(npy)[0], original)
