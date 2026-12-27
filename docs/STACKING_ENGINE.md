# Core stacking engine (`backend/app/engine`)

The engine is self-contained: no database, no plate solver, no network. It
turns FITS, XISF, and 16-bit TIFF lights from one or many rigs into one shared
master and powers the Star Party live stack.

```
read FITS / XISF / 16-bit TIFF header -> calibrate (bias / dark / flat, optional) -> cosmetic (hot pixels)
-> debayer (RGGB/BGGR/GRBG/GBRG) -> star detection + quality gate (HFR, star-count drop, satellite trail)
-> register to the reference (triangle asterisms, affine; phase correlation for star-poor subs)
-> normalize (per-channel sky offset + star-flux scale) -> weight (inverse noise variance)
-> reject (winsorized or sigma clipping) + weighted mean -> linear float32 FITS
-> applied stretch (BN + color cal + STF / arcsinh / GHS) -> 16-bit TIFF + 16-bit PNG + JPEG + preview PNG
```

| Module | What it does |
| --- | --- |
| `fitsio.py` / `frameio.py` | ASIAIR/ZWO/NINA/MaxIm header cards: `IMAGETYP`, `EXPTIME`/`EXPOSURE`, `GAIN`, `OFFSET`, `CCD-TEMP`, `BAYERPAT` (+`XBAYROFF`/`YBAYROFF`), `FOCALLEN`, `XPIXSZ`, `XBINNING`, `RA`/`DEC` or `OBJCTRA`/`OBJCTDEC`. 16-bit BZERO files are decoded. XISF FITS keywords and 16-bit TIFF ImageDescription cards are copied onto the same header. Pixel values stay linear float32 ADU. |
| `calibration.py` | Sigma-clipped master bias/dark/flat, dark scaling by exposure when a bias exists, flat normalization per CFA cell (corrects vignetting/dust without changing white balance), hot-pixel map from the dark, and darkless cosmetic correction. |
| `debayer.py` | Bilinear demosaic by normalized convolution (exact edges, NaN-safe). |
| `stars.py` | `sep` detection, FWHM, eccentricity, background/noise; rejects trailed, star-starved or unresolved frames. |
| `frame_gate.py` | Pre-stack gate: reject or flag `high_hfr`, `low_star_count`, and `satellite_trail` before registration. Host can toggle checks or override one rejected sub. |
| `align.py` | Triangle-invariant matching (rotation-, scale-, flip-invariant, so a 600 mm Newtonian and an 80 mm refractor with a diagonal register to each other), least-squares affine refinement, bicubic warp; FFT phase correlation fallback for star-poor subs from the reference rig. |
| `integrate.py` | Normalization, winsorized / sigma clipping with a noise floor, weighted mean, chunked over rows to bound memory, per-frame rejected-pixel fraction; `RunningStack` for cheap incremental updates. |
| `stretch.py` | Applied stretch (see below). |
| `outputs.py` | Linear FITS with `NCOMBINE`, `EXPTIME`, per-contributor `CONTRnn` cards and HISTORY; 16-bit TIFF (tifffile), 16-bit RGB PNG (written directly; Pillow cannot), JPEG, preview PNG. |
| `session.py` | `StackSession`: live multi-member stack, contributions, leave policy, stored stretch. Live quality weights compare FWHM in arcseconds when each frame's pixel scale is known. |
| `synth.py` | Synthetic OSC star fields, rigs, darks, bias and flats for tests and demos. |

## Leave policy (decided Nov 14 2026)

When a member leaves a party, **their subs stay in the shared stack** and they
keep their credit. That is the default for `StackSession.leave(member)`, for
`POST /api/stacks/{id}/leave`, and for `POST /api/parties/{id}/leave`.

A member may opt out when leaving with `remove_subs=true`:

- engine: their subs become `withdrawn`, the registered pixel cache for those subs is deleted, and the master is re-integrated from everyone else's data. Their name leaves the FITS header. If their first sub defined the reference grid, the grid geometry is kept (it is coordinates only, no pixels), and the manifest records `owner_withdrawn`.
- database: their accepted subs on the party's target made between the party's start and close become `withdrawn` (the stacker only integrates `accepted`, and the leaderboard only credits `accepted`), and a restack job is queued. Subs from before the party are left alone.

Rejoining lets a member upload again. It does not bring withdrawn subs back.

## Live stacking

Each accepted light folds into a running accumulator (weighted sum + weight
sum + running sum of squares) in O(1) time and O(1) extra memory. The GPU
copy stays resident on CUDA, MPS, or Metal when that backend is selected.
Checkpoints are published with `atomic_replace` so a restart reloads the
stack without re-reading prior subs. A full re-accumulate runs only when
calibration masters change, the reference frame is rebased, membership
requires it, or the host calls `POST /integrate`. Per-sub timings
(`ingest_ms`, `align_ms`, `accumulate_ms`, `preview_ms`, `total_ms`, sub
count) are stored on the manifest as `last_sub_timing` and logged.
`live.bin_factor=2` quarters the pixels for faster phone-side previews.

## Applied stretch

The linear FITS is never modified. The stretch reads the linear master,
applies these steps to a copy, and writes `master_stretched.tif` (16-bit),
`master_stretched_16bit.png`, `master_share.jpg`, and `preview.png`:

1. **Background neutralization:** each channel's sky (low quartile of tile medians) moved to a common level.
2. **Color calibration:** `stars` takes median R/G and B/G aperture flux of unsaturated stars as a white reference and scales R and B about the sky. `average` uses the whole-image mean. `none` skips it. This step fixes the green cast of OSC data.
3. **Stretch:**
   - `stf` is the PixInsight ScreenTransferFunction auto stretch. Shadows clip `c0 = median + shadows_clip × MADN` (default −2.8). Midtones `m = MTF(target_background, median − c0)` (default target 0.25).
   - `arcsinh` has a factor solved so the sky lands on the target. In linked mode it is color-preserving.
   - `ghs` is the generalized hyperbolic stretch (D, b, SP, LP, HP). D is auto-solved when it is not set.
   - `linear` applies the black and white points only.
4. **Linked or unlinked:** linked uses one set of statistics for all channels. Unlinked computes them per channel.
5. Optional saturation, plus manual `black_point`, `midtones` and `white_point`.

Parameters are stored per stack in the manifest (`StretchParams`). They are
validated before they are saved, and every live update re-applies them.
`PUT /api/stacks/{id}/stretch` (host only) changes them and re-renders from
the linear master without restacking. `POST /stretch/preview` lets any member
try settings and get a JPEG back without saving anything.

## HTTP API (`app/engine_routes.py`, mounted in `main.py`)

`POST /api/stacks`, `GET /api/stacks/{id}`, `POST /join`, `POST /leave {"remove_subs": false}`,
`POST /subs` (multipart `file`, `rig`), `POST /calibration` (multipart `kind`=bias|dark|flat|darkflat, `files[]`, `rig`),
`POST /integrate` (host), `GET /contributions`, `GET|PUT /stretch`, `POST /stretch/preview`,
`GET /outputs/{fits|tiff16|png16|jpeg|preview}`. Stacks live under `STACKS_DIR` (default `$DATA_DIR/stacks`).

Each accepted light stores a sky-background measurement (`sky_median_adu`, `sky_mad_adu`,
`sky_flux_per_s`) from the calibrated frame before sky-matching. `GET /contributions` and
party member payloads include the contributor median so mixed-Bortle groups can see real
sky brightness beside each Bortle class. `POST /integrate` also writes an optional
dark-sky-weighted master under `outputs/dark_sky/` (`GET /masters/dark-sky/{fits|preview|live}`).
The standard master weights and files are unchanged. Dark-sky weights are the standard
weights times inverse sky flux per second and relative SNR.

## Per-filter masters and Ha blending (`channels.py`, Nov 14 2026)

Every light is assigned a channel when it arrives and each channel gets its own
master on the shared reference grid. Subs of different filters are never
averaged together.

| Channel | Which subs |
| --- | --- |
| `color` | OSC / Bayer (`BAYERPAT` present) or already-RGB subs, whatever `FILTER` says (an L-eXtreme on a 2600MC is still color) |
| `L` `R` `G` `B` | mono subs whose FITS `FILTER` is a broadband filter; a mono sub with no `FILTER` card counts as `L` |
| `Ha` `OIII` `SII` | mono narrowband subs (`Ha`, `H-alpha`, `Ha 7nm`, `O3`, `OIII 6.5nm`, `S2`, `SII`, ...) |
| `other` | mono subs with a filter name we do not recognize; kept out of the named tabs |

- Each channel is normalized against the first sub of the *same* filter (never an Ha sub against an OSC sky) and integrated on its own. Masters go to `outputs/channels/<channel>/` (`master.fits` with a `FILTER` card, `master_linear.npy`, `preview.jpg`). Mono masters are single-plane FITS.
- `outputs/master.fits` stays the *primary* master: color when there are OSC subs, otherwise the first mono channel with data (L first).
- `StackSession.masters()` lists the eight tabs (empty ones included) with sub count, integration time and contributors.
- `blend_ha(master, ha, target, strength, mode)` blends an Ha master into the red channel (`screen`, `max`, `add`) or into the luminance (`lighten`, `add`, `screen`) with strength 0..1. Ha's sky is matched to the target's sky first so only emission is lifted. Ha-to-L on an RGB master scales R, G and B by L'/L, which keeps hue and saturation. `StackSession.blend()` writes `outputs/blend/<R|L>/master.fits` + `preview.jpg` and never modifies the per-filter masters.
- Database side: `Sub.channel`, a `target_masters` table (one row per target and channel), and `stack_target` stacks every channel onto one WCS grid (`pipeline.stack.stack_channels`). `Target.master_key` keeps pointing at the primary master.
- API: `GET /api/stacks/{id}/masters`, `GET /api/stacks/{id}/masters/{ch}/{fits|preview}`, `POST /api/stacks/{id}/blend`, `GET /api/stacks/{id}/blend/{R|L}/{fits|preview}`, `GET /api/targets/{id}/masters/{ch}/{preview.png|master.fits}`.

## Tests

```bash
PYTHONPATH=backend:backend/tests pytest backend/tests/test_engine.py backend/tests/test_stretch.py \
  backend/tests/test_stack_api.py backend/tests/test_party_membership.py
```

`backend/tests/data/public` holds public sample FITS from astropy-data: five
real 5 s M13 CCD lights and the DSS Horsehead plate. Tests that need them skip
when the files are missing. Sample outputs: `PYTHONPATH=backend python scripts/engine_demo.py OUT`.

## Known gaps

- Bilinear debayer only (no VNG/AHD). Affine registration only, with no distortion polynomial, so very wide or coma-heavy fields may soften at the corners.
- Star color calibration uses the stars themselves as a white reference. There is no catalog photometry (PCC/SPCC), because that needs a plate solve and Gaia data.
- No drizzle, no local normalization, no gradient removal (DBE/ABE).
- Full-resolution 2600MC frames (26 MP) are cached as float32 RGB, about 313 MB per sub on disk. Use `bin_factor=2` for live previews, or prune the cache.
- Mixed mono + OSC parties stack mono as luminance in all three channels. Per-filter masters are not implemented.
- `ROWORDER` is read but not used to flip the Bayer pattern. ASIAIR files do not set it.

## Final reprocess from retained raws

Run from the repository root with the backend dependencies installed:

```bash
PYTHONPATH=.:backend python -m app.engine.final_reprocess /path/to/stack
```

Use the stack directory that contains `manifest.json` and `raw/`. Run after
uploads and calibration changes have finished, while the accepted raw lights
are still retained. The command respects host exclusions and fails if an
included accepted light is missing. It runs on the CPU without a database or
credentials. Each light needs celestial WCS in its FITS image header or a local
astrometry.net `solve-field` solution. Pass `--solve-config` to use a specific
local astrometry.net configuration.

The command prints the completed directory under `<stack>/final_reprocess/`.
Its `party/` directory holds the per-filter masters and `master.fits`, the
party accumulator master for the primary channel. When the largest native pixel
scale is at least 1.5 times the smallest, `wide/` covers the full footprint at
the coarsest native scale and `detail/` uses the more finely sampled lights on
their own footprint. Both include the filters available on their grid. Named
mono masters use their filter names. OSC and unrecognized mono filters use
separate files with the filter in the FITS `FILTER` card.

An interrupted run can resume with the same command. Prepared lights and
completed layers are kept until the full set publishes. Repeating a completed
run with the same inputs returns the existing set. A change to the inputs
creates a new set. The command preserves the raw lights and live-stack
products.

After the party is closed, the host can also start the same rebuild from the
app with **Build final masters**. The host-only job reports `queued`,
`running`, `completed`, or `failed`. When mixed pixel scales produce `wide`
and `detail` masters, those layers are registered in Library → Masters with
FITS, TIFF, PNG, and JPEG downloads.
