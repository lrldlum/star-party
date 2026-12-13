# Synthetic CFA flat runbook (issue #86)

This package is not on the live stacking path. `SYNTHETIC_FLAT_ENABLED` defaults off.
Nothing in this runbook deletes user frames. Do not put site coordinates, credentials,
LAN addresses, or real FITS into the repository.

## Model

```
L_i(p) = A_i(p) + F(p) * [S_i(T_i(p)) + B_i(p)] + noise
```

`A` is bias plus dark current in ADU. `F` is dimensionless throughput. A synthetic
`F_hat` is already normalized per CFA cell (R, G1, G2, B). Do not subtract a dark
flat from it. Real flats still use `CalibrationSet`: a dark flat must match the
flat in exposure, gain, offset, temperature, camera and geometry (`master_library.match`).

## Folder

```
session/
  lights/        ASIAIR light FITS
  flats/         raw flats
  darkflats/     darks at the flat exposure, gain, offset and temperature
  darks/         optional light darks at the light exposure
  dithers.json   {"dithers": [{"dy": 0, "dx": 0}, ...]} pixel offsets only
```

`dithers.json` has one entry per light, in filename order. Do not store RA/Dec.
Odd pixel shifts are refused because they would mix Bayer cells.

## Command

From `backend/`, with that directory on `PYTHONPATH`:

```
python -m app.engine.synthetic_flat.cli /path/to/session --out /path/to/report
```

The report is written only under `--out`. `real_data_passed` stays false until the
metrics are actually produced from a real folder and reviewed. Generated tests are
labeled `data_origin: synthetic`.

If `lights/`, `flats/` or `darkflats/` is missing, the report status is
`needs_real_data`. That is the state of the owner's IC 342 set in this checkout:
those frames are not in the repository and were not invented.

## What the report measures

Against the dark-flat-calibrated master when both exist:

- median absolute relative flat error
- corner/center throughput residual (vignetting)
- donut residual from the faint tail of the two flats
- per-channel medians

Star leakage and nebulosity preservation need a known scene. On an unlabeled
folder those two fields are null and listed as blocked. The generated tests cover
them with an injected star and an injected nebula.

GPU: `SYNTHETIC_FLAT_GPU=auto` uses CuPy when a CUDA device answers a 8-element
probe, and falls back to NumPy otherwise. `SYNTHETIC_FLAT_GPU=cpu` forces NumPy.
Reductions run on row tiles (default 32 rows), not a 90-frame cube.
