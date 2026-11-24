# StackTogether

Collaborative, live stacking for people who image the same object on the same night.

You upload calibrated sub-exposures while the session is still going. Other people upload theirs. The server plate-solves each light, groups by where it sits on the sky, and stacks a shared 32-bit FITS master that is deeper than any one contributor's data. The phone app is the main way in. The website is the public view of those masters. A small desktop bridge is optional.

The gear this was shaped around is a 600 mm Newtonian, a ZWO ASI2600MC Pro Duo (one-shot color, Bayer), an ASIAIR, and PixInsight for the finish. The pipeline is not limited to that camera. It reads `BAYERPAT`, `FOCALLEN`, `XPIXSZ`, `RA` / `DEC` or `OBJCTRA` / `OBJCTDEC`, and a WCS if the file already has one.

**Lights only.** Subs are assumed to be calibrated (darks and flats already applied). StackTogether does not build calibration masters. Optional calibration-frame upload is future work, noted below.

## Run it

Docker is the supported setup.

```bash
docker compose up --build
```

Then open [http://127.0.0.1:8741](http://127.0.0.1:8741).

That starts Postgres, MinIO (S3), a simulated ASIAIR Samba share on port **1445**, the API, and the stacking worker. Solving and stacking are CPU-only. A GPU is not required.

The simulated ASIAIR exposes a read-only share named `EMMC Images` with `Autorun/Light/<target>` and `Plan/Light/<target>`, which is the layout current ASIAIR units write. See [docs/ASIAIR_STORAGE_SETUP.md](docs/ASIAIR_STORAGE_SETUP.md) for the ZWO sources.

## Phone app

```bash
cd mobile
npm install
npx expo start
```

Expo Go covers accounts, the guides, live fields, FITS import, buffering, and sharing the master. Talking to the ASIAIR share over SMB needs a development build: the phone joins the ASIAIR's own Wi-Fi, finds it, lists the light subs and copies them (read-only) into the party stack, live as they are shot. See [Direct ASIAIR connection](docs/MOBILE.md#direct-asiair-connection-dev-build). Store builds, Apple and Google accounts, and the fact that this repo does not publish either listing are in [docs/MOBILE.md](docs/MOBILE.md).

## Desktop bridge

Optional. Python 3.11+, Windows, macOS, or a Raspberry Pi.

```bash
cd bridge
pip install .
stacktogether-bridge pair --server http://127.0.0.1:8741 --code ABCD2345 --name pier-pi
stacktogether-bridge watch-asiair --host 127.0.0.1 --port 1445
stacktogether-bridge watch-folder --dir ~/Lights
```

Get the code from **Pair a device** on the website after you sign up. The bridge is read-only toward the ASIAIR: it lists and reads, and it never deletes or writes. It waits until a file stops growing, resumes an interrupted upload, and skips a hash it has already sent. `watch-folder` is the fallback when you already have the FITS on disk.

## Prove two rigs beat either one

The automated test builds synthetic OSC lights for two cameras (different pixel scale and rotation), plate-solves them with astrometry.net against a tiny index of that same star field, rejects a trailed frame, groups the good frames into one target, and checks that the joint stack has a higher aperture SNR than either rig alone.

```bash
pip install -r backend/requirements.txt
PYTHONPATH=backend pytest backend/tests/test_pipeline.py
```

`solve-field` and `build-astrometry-index` have to be on `PATH` (`apt install astrometry.net`).

## Star Party

Star Party is the button on the home screen. Everyone nominates a target and casts one vote. If you share a location, each candidate shows its altitude and how many hours it stays above 30°. When voting closes, the leader opens a room: a websocket chat (report, host mute, host delete, and a short rate limit), the live master with a before/after slider, and a leaderboard by minutes. A solved sub from the phone or the ASIAIR bridge joins that room automatically when it lands on the winning field. Closed parties keep the final master, the chat, and the credits at `/parties`. Several parties can run at once on any Messier, NGC or IC object, named object or RA/Dec, and the host can change the target; see [docs/STAR_PARTY.md](docs/STAR_PARTY.md). Target positions: CDS/SIMBAD (ODbL 1.0), Wenger et al. 2000, A&AS 143, 9.

## How a sub becomes part of a master

1. Debayer when `BAYERPAT` is set (RGGB, BGGR, GRBG, GBRG). Mono or a `FILTER` card is stacked as luminance and does not crash the color stack. Per-filter combination is not done yet.
2. Quality: star count, median FWHM, eccentricity, background. Trails and starved frames are rejected. A merely soft frame is down-weighted.
3. Plate solve with `solve-field`, hinted by the header's RA/Dec and by the arcseconds-per-pixel implied by `FOCALLEN` and `XPIXSZ`. If the file already has a WCS, that is used.
4. Group by footprint overlap, not by filename.
5. Reproject onto one north-up grid, scale ADU by pixel area so different rigs share a flux zero point, weight by exposure and sky noise, winsorized-sigma-clip.

The field page polls for a new stretched PNG. The download is float32 FITS for PixInsight.

Real sky needs real index files. The image ships a **demo index of the synthetic field only**, so the test and the Samba demo solve offline. Mount astrometry.net indexes (for example Debian's `astrometry-data-tycho2` packages) at `INDEX_DIR` for backyard data. Wide 2600MC fields are a better match for the larger-scale indexes than for a narrow planetary catalog.

Object names come from a small bundled bright-object list. Set `SIMBAD_ENABLED=1` to ask SIMBAD when the bundled list misses. The compose file leaves that off so a night with no outbound network still names M42.

## Core stacking engine

`backend/app/engine` is the self-contained engine behind Star Party live stacks. It needs no plate solver. It reads ASIAIR/ZWO FITS headers, applies optional bias, dark and flat calibration, debayers, detects stars, and registers rigs with different scopes and cameras to each other by star patterns. It then normalizes, applies winsorized or sigma clipping, integrates with weights, and tracks each member's contribution. The output is a linear float32 FITS plus an applied stretch: STF, arcsinh or GHS, linked or unlinked, with background neutralization and color calibration. The stretch is written as a 16-bit TIFF, a 16-bit PNG and a JPEG. When a member leaves a party, their subs stay in the stack by default. They can choose to pull them out instead. Details, API and tests are in [docs/STACKING_ENGINE.md](docs/STACKING_ENGINE.md).

## Storage

Raw subs, previews, and masters are in object storage. Users, scores, and the job queue are in Postgres. Raw subs are deleted `RETENTION_DAYS` after they join a master (default 14). Masters are kept. A thousand 2600MC lights are about 50 GB. The numbers and the layout are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Guides

- [Getting started](docs/GETTING_STARTED.md), also on the site at `/guide`
- [ASIAIR storage](docs/ASIAIR_STORAGE_SETUP.md), also at `/guide/asiair`
- [Phone builds](docs/MOBILE.md)

## Limits

- The plate-solved field pipeline (`app/pipeline`) still expects calibrated lights. The party stack engine (`app/engine`) accepts bias, darks and flats per member and rig, and calibrates on the server.
- One-shot color is the path that was built. Mono is accepted and stacked as luminance. A mixed OSC-plus-mono field copies luminance into three channels and says so. Filter-by-filter masters are future work.
- The default master is capped at `STACK_MAX_EDGE` (1600 in compose) so restacks stay interactive. Set it to `0` for full resolution. Full-frame 2600MC stacks are slow on a small CPU and use a few hundred megabytes per master.
- Accounts are email and a password, plus a pairing code for the bridge. This is not a multi-tenant observatory login.
- The phone's direct SMB client needs a dev build. Expo Go imports files instead. The bridge is the unattended SMB watcher.
- Push to a locked phone needs an EAS project id. In-app updates work without one.
- The simulated share is for the demo. A real ASIAIR is read the same way: guest SMB, read-only, Light folders only.

## Core requirement: direct ASIAIR connection
See [docs/ASIAIR_CONNECTIVITY_REQUIREMENT.md](docs/ASIAIR_CONNECTIVITY_REQUIREMENT.md).

## For coding agents
Read [AGENTS.md](AGENTS.md) (workflow rules) and [PROGRESS.md](PROGRESS.md) (current state) before changing anything.
