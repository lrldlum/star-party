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

Amp glow is additive and fixed on the sensor, but it is smooth. This map does not remove it. Real darks are required. A synthetic flat (phase 3) cannot remove it either, because a flat is multiplicative.
