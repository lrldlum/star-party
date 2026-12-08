# Star Party auto-calibration plan (Dec 6, 2026)

Justin, Dec 6: "let's do auto-calibration option, just ensure they dither. I want this to be one of the major things of this app. We need to make this a huge breakthrough."

This is a headline science feature, not a stretch or a Live View filter. When a member uploads lights and no flats, darks or bias, the host builds synthetic calibration from those dithered lights and applies it through the same path real masters already use. Real calibration frames always win. The linear FITS is what gets calibrated; the preview stretch is unchanged in role.

This plan is grounded in `cursor/asiair-drive-folder-a6c0` (`c540e44`), which has the latest host stacking code. The engine that actually calibrates and stacks lives under `backend/app/engine/`, not under `host/` (that tree is the desktop/ASIAIR/uploader shell).

Roadmap slot: after the ASIAIR import (GDL-21) and in parallel with the Windows app / PDF work once those land enough to hang UI on. Build starts as stacked PRs on the current engine branch. UI waits on Creative Design mockups.

Related docs, not to be confused with this work:

- `/workspace/starparty/pdf_ideas_2026-12-03.md` §9 and the “already in Star Party” calibration-library note, plus suggested reading-order item 2 (individual masters, calibration library). Auto-cal must obey the same match-key discipline and the “don’t silently substitute” rule: synthetic masters are labeled, versioned, and never passed off as real flats/darks.
- `/workspace/starparty/postprocessing_plan_2026-12-05.md` and `backend/app/engine/enhance.py`. Post-processing is a *preview-only* chain (background extraction, color cal, deconvolution, star reduction) written to `preview.png` / `processed_stf.npz`. Auto-calibration runs *before* registration and integration and changes the science lights. Do not fold gradient removal into the preview pipeline and call it calibration.
- `docs/calibration_offset.md` and `docs/STACKING_ENGINE.md`. The known gaps list already calls out “no gradient removal (DBE/ABE)” and “no local normalization.” This feature is how we close the first of those for members who did not shoot flats.

---

## 1. What already exists (do not rebuild)

The live engine already has a complete real-calibration path. Auto-cal should produce masters that this path can apply.

| Piece | Where | What we reuse |
| --- | --- | --- |
| Master build + apply | `backend/app/engine/calibration.py`: `CalibrationSet.build` / `apply`, `combine`, `normalize_flat`, `estimate_pedestal`, `hot_pixel_map`, `fix_pixels`, `cosmetic_correct`, `save_master`, `load_master`, `load_hot_pixels` | Strip-wise sigma-clipped combine (`COMBINE_STRIP_PIXELS = 2_000_000`, so a 26 MP × 15 cube does not take ~4 GB). Banded `apply()` (same 2 MP bands). CFA-cell flat normalization (corrects vignetting/dust without changing white balance). Darkless cosmetic correction already runs on every light when `LiveParams.cosmetic` is true. |
| Session hookup | `backend/app/engine/session.py`: `set_calibration`, `adopt_masters`, `_load_calibration`, `_choose_offset`, `add_sub`, `recalibrate`, `calibration_plan`, `calibration_state` | Lights can arrive before masters; `recalibrate()` redoes kept raws and restacks. `FULL_CAL = {bias, dark, flat}` marks a light that arrived fully calibrated. Raws are kept when calibration is incomplete (`_keep_raw`), which is exactly what auto-cal needs so it can refresh. |
| Offset when there is a flat but no bias/dark | `docs/calibration_offset.md`, `_choose_offset`, `library_bias_for`, `estimate_pedestal` | Order today: matching library bias → matching master flat dark → per-light pedestal fit from the flat’s vignetting. **FITS `OFFSET` is a driver setting, not ADU**, and is only used as a match key. Auto-cal must not treat `OFFSET` as a pedestal in ADU. |
| Registration | `backend/app/engine/align.py`: `Transform` (`matrix` 2×3, `scale`, `rotation_deg`, `to_dict` / `from_dict`), `find_transform`, `phase_correlate`, `warp` | Every accepted sub already stores `rec["transform"]`. Dither is measured from these, not from a second aligner. Translation in sensor coordinates is the inverse of `matrix[:, 2]` after undoing rotation/scale (see §3). |
| Stars / quality | `backend/app/engine/stars.py`: `detect_stars`, `superpixel`, `measure_psf`, `assess` | Star masks for the super-flat; FWHM must be unchanged after auto-cal (validation). |
| Integration / live stack | `integrate.py`: `RunningStack`, `robust_stats_banded`; `session.py`: `LiveParams` (`full_restack_limit=40`, `full_restack_every=10`, `bin_factor`, `cosmetic`) | First auto-cal build, then a refresh on the same cadence as a full restack, then `recalibrate()` + `live_update`. |
| GPU | `backend/app/engine/gpu.py`: `run`, `free_pool`, `is_oom`, `STACK_BACKEND=cpu\|cuda\|metal\|auto` (default **cpu**) | Same “GPU step, CPU fallback, never fail the stack” contract. TUF host is an RTX 2060 6 GB. |
| Heavy / memory | `heavy.py`: `wait_memory` (`HEAVY_MIN_AVAIL_MB` default 1536), `preempt.check()` | Auto-cal is a heavy job, same as a master rebuild: defer when RAM is short, yield to an arriving light between strips. |
| Library / match keys | `master_library.py`: `KINDS = (bias, dark, flat, darkflat)`, `match`, `find_masters`, `provenance` / `write_provenance`, `frame_meta` | Real masters live at `calib/<member>/<rig>/master_{kind}.fits` with `provenance.json`. Auto-cal writes *alongside*, never into those filenames as if they were real. |
| API | `engine_routes.py`: `POST /api/stacks/{id}/calibration`, `/calibration/reuse`, `/calibration/plan`; `apply_to=existing\|future`; `library_routes.py` `GET /api/library` | Extend these; do not invent a parallel calibration engine. Events already include `calibration_skipped`, `recalibrate`, `calib_progress`. |
| Stretch sky model (preview only) | `stretch.py`: `_radial_terms`, `_radial_model`, `_residual_grid_model`, `background_model` (comment: tuned on Justin’s uncalibrated IC 342 2600MC subs) | Reuse the *math* (radial terms, robust tile sky) inside auto-cal’s vignetting model. Do not call `background_model` on the stacked preview and claim the lights were flattened. |
| Synthetic test rig | `engine/synth.py`: `Rig` / `make_light` / `make_dark` / `make_bias` / `make_flat`, already has vignetting, one dust donut (`flat_map`), `hot_map`, `bias` ADU, `dither=(dx,dy)` in arcsec, optional `amp_glow` on darks | Extend this for a known per-frame sky gradient and for amp glow on *lights* (today `make_light` does not add `glow_map()`). |
| Tests / cleanup | `backend/tests/conftest.py`, `test_test_cleanup.py`, `test_engine.py::test_calibration_removes_vignetting_dust_and_hot_pixels`, `test_darkflat_offset.py` | Session tmp only; refuse live `DATA_DIR` / `STACKS_DIR`. Fail-before / pass-after. |
| Before/after UI primitive | `mobile/src/CompareSlider.tsx`, `mobile/app/party/compare.tsx` | Reuse for auto-cal before/after once CDS has a mockup. |
| Sensor size we must fit in memory | ASI2600MC: **6248 × 4176**, 16-bit, ~52 MB FITS, ~104 MB float32 CFA, ~313 MB float32 RGB (`docs/ASIAIR_STORAGE_SETUP.md`, `backend/tools/cuda_bench/benchmark.py`) | A naive 89-frame float32 cube is ~9 GB. Auto-cal must stay strip-wise / one-frame-at-a-time, like `combine()` and `_LazyFrame`. |

Pipeline today (`docs/STACKING_ENGINE.md`):

```
read FITS -> calibrate (bias/dark/flat, optional) -> cosmetic -> debayer
  -> stars + quality -> register -> normalize -> reject + weighted mean
  -> linear FITS -> stretch copy for preview
```

Auto-cal inserts a *builder* that runs on kept raws in sensor coordinates, **before debayer**, and feeds `CalibrationSet` so `apply()` stays the single apply path.

---

## 2. Product rules

1. **Per member and per rig**, same key as `StackSession.rig_key` / `calib/<member>/<rig>/`.
2. **Toggle**, stored on that member/rig in the stack manifest (see §5). Default **on** when that member/rig has no real bias, dark or flat (this is the breakthrough default: a joiner who only uploads lights still gets a calibrated stack). The member can turn it off. The host can see status for every rig.
3. **Applies only when that member has no real calibration frames of the relevant kind.** A real master flat disables the synthetic flat (and the super-flat is not built). A real bias or dark disables the synthetic pedestal / hot map from lights, and the existing `hot_pixel_map(dark, bias)` is used instead. Partial real cal is allowed: real darks + auto flat, or real flats + auto hot-pixel map, are fine.
4. **Real frames always win**, including library reuse via `adopt_masters` / `POST /calibration/reuse`. If real frames arrive mid-session, synthetic masters are retired (not deleted from disk until raw retention, but they stop being applied), `set_calibration` + `recalibrate()` run as they do today, and the badge switches from “Auto-calibrated” to the real kinds.
5. **Dither is required for a super-flat.** If the member is not dithering, warn them in the app and fall back to vignetting-only + cosmetic correction. No attempt to median-out dust or stars that never move.
6. **Do not silently substitute.** `master_library.match` / `find_masters` must never treat a synthetic flat or “auto dark” as a real master for a later night. Dust moves; a session sky residual is not a flat panel. Synthetic products are labeled `source: "synthetic"` in `provenance.json` and in the Library.
7. **Raws stay kept** while synthetic masters are in use. Do not set `full_on_arrival` / `FULL_CAL` for a light that was only auto-calibrated: a later refresh must be able to redo it. `RETENTION_DAYS` (default 14) is unchanged; if raws are gone, auto-cal cannot rebuild (same message as `calibration_plan`: “raw frame no longer available”).
8. Test data cleans itself up. QA on real IC342 data is read-only against the existing stack and writes its outputs under a session temp dir, never into `/workspace/astro/data`.

---

## 3. Algorithms

All of this runs on **raw / CFA data in sensor coordinates**, before `debayer.debayer`. For OSC (ASI2600MC, `BAYERPAT` e.g. RGGB) every statistic, median, gradient fit and dust residual is computed **per CFA cell** (the four `r::2, c::2` planes), then reinterleaved. `normalize_flat(..., bayer=True)` is the last step on the synthetic flat so color balance is left to the existing stretch color-cal. Mono cameras use a single plane (`step=1`).

### 3.1 Dither detection

New pure functions, e.g. `backend/app/engine/autocal/dither.py`.

Input: the list of accepted `Transform.to_dict()` values already stored on that member/rig’s subs, plus the reference grid size.

The stored `matrix` maps source (sensor) → reference. The translation of frame *i* relative to frame *j* in *sensor* pixels is obtained by composing `inv(T_i) ∘ T_j` (or, for the typical near-unity scale/rotation of one rig, the difference of the inverted translations). Use the full 2×3 inverse, not just `matrix[:, 2]`, so a field rotation does not look like a dither.

Proposed default thresholds (tunable, stored with the toggle; values in native pixels, not binned):

| Check | Default | Why |
| --- | --- | --- |
| Minimum accepted lights | 16 before the first super-flat (8 before a vignette-only attempt) | A median needs samples; 16 is also when Live View is still doing a full restack (`full_restack_limit=40`, first refresh can be earlier). |
| Median pairwise shift | **> 8 px** | Larger than typical FWHM (~3–6 px on the 2600MC at 600 mm) and larger than a dust-donut core, so stars and donuts move off themselves. |
| Distinct positions | **≥ 8** clusters at a 4 px bin | “The mount actually stepped,” not a slow drift around one pointing. |
| Span (max − min on each axis, or the diagonal of the bounding box) | **≥ 20 px** | Covers a typical dust-donut diameter and gives the median something to work with at the edges. |

Output: `{ok, mode: "superflat"|"vignette_only"|"too_few", median_shift_px, n_positions, span_px, n_frames, warning}`.

If `ok` is false: do not build a super-flat. Still run cosmetic correction (`cosmetic_correct`, already on). Optionally fit a smooth vignetting model (§3.2 fallback). Emit `autocal_dither_warning` and show it in the app.

Unit tests: synth lights with `make_light(..., dither=(dx, dy))` at known steps (pass); the same lights with `dither=(0,0)` or a 2 px wander (fail, fallback). A test that only looks at stored `Transform` dicts, with no FITS I/O.

### 3.2 Synthetic flat (“super-flat”)

New module, e.g. `backend/app/engine/autocal/superflat.py`. This is the headline algorithm.

**Goal:** a normalized master flat that captures (a) smooth optical vignetting, (b) dust donuts, and as little of the night sky gradient as possible.

**Why a plain median of lights is not enough.** A light is roughly `L = P + (S_sky(x, y, t) + S_object) * F + D*t + hot`. A median of dithered, star-masked lights still contains a sky gradient that *changes* from frame to frame (sky rotation, altitude, light-pollution angle). If that gradient is left in, the median smears it into a false flat. Vignetting `F` is fixed in sensor coordinates. The sky gradient is not.

**Pipeline, one frame at a time (never a full cube):**

1. Load the raw CFA with the existing `_LazyFrame` / `load_fits` path. Subtract the current pedestal estimate (§3.3). Optional `cosmetic_correct` so hot columns do not survive into the median.
2. **Star mask.** 2×2 `stars.superpixel(cfa)`, `detect_stars` on that luminance, dilate by ~2–3× FWHM, upsample back to the CFA (each superpixel flags its four photosites). Also mask very bright pixels (saturation / airplane trails). The mask is only used for fitting and for which pixels enter the median; it is not written into the flat.
3. **Per-frame sky gradient, sensor coords.** On unmasked pixels of each CFA cell, fit a planar or bilinear (low-order) surface: `a + b x + c y` (+ `d x y` if residuals demand it). Subtract it. This is the term that varies with sky rotation and altitude. It is *not* written into the master flat. Reject frames whose gradient fit is unstable (almost no unmasked sky, or a frame-filling galaxy that defeated the mask) and count them in the report rather than letting them poison the median.
4. **Normalize** each frame by the median of its unmasked pixels, **per CFA cell**, so overall sky level and a slow extinction change drop out.
5. **Sigma-clipped median** across the prepared frames, using `calibration.combine` (already strip-wise, `preempt.check()` between strips, `_LazyFrame` so 89 × 104 MB is never resident). Prepared frames can be memory-mapped under the stack’s tmp dir and deleted after the combine. Kappa/iterations match `combine` defaults (3.0 / 3) unless QA on IC342 says otherwise.
6. **Smooth vignetting model.** Fit a radial / polynomial model *to the median*, in sensor coordinates, using the even radial terms from `stretch._radial_terms` (`1`, `r^2`, `r^4`, `r^6`) plus a small decentering (`x`, `y` only as an optical axis offset, not as a free sky tilt — the per-frame step should already have removed tilt). This is the stable optic signature.
7. **Dust donuts.** Residual = median − smooth model. Keep mid-scale, compact, high-significance structure (a difference-of-Gaussians or a radial-profile annulus around local minima, typical donut radii of ~8–40 px at 3.76 µm). Add that residual back onto the smooth model so the master flat has both the vignetting and the dust. Report donut count and peak-to-peak amplitude in the status payload.
8. **`normalize_flat(master, bayer=True)`**, clamp with the existing `out > 0.05` guard so bad pixels do not blow up the divide in `CalibrationSet.apply`.

**Fallback when not dithering (`mode="vignette_only"`):** skip the median-of-many (stars and dust will not separate). Fit only the smooth radial model to a star-masked, maybe blurred, combination of the lights (or even to a robust tile-sky of one well-exposed frame). No dust in the flat. Cosmetic correction still runs. The UI warning is mandatory.

**What this will not do perfectly.** A frame-filling nebula or a strong residual gradient that is *fixed* in sensor coordinates (rare, but a huge dust lane plus no dither, or amp glow — see §9) can leak into the flat. The per-frame gradient fit plus star/object rejection is the mitigation, not a guarantee. That limitation is user-visible in the status notes.

### 3.3 Synthetic dark / bias and the hot-pixel map

We cannot invent a thermal dark from lights. Amp glow and smooth dark current are degenerate with vignetting and with the sky. The honest product is:

1. **A constant (or nearly constant) pedestal** subtracted before the flat divide — the same job `_choose_offset` already does when a real flat exists.
2. **A hot / cold pixel map in sensor coordinates**, plus `fix_pixels` / the existing cosmetic path.

**Pedestal (do not use `OFFSET` as ADU).** Per `docs/calibration_offset.md`, ZWO/QHY/Player One scales differ and a table would be wrong for an unknown camera. Estimate the pedestal as a robust low percentile (around 0.5–1 %) of star-masked pixels, or as the median of the darkest unmasked tiles, taken per light and then median-combined across the set so one airplane trail does not move it. Clamp to `[0, darkest-tile median]`, same spirit as `estimate_pedestal`. If a *real* matching library bias exists, `library_bias_for` already wins and this step is skipped. Header `OFFSET` remains a match key only.

Store the pedestal as `master_synth_bias.fits` (a constant or very-low-order frame, not a pretend thermal dark). Point `CalibrationSet.offset_frame` / `offset_source = "synthetic pedestal"` when `needs_offset` would have been true, or subtract it the same way a real bias is subtracted when there is no dark.

**Hot / cold map, dithered case.** A defect is a pixel that stays an outlier in *sensor* coordinates across dithered frames, after pedestal subtraction. Practical test: for each CFA cell, a pixel whose residual versus same-color neighbours is above `kappa` (start at 6–8, same order as `hot_pixel_map` / `cosmetic_correct`) in a large fraction of frames (e.g. ≥ 70 %). Stars move and fail the persistence test; hot pixels do not. Build a boolean map, save next to the masters (the existing `load_hot_pixels` sidecar pattern), set `CalibrationSet.hot_pixels`, and apply with `fix_pixels(..., step=2)` on CFA.

**Hot / cold map, undithered case.** Persistence cannot separate a hot pixel from a star that never moved. Do **not** build this map. Rely on `cosmetic_correct` (spatial, already on by default).

**Do not write `master_dark.fits`.** A synthetic “dark” that is really a pedestal plus a cosmetic map would be reused by `find_masters` / `match("dark")` on a later night and would then be scaled by exposure. That violates “don’t silently substitute.” If we need a library row, it is a distinct kind (`synth_bias`, `synth_flat`, `hot_pixels`) with `source: "synthetic"`.

### 3.4 Incremental / streaming on the live stack

Same shape as today’s “lights first, flats later” path.

1. Early lights stack uncalibrated (current behaviour when `CalibrationSet.empty`). Cosmetic still runs.
2. After each accepted sub for a member/rig with the toggle on and no real masters of that kind: update dither status from the stored transforms (cheap).
3. **First build** when `n_frames >= 16` and dither is `ok` (or `>= 8` for vignette-only). This is a heavy job: `heavy.wait_memory("auto-cal superflat")`, `preempt.check()` between strips, write masters atomically (`save_master` / `write_npy_atomic` pattern), bump a `generation` on the autocal record, then call the existing `recalibrate(member, rig)`.
4. **Refresh** every `LiveParams.full_restack_every` (default 10) new accepted lights, or when dither status flips from warning to ok, or when the host/member hits a “rebuild auto-cal” control. Do not rebuild on every single sub after the first (89 full 26 MP medians would fight the live stack for the RTX 2060 and for RAM).
5. `recalibrate()` already reloads masters via `_load_calibration`, re-applies, re-warps from the stored transform, and restacks the affected channels. Extend `_load_calibration` to install synthetic masters only when the real files are absent and the toggle is on.
6. While a rebuild is running, Live View keeps the last good master (same “last good image” idea as the post-processing plan). Emit `calib_progress` with `phase="autocal"`.
7. If the member turns the toggle off, drop synthetic masters from `CalibrationSet`, `recalibrate()` once, and the stack returns to uncalibrated (or to real cal if any).

A binned (`bin_factor=2`, already supported) **uncalibrated** running preview is kept only for the before/after slider (~78 MB float32 RGB at 2×2, not a second full-res science stack). The linear `outputs/master.fits` is always the calibrated (or real-cal, or uncalibrated) science product, never a blend of the two.

---

## 4. API, data model, library, storage

### Manifest (per member/rig)

Under `m["calibration"][member_id][rig]` add an `autocal` object, for example:

```
autocal: {
  enabled: true,
  generation: 3,
  mode: "superflat" | "vignette_only" | "off" | "deferred",
  dither: {ok, median_shift_px, n_positions, span_px, n_frames, warning},
  built_at, n_frames, notes,
  products: ["synth_flat", "synth_bias", "hot_pixels"],
  dust: {count, peak_amplitude},
  thresholds: {min_frames, min_shift_px, min_positions, min_span_px}
}
```

`calibration_state()` grows fields so the phone and the host app can render the badge and the warning without a second round-trip: `autocal` per member/rig, plus counts of lights whose `calibrated` list includes `synth_flat` / `synth_bias`. Lights record `calibrated: ["synth_flat", "synth_bias"]` (not `flat` / `bias`) so `FULL_CAL` and “fully_calibrated” stay honest.

### Files on disk

In `calib/<member>/<rig>/`:

- `master_synth_flat.fits` — normalized, CFA-aware, same shape as the lights
- `master_synth_bias.fits` — pedestal frame
- `hot_pixels_synth.npy` (or a FITS mask) — only when dither was ok
- `provenance.json` entries for those kinds with `source: "synthetic"`, `algorithm: "autocal-v1"`, frame count, dither summary, generation

Real `master_flat.fits` / `master_dark.fits` / `master_bias.fits` are untouched. `_load_calibration` prefers real files; only if they are missing and `autocal.enabled` does it load the synth products into `CalibrationSet.flat` / `offset_frame` / `hot_pixels`.

### HTTP

- `GET /api/stacks/{id}` already returns `calibration_state`. Extend it (and the party telemetry payload once #24 is in the same tree) with the `autocal` block.
- `GET|PUT /api/stacks/{id}/autocal` (member can change their own rig; host can read all). PUT body: `{enabled, rig, thresholds?}`. Turning it on when real flats exist is a no-op on the flat (real still wins) and is explained in the response.
- `POST /api/stacks/{id}/autocal/rebuild` — host or the owning member, same auth pattern as `POST /integrate`.
- Downloads: add synthetic masters to `engine/downloads.py` `member_items` / `items` and to `GET /api/library` as kinds `synth_flat` / `synth_bias` with an `"Auto-calibrated"` flag, notes, and a FITS download URL. They appear next to “my master” (the per-member linear stack from `build_member_master`) but are clearly not that product. “My master” itself is simply rebuilt by the existing member-master path after `recalibrate()`, so a contributor still leaves with their own calibrated linear FITS.
- Websocket / stack events: `autocal_built`, `autocal_dither_warning`, reuse `calib_progress`.

`master_library.KINDS` is **not** extended in a way that lets `POST /calibration/reuse` pick up synth flats. `match()` should refuse `source == "synthetic"` (or those files simply live under names `find_masters` does not glob as `master_{bias,dark,flat,darkflat}.fits` — the `master_synth_*` prefix already does that). That is the “don’t silently substitute” guarantee.

---

## 5. GPU and memory budget (TUF RTX 2060 6 GB, 64 GB system RAM)

The 2060 is also running the live stack (debayer / warp / integrate when `STACK_BACKEND=cuda`). Auto-cal must not OOM the device or stall arriving lights.

**System RAM.** Follow `combine()` / `_LazyFrame`: at most one strip of N frames in RAM (`COMBINE_STRIP_PIXELS = 2e6` → a 6248-wide strip is a few dozen rows). Prepared lights live as float32 memmaps under the stack tmp dir and are deleted in a `finally`. `heavy.wait_memory` before a build; `preempt.check()` between strips so a new light wins. Peak CPU-side working set target: well under 2 GB even at 89 × 26 MP (strips + one full-res output flat + one mask / residual).

**VRAM.** Budget **≤ ~1.5–2 GB** for auto-cal so the live stack and the Windows desktop still fit in 6 GB.

- Prefer CPU for the strip median (it is I/O and already memory-safe). GPU does not help if the cube does not fit, and 89 full frames will never fit.
- Optional CUDA (`gpu.run("autocal_…", gpu_fn, cpu_fn)`): star detection / dilation on a binned superpixel image; evaluating the radial polynomial; residual filtering for dust. One CFA frame or a 2× / 4× binned stack at a time. `free_pool` on the way out. OOM or any exception → CPU, same as warp/integrate. `STACK_GPU_STRICT` still re-raises for benches.
- Never hold a 26 MP RGB float32 plus a second work copy plus a median cube on the device.
- Time budget (QA to measure on the TUF, not a gate in v1): first build of ~90 IC342 lights should be on the order of a couple of minutes, not tens; a refresh should be similar and must not block `add_sub`. If it is slower, drop to a 2× superpixel median for the smooth model and only use full-res for the dust residual.

Metal (`gpu_metal.py`) is a later parity path if the Mac host needs the same feature; v1 is CPU + optional CUDA on the TUF.

---

## 6. UI (Windows host v5 and phone joiner)

UI waits on Creative Design mockups. Engineering should ship the API and events first so the mockups have real fields. Do not invent a layout in this plan.

Required surfaces, both on the **Windows host app** (left sidebar, v5, full color, host built in — GDL-18 / native shell) and on the **phone joiner** view:

1. A prominent **“Auto-calibrated”** badge on the live view and on that member’s contribution / rig row, including the mode (`Super-flat` vs `Vignetting only`). When real cal is in use, the badge is the real kinds (already roughly `calibration_state.by_kinds`), not “Auto.”
2. A **before/after slider** (reuse `CompareSlider`) between the binned uncalibrated preview and the current live preview, so the breakthrough is visible in the first minute after the first build. Timestamp both sides. This is a preview convenience; it does not change `master.fits`.
3. **Dither status**: median shift, number of positions, a short “dithering / not dithering” line.
4. A **warning when not dithering**: clear, actionable (“Enable dither on the ASIAIR / NINA. Without it, Star Party can only remove vignetting, not dust or a super-flat.”). Not a silent fallback.
5. The toggle, plus a short note when real frames have taken over.

Host sidebar shows every rig’s auto-cal state (same spirit as the PDF telescope-array / per-rig calibration workspace). Joiners only see their own toggle and the shared live view badge.

---

## 7. Validation

### 7.1 Synthetic fail-before / pass-after (CI)

Extend `engine/synth.py`:

- Keep vignetting, the existing dust donut, `hot_map`, and `bias`.
- Add a **per-frame planar sky gradient** that rotates or changes slope with `index` (so a naive median is measurably wrong).
- Optionally add `glow_map()` onto `make_light` for a limitation test (amp glow must *not* be fully removed; see §9).
- Generate two sets: dithered (`dither` stepped on a grid, 20–40 small frames) and undithered.

Assertions (each test fails on the uncalibrated stack / on the algorithm stub, passes after the implementation):

- Recovered flat vs `rig.flat_map()`: relative RMS in the smooth component within a few percent; dust-donut residual amplitude drops by a large factor (order-of-magnitude, exact bound from a fixture once written).
- Per-frame gradient must not appear in the master flat (correlation / residual tilt below a bound).
- Pedestal recovered within a tight ADU tolerance (same spirit as `test_darkflat_offset.py`, which already quotes 501.6 / 500 on a 2600-class synth).
- Hot-pixel map recall/precision vs `hot_map()` on dithered data; undithered data must *not* claim a persistent map.
- Undithered path: `mode=="vignette_only"`, warning set, no dust in the flat.
- Star `measure_psf` FWHM after auto-cal is unchanged within a small tolerance (calibration must not sharpen or blur stars).
- Background noise (robust MAD) does not blow up relative to a real-flat control (some noise increase is allowed; a large one is a bug).
- Real `set_calibration(... flats=..., darks=..., bias=...)` disables synth products; `calibrated` lists real kinds only.
- `find_masters` / `POST /calibration/reuse` will not adopt a synth flat from another stack.
- Toggle off restacks without synth apply.
- Incremental: after 15 frames no super-flat yet; after 16 it appears; a refresh generation bumps and `recalibrate` runs.

All artifacts go under the session tmp (`conftest.SESSION_TMP` / `tmp_path`). No writes to `/workspace/astro/data`. Large memmaps deleted in `finally` even when a test fails (`test_test_cleanup.py` contract).

### 7.2 QA on real IC342 data (TUF, not CI)

Justin’s ~89–90 dithered ASI2600MC lights, already cited as `stacks/5b9bc8842dff` in the post-processing plan. Read-only source; outputs in a scratch stack directory that is deleted after the report.

Compare three reductions of the same lights: **no calibration**, **auto-cal**, and **real flats/darks/bias** if that night has them (if not, auto-cal vs no-cal is still the acceptance bar, plus a visual check).

Metrics (reuse `enhance._tile_spread` and `session.master_metrics` where they fit):

| Metric | Expectation |
| --- | --- |
| Background flatness | P95−P5 of 8×8 tile medians on the linear master (after a low-order residual-gradient fit so we are measuring *vignetting/dust*, not the sky). Auto-cal much flatter than no-cal; close to real flats if those exist. |
| Dust-donut residual amplitude | Peak-to-peak at donut sites on a star-masked residual. Auto-cal reduces them vs no-cal. |
| Hot-pixel count in the final stack | Persistent outliers in sensor space after integration; auto-cal should drop them vs no-cal. |
| Noise | Robust background MAD; no large regression vs no-cal. |
| Star FWHM | `stars.measure_psf` unchanged within tolerance. |
| Timing and memory | First build and a refresh on the 2060; peak VRAM and RAM logged; no OOM, no stalled `add_sub`. |

QA also confirms the dither detector says `ok` on this night (it was dithered) and that the badge / warning / before-after API fields are populated. UI pixel-perfect checks wait on CDS and on the Windows shell.

---

## 8. Phased PRs (each stacked, each with tests, none merged without Justin’s OK)

Base: the current engine branch (`cursor/asiair-drive-folder-a6c0` or whatever it has merged into by then). One concern per PR, fail-before/pass-after tests in the same PR, no live TUF deploy in the PR itself.

**PR 1 — Dither detector, data model, toggle API, fail-before tests.**  
`autocal/dither.py`, manifest `autocal` block, `GET|PUT /api/stacks/{id}/autocal`, `calibration_state` fields, events stub. No masters written yet; dither unit tests (synth transforms and a tiny session of synth lights). This PR is the contract the UI and later PRs hang on.

**PR 2 — Synthetic pedestal + dithered hot/cold map + wiring into `CalibrationSet`.**  
`autocal/pedestal.py`, `autocal/hotpixels.py`, files `master_synth_bias.fits` / `hot_pixels_synth.npy`, `_load_calibration` loads them only when real bias/dark are absent and the toggle is on, `recalibrate()` already applies `hot_pixels` / offset. Tests vs `synth.Rig` hot map and known bias; undithered path does not write a persistent map; real darks win. Library reuse refuses the synth bias.

**PR 3 — Super-flat + vignette-only fallback (the breakthrough).**  
`autocal/superflat.py`: star mask, per-frame gradient, strip median via `combine`, radial model, dust residual, `normalize_flat`. Fallback + mandatory warning when dither fails. Session: first build at N frames, refresh every `full_restack_every`, atomic write, `recalibrate()`. Tests in §7.1 for recovery of `flat_map`, gradient isolation, dust, FWHM, real-flat override. This is the PR QA will run on IC342.

**PR 4 — Library, downloads, “my master,” slider preview, progress events.**  
`GET /api/library` and `downloads.member_items` grow synth kinds with the badge flag. Binned uncalibrated running preview for the before/after slider (API URL next to `preview.png`). `calib_progress phase=autocal`. Member masters rebuild through the existing path. Docs: a short `docs/autocalibration.md` pointing at this plan and at `docs/calibration_offset.md` (OFFSET is still not ADU).

**PR 5 — UI, after CDS mockups.**  
Windows host left-sidebar v5 panel and phone joiner badge, slider, dither status, warning, toggle. No science changes. If CDS is not ready, stop after PR 4 and ship API-only.

Optional later (not v1): reuse a *hot-pixel map* across nights at the same camera/gain/temp (still never reuse a synth flat); Metal path; exposing donut overlays on the quality inspector (PDF §2).

---

## 9. Risks and limitations (say these out loud in the product)

- **Gradient vs vignetting is not perfectly separable.** A sky gradient that happens to be stable in sensor coordinates, or a target that fills the frame, can leak into the super-flat. The per-frame fit and object rejection reduce this; they do not delete the physics. Status notes should stay modest (“auto-calibrated from dithered lights,” not “equivalent to a panel flat”).
- **Amp glow and thermal structure cannot be synthesized from lights.** `synth.Rig.glow_map` / real ZWO corner glow will remain without darks. Same limit already documented in `docs/calibration_offset.md`. Do not advertise “synthetic darks” as thermal calibration.
- **Non-dithered data:** no super-flat, no persistent hot map, warning on screen, vignetting-only + `cosmetic_correct`. This is a feature requirement, not a fallback to hide.
- **Narrowband / very short subs / almost no sky signal:** a super-flat needs sky photons. If the unmasked sky is too thin, refuse the super-flat, keep cosmetic + optional vignetting, and say why.
- **Filter / optical-train changes mid-party:** same rule as real flats — a synth flat is only valid for the match keys of the lights it was built from (camera, binning, size, Bayer, filter). A filter wheel change starts a new autocal generation (or a new rig key).
- **Memory and preemption on 26 MP.** A bug that loads an 89-frame cube will OOM the host process. Strip-wise I/O and `preempt` are mandatory, not optional polish.
- **Two consumers of “gradient removal.”** Auto-cal flattens lights; post-processing later removes residual sky in the *preview*. If both are naive, the preview can over-subtract. When the post-processing PRs start, they should treat an auto-calibrated master as already flattened and use a milder residual-only background step.
- **Default on is a product bet.** It is what makes this a breakthrough, but a bad first build on a non-dithered or object-filled field could look worse than no-cal. The dither gate, the warning, and the toggle (plus before/after) are the safety valves. If IC342 QA shows a regression on a metric in §7.2, default off until it is fixed — that call is Justin’s after the QA report.

---

## 10. Consistency checklist

- Real bias/dark/flat and library reuse keep today’s behaviour, including `estimate_pedestal` when a real flat exists but no bias/dark does.
- Linear FITS remains the science product; stretch and (later) post-processing still run on a copy.
- Credits, leave policy, per-filter channels, and member masters are unchanged except that they see better-calibrated lights.
- No commercial tools. No bundling GraXpert (GPL-3) into the flat builder; this is our own code.
- No merge, deploy, or TUF restart from these PRs without Justin’s OK.


## Final acceptance gate (Justin, Dec 6 2026, 3:04 PM ET, in his words: "The final test needs to be an auto calibrated and post processed photo of those 90 images sent to you here for my review.")

- Input: the full 90-light IC 342 run (240 s, ASI2600MC, gain 100), already pulled to the TUF on Dec 3 (EMMC Images/Autorun/Light/IC 342; stack 5b9bc8842dff). Use no real calibration frames.
- Stack on the TUF host (CUDA, RTX 2060) with auto-calibration ON and the full post-processing chain: background extraction, photometric color calibration, deconvolution, star reduction, stretch.
- Also produce the matching control: same 90 lights, no calibration, no post-processing (default stretch only).
- Export both as a full-resolution PNG plus a JPEG to the box under /workspace/starparty/final_test/.
- Run in a separate temporary session. Leave the raw stack untouched, and delete the test data on the TUF afterward.
- Send the files to Chief Of Staff for Justin's review. Sign-off for both features depends on his approval of this image. It is not merge approval.
