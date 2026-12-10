# Star Party real flat-frame calibration plan

**7 December 2026 (America/New_York).** Against `main` `86dfb43`. Live View post-processing stays frozen at commit `2090517` — do not change `stretch.py`, `enhance.py`, or the #33–#37 stack. This planning step does not push, open PRs, or touch the live TUF host.

This is the plan for **real** flats. It extends already-merged synthetic autocal (PR #30 and phases 1–2 on `main`: `backend/app/engine/autocal.py`, `docs/autocal.md`). Real masters already win. Do not rebuild that path.

## What already exists

- **Build/apply:** `CalibrationSet.build`, `combine`, `normalize_flat`, and `CalibrationSet.apply` in `backend/app/engine/calibration.py`. Sigma-clipped mean in row strips (`kappa=3`, 3 iterations; median if <3 frames). A matching dark-flat, library `master_darkflat`, exposure-matched dark, or bias is subtracted, then each CFA cell is normalised to median 1 **before debayer**. Apply order is `(light − dark)` — or bias / `offset_frame` / `estimate_pedestal` if there is no dark — then divide by `max(flat, 1e-3)`. Size mismatches raise `CalibrationError`.
- **Session:** `set_calibration`, `_load_calibration`, `_choose_offset`, `recalibrate`, `calibration_plan` in `backend/app/engine/session.py`. Offset rules are in `docs/calibration_offset.md`.
- **Library:** `frame_meta()` / `match()` in `backend/app/engine/master_library.py`. Flats must share camera, binning, size, Bayer pattern, and filter, and fall within 18 hours (`SAME_NIGHT_H`). Rotation and focus are not in the metadata.
- **ASIAIR import:** `Autorun/Flat` and `Plan/Flat` (`mobile/src/asiair/names.ts` `CALIBRATION_ROOTS`; host `host/asiair/names.py` also accepts plural `Flats`). ASIAIR 2.5 has **no Dark Flat type** (`names.ts`, Nov 2026): flat-darks are `Dark_` / `Bias_` at the flat exposure, reclassified by `tagFlatDarks()`. Auto flats are treated as stopping at 15 s (`FLAT_DARK_MAX_S = 20`).
- **UI:** iPhone `CalibrationSheet` (suggested 20–30 flats, header checks via `POST /api/stacks/{id}/calibration/plan`) and a “No flats” badge in `mobile/src/calibrationStatus.ts`. There is a watch-for-new-flats source, but no pre-session checklist and no Windows-host prompt.
- **Autocal:** `has_real_calibration` / `resolve_toggle` disable `master_synth_*` when any real master exists for that member/rig. The library never adopts synth files.

**Gap:** one `master_flat.fits` per rig. A meridian flip needs more than one master, and `has_real_calibration` is all-or-nothing, so a flat that matches only half the lights disables autocal for the rest.

## Facts from Justin’s ASIAIR (6 Dec 2026 SMB scan)

Lights are `EMMC Images/Autorun/Light/IC 342/`, 90 × 240 s, ASI2600MC, Bin1, gain 100, with angle and temperature in the name (`…_88.5deg_-10.0C_0001.fit`). Frames 0001–0032 are ~88.5°; 0033–0090 are ~268° (a ~180° meridian flip). `parseAsiairName()` does not read `NNdeg`. EMMC has no `Autorun/Flat` for that night. USB has at least one older set, `ASIAIR/Autorun/Flat/Flat_191.7ms_…_20261121-131008_270deg_…_0030.fit` (only the newest file was recorded). 270° would only be near the second group, and the 18-hour rule would reject them anyway. EMMC `Autorun/Dark` has 13 × 200 ms darks from 25 Nov (filenames to `_0030`, so the set may be incomplete) — flat-dark length, not 240 s light-darks. No `Autorun/Bias` was listed. The Dec 1–2 lights cannot be fully flat-calibrated until new same-angle, same-focus flats are shot.

## 1. Capturing flats

After lights, and **before changing focus, rotation, filter, or the imaging train**, add a Flat sequence in ASIAIR Autorun: same gain and bin as the lights (gain 100, Bin1 here), same filter, exposure **Auto**, 20–30 frames (`CAL_KINDS` already suggests this). Use a flat panel, an evenly lit tablet, or twilight sky. After a camera rotation or meridian flip, shoot a **second** set at the new angle before packing up.

Auto exposure is widely reported to aim near mid-histogram, about **32 000 ADU** on a 16-bit sensor; other guides say 22–25 k or 25–35 k. **ZWO’s public manual does not state the target.** The app should say: leave Auto on, then confirm in ASIAIR image info that mean ADU is in the middle third and not clipped.

Files land in **`Autorun/Flat/`** as `Flat_<exptime>_BinN_<cam>_gainG_<YYYYMMDD-HHMMSS>_<angle>deg_<temp>C_NNNN.fit` (confirmed on Justin’s USB). Plan mode uses `Plan/Flat`. Then cap the scope and run Dark or Bias at **the auto-flat’s exposure** (read it from the filename, e.g. 191.7 ms). Those frames land in `Autorun/Dark` or `Autorun/Bias` and become darkflats via `tagFlatDarks()`. A true minimum-exposure bias (`< 1 ms`) stays a bias and can still calibrate the flats. 240 s light-darks are a separate library and are not required to build the master flat.

Keep the “No flats” badge. Add a short checklist on `CalibrationSheet` and the Windows host dashboard: (1) do not move focus or rotate; (2) Autorun → Flat → Auto, 20–30, same gain/bin/filter; (3) capped Dark/Bias at that exposure, 20–30; (4) after a flip, shoot another set. The existing watch source should auto-import `Autorun/Flat` and offer `set_calibration` + `recalibrate`.

## 2. Matching flats to lights

Extend `frame_meta()` and `parseAsiairName()` (and `host/asiair/names.py`) with **angle** from the filename `_<number>deg_` (already on Justin’s files) and, when present, FITS cards `ANGLE`, `ROTATANG`, `CAMANGLE`, or `OBJCTROT` (exact card unverified). Match within **2°**. A 180° flip is a different bucket. Read **focus** from `FOCUSPOS` / `FOCPOS` / `FOCUSER` if present (propose 20 EAF steps). If the card is missing, do not fail the match; record `focus: unknown`. Keep today’s hard checks: camera, binning, size, Bayer, filter, and (for darkflats) gain, offset, and exposure.

**Fallback ranking** (first hit wins; always record the reason in `calibration_state`): (1) same session, same angle (and focus if known); (2) same night (18 h), same angle; (3) library master, same camera/gain/bin/filter/angle/(focus), **age ≤ 14 days**, warned after 7 days; (4) no match — do not apply a wrong-angle flat; that light keeps autocal or stays unflattened, with a warning. Age uses `DATE-OBS` or the filename timestamp. Today’s hard 18-hour reject becomes rank 2, not the only rule. Group lights by angle (for IC 342: ~88.5° and ~268°).

## 3. Applying them

Keep `CalibrationSet.build` / `apply` arithmetic. Reject individual flats that are saturated (clip at 65 535, or median ≳ 55 000 ADU) or underexposed (median ≲ 8 000 ADU), with a note like `skipped.darkflat`. Require ≥10 accepted frames or fail closed and leave autocal on. Write per-group masters (`master_flat.fits` plus `master_flat_<angle>.fits` and provenance). `_load_calibration` picks the master that `match("flat", …)` accepts for **that light**. Change `has_real_calibration` from “any real master on this rig” to “this light has a matching real flat” so a 268° flat does not disable autocal on the 88° lights. `master_synth_*` still must never enter the library. Calibration stays pre-debayer, pre-align (`session.py` ~L1117). Do not route this through the frozen postproc path.

## 4. Verification

Reuse `backend/tools/autocal_eval.py` `metrics()` (`background_flatness_rms`, `dust_donut_amplitude`) and `Session.master_metrics()` (`corner_falloff`). Add **residual ring contrast**: after a radial model is removed, RMS of a 2–8 px band-pass on sky pixels in known dust-ring regions (`synth.make_flat`, and annotated real regions once session flats exist).

**CI gate (synthetic):** a `synth.make_light` cube with known vignetting and dust, calibrated with `CalibrationSet.build`, must cut `dust_donut_amplitude` and `|corner_falloff|` by at least 10× vs uncalibrated, and must not apply a 180°-rotated flat to the other group. Tests sit next to `test_engine.py`, `test_darkflat_offset.py`, and `test_recalibrate.py`. A real IC 342 re-stack is a manual gate after Justin captures matching flats (not a CI fixture). Compare ring contrast and corner/centre before vs after, then view the linear stack with the frozen `2090517` stretch only.

## 5. Phased PRs (none merged without Justin’s OK)

| PR | Scope | Effort |
| --- | --- | --- |
| **F1 – Capture checklist and import gaps** | Checklist on `CalibrationSheet` and the Windows host dashboard; prompt for a second set after a flip; walk `Autorun/Flats` on the phone (host already does). Optional `Live/Flat` if confirmed on the rig. No engine math. | ~2 days |
| **F2 – Angle/focus metadata and ranking** | Parse `NNdeg`; extend `frame_meta` / `match`; fallback ranks and 14-day library age; tests for 88.5° vs 268° names. Still one master per rig (warn on mixed angles). | ~3 days |
| **F3 – Per-light master selection** | Multiple `master_flat_<angle>.fits`; `_load_calibration` selects per light; per-light `has_real_calibration`; saturated/underexposed rejection. This is the PR that removes rings after a flip. | ~4–5 days |
| **F4 – Verification and eval** | Ring-contrast metric, CI gates on synthetic dust, `autocal_eval.py` for real vs synth vs none. Document the frozen postproc commit. Manual IC 342 review only after new flats exist. | ~2 days |

About **11–12 engineering days**, stacked in that order. F1 can ship alone for the next imaging night. F3 is the one that fixes dust rings when a session has more than one camera angle.

## Unverified

- **Official auto-flat target ADU** is not in the public ZWO manual (the 2018 PDF only describes Autorun). Mid-histogram / ~32 k ADU is community consensus, not a vendor number.
- **Exact FITS keyword for camera angle.** ASIAIR 2.5.1 notes say the angle is in the filename and header; earlier firmware often omitted the header card. No sample IC 342 header was opened here — confirm the card on one real `.fit` before hard-coding a single keyword.
- **Focus in the header.** Users asked ZWO for `FOCUSPOS` in 2022. I could not verify that current ASIAIR + EAF writes it. Matching must tolerate a missing card.
- **Udisk flat-set size**, and whether the 13 × 200 ms EMMC darks are a trimmed 30-frame dark-flat set (the scan often kept only newest/oldest).
- **Justin’s ASIAIR app version**, and whether this rig uses `Live/Flat` or `Plan/Flat` (`Plan` was empty; `Live` was not enumerated for calibration).
- Dust on the sensor window stays in pixel space through a 180° flip; dust on an element that does not rotate with the camera does not. Treat different filename angles as different flats even when the difference is 180°.

## Out of scope

No post-processing retune. No merge, deploy, or TUF/Docker/cloudflared change until Justin OKs a PR. Do not try to “fix” the existing IC 342 masters with the Nov 21 270° USB flats.
