# Standalone imaging research

Run from the repository root in Python 3.11+ on the TUF. For the comparison CLI, install `research/synthetic_calibration/requirements.txt`. For Auto Post and the full prototype test suite, use the Star Party backend environment as well, since Auto Post calls the existing stretch.

```powershell
python -m pip install -r research/synthetic_calibration/requirements.txt
# For Auto Post and its tests, activate your existing backend environment or install backend/requirements.txt.
$env:PYTHONPATH = "$PWD;$PWD/backend"
$env:OPENBLAS_NUM_THREADS = "1"
python -m research.synthetic_calibration demo C:/Temp/star-party-generated
python -m research.synthetic_calibration compare C:/Temp/star-party-generated C:/Temp/star-party-report --stack C:/Temp/star-party-generated/stack.npy
python -m research.auto_post.run C:/Temp/star-party-generated/stack.npy C:/Temp/star-party-auto --device both
python -m pytest research/synthetic_calibration -q
```

In Bash, use `export PYTHONPATH="$PWD:$PWD/backend"` and replace the temporary paths with paths outside the checkout. Use a fresh report directory for each run. Output FITS files contain structural FITS cards only, including when the input had location, observer, pointing or WCS metadata.

## Owner frames

Under a local input root, put linear, unregistered detector lights in `lights/`, and optional matching exposures or precombined masters in `flats/`, `darks/`, `darkflats/` and `bias/`. Keep one optical setting, geometry and acquisition group per directory. FITS, FIT and FTS primary image data and NPY are supported. FITS cubes use channels-first, NPY RGB uses channels-last, and spatial alignment and units must already match. Raw CFA is treated as a scalar plane. Use single-channel detector planes for this experiment when color mosaic structure could bias the metrics. FITS exposure, gain, temperature, offset and binning help the harness match library frames. NPY carries no acquisition metadata and requires manual grouping. Use a linear stack exported separately with `--stack` to compare background and deconvolution. Without a stack the harness uses the calibrated test light for those stages.

```powershell
python -m research.synthetic_calibration compare D:/local/input D:/local/report --stack D:/local/stack.fits --coverage D:/local/coverage.fits --combine sigma
python -m research.synthetic_calibration background D:/local/stack.fits D:/local/bg.fits --crop 25 10 1500 1100 --preview D:/local/crop.png --method kriging
python -m research.synthetic_calibration deconvolve D:/local/bg.fits D:/local/shape.fits --correct-only --tile 128
python -m research.auto_post.run D:/local/stack.fits D:/local/auto --device both
```

The detector comparison uses the first light in filename order. Cases include no calibration, a fully synthetic correction, a real flat with and without a synthetic dark flat, and the matched full real set when present. Fewer than five matched lights use the default cosine-fourth prior. A measured `--bias-adu` or converted `--adu-per-offset` can supply the pedestal. Avoid interpreting the illuminated flat-floor proxy as a measured bias. `--dark-rate` is ADU/second at the science settings. See `synth_flat --help`, `synth_dark --help`, `synth_dark_flat --help`, `synth_bias --help`, and `calibrate --help` for individual commands and optional map inputs.

A manual crop can also be a `--crop-json` file holding `[x0,y0,x1,y1]`. Coordinates are zero-based and ends exclusive. The harness writes a crop preview and compares fitting before and after the crop. Add `--run-graxpert` to opt into an external GraXpert CLI comparison when its executable is on PATH. GraXpert may provision models using its own settings. Alternatively export the same cropped image through an existing local GraXpert installation and pass the linear result via `--graxpert-output`. An optional background AI plugin is a local trusted `MODULE:CLASS` with `predict(image, valid)`; the class must be instantiable without arguments.

The comparison PNGs share one percentile-selected asinh stretch per comparison. Calibration metrics are masked radial median profile RMS relative to center, combined corner/center ratio, sky RMS in ADU, and median fractional residual on the candidate dust mask. Background metrics use the same cropped region and mask for all cases, reporting RMS variation of cell medians (gradient residual) and robust sky MAD. Deconvolution reports matched-star FWHM and eccentricity by tile, negative-change RMS in star annuli (a ringing proxy that also responds to real halo changes), and robust high-pass sky noise ratio. Source masks and dust candidates are estimates. These quantities do not establish photometric accuracy on fields with significant diffuse signal.

Auto Post treats a supplied stack as registered or already calibrated by default. It checks provenance through operator-supplied mode, then crops, extracts sky, chooses sharpening from the star count, and calls the existing STF for a separate preview. Use `--raw` only for a detector-aligned snapshot. In raw mode supply `--dark` and a `--flat`/`--dark-flat` pair when available, or use the diagnostic optical prior. The dark-flat file can come from `synth_dark_flat`. For CUDA, install the CuPy build matching your CUDA runtime. `--device both` records CPU and optional CUDA runs and discloses when CUDA is unavailable. The current CUDA path accelerates the deconvolution FFTs only and includes transfers in timing.

All generated results can be reproduced from the demo seed. [Calibration study](RESEARCH.md) · [Background study](../background_extraction/RESEARCH.md) · [Deconvolution study](../deconvolution/RESEARCH.md) · [Future Live View design](../auto_post/DESIGN.md)
