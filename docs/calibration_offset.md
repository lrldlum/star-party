# Sensor offset when there is no bias and no dark (lights + flats + flat darks)

Branch `rig-features`, Nov 24 2026. Code: `backend/app/engine/calibration.py` (`estimate_pedestal`,
`CalibrationSet.apply`), `backend/app/engine/session.py` (`_load_calibration`, `_choose_offset`,
`library_bias_for`). Tests: `backend/tests/test_darkflat_offset.py`.

## The problem

A raw light is `L = P + D*t + S*F` (P the sensor offset/pedestal, D*t dark current, S the sky and target, F the
optical flat). Flat correction is only right on the offset-free part: `(L - P) / F = S + D*t/F`.

With flats + flat darks only, the master flat is right (`flat - master flat dark` removes the flats' own offset),
but the engine used to divide the light **with P still in it**: `L / F = S + P/F + ...`. P/F is an
inverse-vignetting gradient: with a 500 ADU pedestal (ASI2600 at offset 50) and 25-35 % corner vignetting the
corners came out 11 % brighter than the centre (28 % for a mono camera with a 2048 ADU pedestal). Flat-dark-only is
Justin's normal workflow and very common with ASIAIR users, so this hits most of the group.

## What removes P, in order

Only when a flat is present and the member has no master bias and no master dark (with either, nothing changes):

1. **A matching master bias from the member's library** (any earlier stack of theirs): same camera, gain, offset,
   binning, frame size and Bayer pattern; sensor within 2 C when both are known (`master_library.match("bias")`).
   Subtracted pixel by pixel. Looked up once per light setup (cached 5 min), never someone else's.
2. **This rig's master flat dark**, when its provenance matches the light by the same bias rule (camera, gain,
   offset, binning, size, Bayer). A flat dark is a bias plus a few ms-s of dark current, so it carries the light's
   own offset pixel by pixel, including the fixed-pattern (amp glow is not removed; that needs darks). In Justin's
   workflow flats and lights share gain/offset, so this is the path that normally runs.
3. **A pedestal fitted per light from the flat's vignetting** (`estimate_pedestal`). Away from stars
   `L = P + S_c * F` for each CFA cell c. Pixels are binned by F (24 quantile bins per cell, stride 4), the
   median of L in each bin is taken (stars, hot pixels and satellites drop out of a median), and one least-squares
   fit with a shared intercept P and one sky slope per CFA cell gives P; bins further than 3.5 MAD from the line
   (a nebula, a gradient) are dropped and the fit repeated. P is clamped to `[0, darkest bin median]`.
   Not fitted when the flat varies less than 4 % (p5..p95): the error P leaves is `P*(1/F - 1)`, which is small
   exactly when F is close to 1, and a fit would be noise.
4. Otherwise nothing is subtracted (`offset.source = "none"`), as before.

Each light records what was done in `sub.offset` (`{"source": ..., "adu": ...}`); a recalibrated light gets it too.

## Why not header OFFSET x the camera's ADU scale

`OFFSET` is a driver setting, not ADU. The ADU it gives depends on the sensor's ADC depth, the vendor's scaling
and the gain (ZWO, QHY, Player One, Touptek and DSLRs all differ, and ZWO changes it between models). A table
would be wrong for any camera not in it, which conflicts with "must work for any camera". The fitted pedestal needs
no camera knowledge; header OFFSET is still used, but only to decide whether a bias or flat dark matches the light.

## Measured (synthetic, `docs` numbers from `test_darkflat_offset.py` frames)

Residual background gradient, corners vs centre, after flat correction:

| frame | before | flat dark as offset | fitted pedestal (P found / true) |
| --- | --- | --- | --- |
| OSC (2600-class), 500 ADU, 35 % vignetting | 10.7 % | 0.03 % | 0.07 % (501.6 / 500) |
| mono, 2048 ADU, 30 % | 28.2 % | 0.14 % | 0.17 % (2046.7 / 2048) |
| OSC, 3200 ADU, 20 % | 13.9 % | | 0.34 % (3188.9 / 3200) |
| OSC, 500 ADU, 10 % (weak vignetting) | 2.1 % | | 0.49 % (526.9 / 500) |

## Limits

- Dark current and amp glow in the lights stay without darks (unchanged; flats cannot fix it).
- The fitted pedestal assumes the sky is roughly uniform across the frame; strong light-pollution gradients and
  frame-filling nebulae make it noisier (outlier bins are dropped, and the clamp keeps it within the darkest sky).
- Flats with no flat darks and no bias still have their own offset in the master flat (out of scope here; a
  matching library flat dark is now used for them automatically).
