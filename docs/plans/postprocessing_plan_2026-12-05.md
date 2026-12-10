# Star Party Live View post-processing plan (Dec 5, 2026)

Justin, Dec 5 10:03 PM: "let's add post processing features as well such as background extraction, blur xterminater and star reduction similar scripts like photmetroc color calibration. The intent is that the live view looks fabulous."

Roadmap slot: after the ASIAIR import (GDL-21), the Windows app (GDL-18/13) and the PDF items (GDL-19). Build starts after the Dec 6 reset.

## Rules
- Runs only on the host computer's GPU (CuPy/CUDA, with a NumPy CPU fallback). Never on the phone.
- The raw running stack is never modified. The pipeline writes a separate processed preview (preview.png plus processed_stf.npz) and the raw/processed choice is a Live View toggle.
- Each step is a separate toggle with sane defaults, stored per party in the host config.
- Re-run is throttled (for example every N frames or 60 s), because the full chain is slower than a plain stretch. Live View keeps showing the last good image with its timestamp.
- No commercial code or models (BlurXTerminator, StarXTerminator, NoiseXTerminator, PixInsight scripts). Check every third-party license before adding it; prefer our own code.

## Pipeline (in order)
1. **Background / gradient extraction (our own, GraXpert-like).** Sample background in a grid, reject stars and nebula with sigma-clipping plus a star mask, fit a low-order 2D polynomial or an RBF surface per channel, then subtract (or divide for vignetting). GraXpert is GPL-3, so it gets no bundled code; at most an optional external call if Justin installs it himself.
2. **Photometric color calibration (SPCC-like).** Plate solve with the solve-field (astrometry.net) the field pipeline already uses, or optional ASTAP (check the CLI license and the star-database terms first). Match detected stars to Gaia DR3 BP/RP colors (catalog cached on the host, needs network only the first time), fit per-channel white-balance gains from G2V-like stars, and neutralize the background. If the solve fails, fall back to a star-color average white balance.
3. **Deconvolution / sharpening (BlurXTerminator-like, our own).** Measure the PSF from unsaturated stars (median stacked cutouts, or Moffat fit), then run GPU Richardson-Lucy with total-variation regularization and a deringing star mask, limited to a few iterations, on luminance only. An ML model only if a permissively licensed one exists (to check later).
4. **Star reduction (our own).** Build a star mask from detected stars and apply morphological erosion/min-filter shrinking blended through the mask (classic star-reduction technique), with a strength slider. StarNet++ isn't permissive, so it's excluded unless its license checks out.
5. **Auto stretch.** The current STF auto-stretch, plus an optional arcsinh color-preserving stretch and a mild saturation boost.
6. Optional later: noise reduction (GPU non-local means or wavelets), applied mainly to the background.

## Engineering
- New module, for example backend/app/engine/postprocess/, with one file per step and a pure function per step (array in, array out), plus a runner that reads the toggles.
- Host API: GET/PUT /host/api/party/postprocess with the toggles and strengths, and the Live View raw/processed switch. A Windows app panel follows the v5 design (CDS mockup).
- Tests: synthetic frames with a known gradient, color cast, blur and stars. Each step gets a fail-before/pass-after metric test (residual gradient, white-balance error, FWHM drop, star area drop), plus a test that the raw stack bytes don't change.
- QA: before/after images on the real IC342 89-sub stack on the TUF (stacks/5b9bc8842dff), with timings on the RTX 2060.

## Order of PRs after the reset
1. Framework, toggles and auto stretch, plus background extraction.
2. Photometric color calibration.
3. Deconvolution.
4. Star reduction (and optional noise reduction).


## Final acceptance gate (Justin, Dec 6 2026, 3:04 PM ET, in his words: "The final test needs to be an auto calibrated and post processed photo of those 90 images sent to you here for my review.")

- Input: the full 90-light IC 342 run (240 s, ASI2600MC, gain 100), already pulled to the TUF on Dec 3 (EMMC Images/Autorun/Light/IC 342; stack 5b9bc8842dff). Use no real calibration frames.
- Stack on the TUF host (CUDA, RTX 2060) with auto-calibration ON and the full post-processing chain: background extraction, photometric color calibration, deconvolution, star reduction, stretch.
- Also produce the matching control: same 90 lights, no calibration, no post-processing (default stretch only).
- Export both as a full-resolution PNG plus a JPEG to the box under /workspace/starparty/final_test/.
- Run in a separate temporary session. Leave the raw stack untouched, and delete the test data on the TUF afterward.
- Send the files to Chief Of Staff for Justin's review. Sign-off for both features depends on his approval of this image. It is not merge approval.
