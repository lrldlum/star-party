# Synthetic calibration from the lights

When a member uploads no flats, darks, or bias, the host can build calibration from that member's own
lights. Real frames and library masters always win. Synthetic products are files named `master_synth_*`
in `calib/<member>/<rig>/`. Library reuse (`master_library.find_masters`) never adopts them as
`master_bias`, `master_dark`, `master_flat`, or `master_darkflat`.

The choice is per member and per rig. The toggle lives on the stack manifest (`autocal`) and is set with
`POST /api/stacks/{id}/calibration/autocal` (`enabled`: `true`, `false`, or `null`). `null` is auto:
on when that rig has no real calibration, off when it does. Forcing the toggle on does not override a
real master.

`GET /api/stacks/{id}` reports this under `calibration_state.autocal` (dither, toggle, whether synthetic
calibration is active) and `calibration_state.before_after` (a preview slot; the image is written when
synthetic calibration is first applied). The party payload copies both onto `stack`. Each party member
also gets `autocal: {active, dither, warning}`.

## Dither

Registration already stores a transform per accepted light. The translation column is where the source
origin lands in the reference frame. For one rig that change is the dither in pixels.

Status is `dithering`, `not_dithering`, or `unknown` (`backend/app/engine/autocal.py`):

- fewer than 4 registered lights: `unknown`
- at least 3 places, separated by at least 2 px, over the whole set: `dithering`. A dither every frame (median step ≥ 2 px) counts, and so does a dither of a few pixels that then sits for several frames (the median step is ~0; the places still count). The shift is the sensor center, not the origin, so a small rotation of a 6248×4176 frame is not a dither
- otherwise `not_dithering` (parked, guiding drift, or a single recenter)

The FITS `OFFSET` header is a driver setting, not ADU. It is not a pedestal. See `docs/calibration_offset.md`.

## Pedestal and hot pixels (phase 2)

When the rig is dithering and the toggle is active, `build_autocal` writes:

- `master_synth_bias.fits`, a constant frame at the 10th percentile of star-masked pixels (median across the lights). Stars are masked so they cannot lift it. Cold pixels are rare enough that the 10th percentile stays on the sky floor.
- `master_synth_hot.fits`, pixels that are hot or cold in sensor coordinates across the dithered lights. Each light is high-pass filtered (pixel minus a wide local median) so vignetting, which is also fixed on the sensor, is not flagged. Stars move, so they fall out of the cross-frame median. The map is built in row strips; the lights are never stacked into one cube.

Both are loaded by `_load_calibration` only while the toggle is active and that kind has no real master, and applied by `CalibrationSet.apply` / `recalibrate`. The sub records them on `synthetic_cal`, not on `calibrated`, so the app does not treat them as uploaded bias or darks.

Without a dither the builder writes neither file and sets `synthetic.warning` to `not_dithering`. Isolated hot and cold pixels are still removed by the existing single-frame cosmetic correction.

Amp glow is additive and fixed on the sensor, but it is smooth. This map does not remove it. Real darks are required. A synthetic flat cannot remove it either, because a flat only divides.

## Super-flat (phase 3)

`superflat` builds `master_synth_flat.fits` from the raw lights, before debayer:

1. Subtract the synthetic pedestal.
2. Remove each frame's own plane. The sky gradient changes from frame to frame. Vignetting does not, and it is mostly radial, so a plane does not take it.
3. Mask stars (NaN) and normalize each frame by its sky level.
4. Sigma-clipped median via `combine()`, in row strips. An 89 x 26 MP cube is never loaded. One strip of 89 ASI2600 frames is about 0.7 GB, under a 2 GB budget. This path stays on the CPU.
5. Fit a smooth radial model with `stretch._radial_terms`, per CFA cell, rejecting dark outliers so a dust donut does not pull the model.
6. With a dither, multiply the radial model by a lightly smoothed residual so the dust donut is corrected. Without a dither, keep only the radial model (`flat_mode: vignetting_only`) and set `warning` to `not_dithering`. Dust and leftover stars would otherwise be frozen into the flat. The app should show that warning. Cosmetic correction still runs.
7. Normalize each CFA channel to median 1, same as a real master flat (`normalize_flat`).

The live stack builds this the first time a rig has 16 kept raw lights, then again every `full_restack_every` lights (10 by default). The raws stay on disk. The preview from just before the first build is copied to `outputs/before_autocal.png` and served at `GET /api/stacks/{id}/live/autocal-before.jpg`. `calibration_state.before_after` says whether that image exists. The party payload adds `autocal_before_url`.

### Comparing a folder of lights

```
cd backend && python3 tools/autocal_eval.py /path/to/lights
```

The script stacks the folder with synthetic calibration off and on, then prints background flatness (large-scale RMS after a plane is removed), dust-donut residual amplitude, hot-pixel count, background noise, and star FWHM. Its work directories are temporary and are removed before it returns. It does not write next to the lights. The 16-frame wait is only the live path; the script builds from every light it is given, so QA can run it on the IC 342 set (about 89 ASI2600MC lights) or on a shorter folder.
