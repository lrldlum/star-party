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
