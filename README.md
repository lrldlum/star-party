# Star Party

**Star Party lets an astronomy club or a group of friends stack their telescope frames together, live.** Everyone images the same object on the same night. Frames from each person's rig flow into one shared stack on a host computer, and the whole group watches the combined picture get deeper as the night goes on.

[![Star Party: Windows host, iPhone client, live dashboard and Sky Checker](docs/media/starparty_demo.gif)](https://app.polaroystarparty.com)

*The picture on the left is a real stack of IC 342 (89 frames of 240 s, ASI2600MC), post-processing still a work in progress. The two panels on the right are design mockups with sample data, not the live app.*

**Live app: [Star Party](https://app.polaroystarparty.com)**

## What is in this repo

| # | Feature | Status |
|---|---|---|
| 1 | Windows CUDA host app | On `main` |
| 2 | iPhone client | On `main` |
| 3 | ASIAIR import (drive picker and party-folder import over SMB, read-only) | On `main` |
| 3b | Seestar S50 / S30 import (SMB, USB/station storage, or MyWorks folder watch) | In review |
| 4 | Live dashboard | On `main` |
| 5 | Sky Checker, with a Bortle number in your profile | On `main` |
| 6 | Auto-calibration from lights | **In review**, not on `main` yet |
| 7 | GPU post-processing (gradient removal, colour calibration, deconvolution, star reduction) | **In review**, not on `main` yet |

### 1. Windows CUDA host app

The host runs on the host's own PC. It is the Star Party API in single-host mode with local files and a local SQLite database, plus the stacker. On Windows the stacker runs on the GPU through CuPy/CUDA and falls back to the CPU if CUDA is not available (`STACK_BACKEND=cpu|cuda|auto`). A Mac host with a Metal stacker is also in the tree. Frames and stacks stay in a folder on that computer. Guests can reach the host over the LAN or an optional Cloudflare tunnel.

The Windows window app (Electron) runs the same app UI in its own window and starts the host hidden. It signs in only over a private loopback listener, with a per-install secret. See [host/README.md](host/README.md), [packaging/windows/README.txt](packaging/windows/README.txt) (portable zip) and [packaging/windows/desktop/INSTALL.txt](packaging/windows/desktop/INSTALL.txt) (window app). The Windows build has so far been tested on one laptop (an ASUS TUF Gaming A15 with an RTX 2060). It is an unsigned alpha.

### 2. iPhone client

`mobile/` is an Expo (React Native) app that covers iOS and Android with one project. It handles accounts, joining a party, uploading frames, live view, chat and the leaderboard. A phone can also start **Mobile Host (2-Person)** for two friends with no Windows PC: the backend keeps the live preview stack, the party stays capped at two members, and PC/GPU hosting is still used for larger parties and full-resolution raw stacking. See [docs/MOBILE.md](docs/MOBILE.md).

### 3. ASIAIR import

The host (and the phone app) can read light frames straight off a ZWO ASIAIR over its SMB share. The host app lets you pick which ASIAIR drive to use (onboard storage, USB or SD) and imports a party's folder, skipping frames from before the party began. Access is **read-only**: Star Party lists and reads, and never writes, renames or deletes anything on the ASIAIR. See [docs/ASIAIR_CONNECTIVITY_REQUIREMENT.md](docs/ASIAIR_CONNECTIVITY_REQUIREMENT.md) and [docs/ASIAIR_STORAGE_SETUP.md](docs/ASIAIR_STORAGE_SETUP.md).

A ZWO Seestar S50 or S30 is supported the same way: Station-mode SMB, USB/station storage, or a watched `MyWorks` folder. Star Party pulls `Light_*.fit` subs and skips the device `Stacked_*.fit` files. See [docs/SEESTAR_SETUP.md](docs/SEESTAR_SETUP.md).

### 4. Live dashboard

A sidebar dashboard for the host, in full colour with a red night mode. It shows the party's live telemetry: who is imaging, upload progress, accepted and rejected frames, integration time, storage, and pause and invite actions. Design notes and mockups are in [docs/design/phase1](docs/design/phase1/SPEC.md).

### 5. Sky Checker and Bortle

A forecast for a party's site and target: cloud cover, humidity, dew point, wind, seeing and transparency, moon and darkness, and the best imaging window. Each member can set a Bortle number on their profile, either by hand, from a sky-quality-meter reading, or as an estimate from location. The estimate is a rough population model, not a satellite map or a measurement, and the app says so. See [docs/design/sky_checker](docs/design/sky_checker/SPEC.md) and [docs/sky_data_licenses.md](docs/sky_data_licenses.md).

### 6. Auto-calibration from lights (in review)

Builds calibration help from the light frames themselves when you have no calibration frames: dither detection, pedestal and hot/cold pixel maps, and a synthetic super-flat. This is open as pull requests and has not landed on `main`.

### 7. GPU post-processing (in review)

An optional chain on the live stack: gradient removal, photometric colour calibration, luminance deconvolution and star reduction, with a tile blend to avoid seams. It is open as pull requests, has had a QA round that found bugs, and has not landed on `main`.

## How it fits together

```
 ASIAIR ──SMB, read-only──▶ Host app (Windows PC, Mac)
 (SMB share)                 ├─ API in host mode (FastAPI) + SQLite
 phone / guest uploader ───▶ ├─ Stacker (CUDA, Metal or CPU)
 (resumable uploads)         ├─ Local folder: frames, stacks, previews
                             └─ Optional Cloudflare tunnel for guests
                                       │
                 iPhone / Android app, web viewer, host dashboard
```

- **Host app** (`host/`, `packaging/`): runs the API in host mode next to the stacker, pulls frames off the host's own ASIAIR, accepts guest uploads, and serves the host pages.
- **Backend** (`backend/`): the FastAPI app and the stacking engine (`backend/app/engine`). It also runs as a server with Postgres and S3-compatible storage through `docker compose`.
- **Mobile** (`mobile/`): the Expo app. It can read an ASIAIR directly and uploads frames with resumable streams.
- **How frames flow:** a light frame comes off the ASIAIR (read by the host, or by a phone or uploader beside the ASIAIR) and is uploaded to the party's stack. The engine reads the FITS header, applies bias, dark and flat calibration if the member supplied them, debayers, detects stars, registers each rig to the stack by star patterns, rejects trailed frames, and integrates with weights. Each accepted frame refreshes the live preview that members see. The output is a 32-bit linear FITS master plus a stretched preview. Details are in [docs/STACKING_ENGINE.md](docs/STACKING_ENGINE.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/STAR_PARTY.md](docs/STAR_PARTY.md).

## Quick start from source

Python 3.12 is what the Windows build pins. Run the host app with the ASIAIR, network and uploader stubs (no ASIAIR needed):

```bash
pip install -r backend/requirements.txt
PYTHONPATH=.:backend python -m host.core.run --root /tmp/starparty-home --no-browser --stubs
```

It prints the host page address (`http://127.0.0.1:8741/host/`) and a one-time sign-in link. Stop it with Ctrl-C. If port 8741 is busy, set `STARPARTY_PORT`.

Run the server stack (API, worker, Postgres, MinIO and a simulated read-only ASIAIR share) with Docker. Secrets are not in the repo: copy `.env.example` to `.env` and fill in your own values first (compose refuses to start without them).

```bash
cp .env.example .env    # then edit .env
docker compose up --build
```

Then open [http://127.0.0.1:8741](http://127.0.0.1:8741). The API, Postgres, MinIO, and the simulated ASIAIR share listen on 127.0.0.1 only.

Run the phone app:

```bash
cd mobile
npm install
npx expo start
```

Expo Go covers accounts, live fields, FITS import and uploads. Reading an ASIAIR over SMB from the phone needs a development build (see [docs/MOBILE.md](docs/MOBILE.md)).

Run the host and backend tests (the full suite is large and takes a while):

```bash
PYTHONPATH=.:backend STACK_FAKE_CUPY=1 STARPARTY_PLATFORM=fake pytest host backend -q
```

More: [Getting started](docs/GETTING_STARTED.md), [host app](host/README.md), [Windows packaging](packaging/windows/README.txt), [web-installer](installer/README.md).

## Data and privacy

- **The ASIAIR is read-only.** Star Party never writes to it.
- **Your frames stay where you put them.** On a host app, frames and stacks are in a folder on the host's computer, not in a central service.
- **Locations are optional.** If you share a location, the app uses it for altitude, the forecast and the Bortle estimate. Other members see your Bortle number and where it came from, not your coordinates.
- **Secrets are not in the repo.** Each host install generates its own random secrets. The server stack reads its secrets from `.env` and refuses to start without them or with an old published default.
- Accounts are an email and a password. This is a small-group app, not a multi-tenant observatory login.

## Data sources and credits

- **Weather:** [Open-Meteo](https://open-meteo.com/), data under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). "Weather data by Open-Meteo.com".
- **Seeing and transparency:** [7Timer!](https://7timer.info/) (non-commercial use). The forecast is free in the app for that reason.
- **Light pollution estimate:** [Natural Earth](https://www.naturalearthdata.com/) populated places (public domain).
- **Moon, sun and target altitude:** [astropy](https://www.astropy.org/).
- **Object catalog:** NGC and IC from [OpenNGC](https://github.com/mattiaverga/OpenNGC) (CC BY-SA 4.0). Sharpless, Barnard, LDN, LBN, vdB, Melotte, Collinder, Arp, Hickson, Abell and named aliases from CDS/SIMBAD (ODbL 1.0). *This research has made use of the SIMBAD database, operated at CDS, Strasbourg, France* (Wenger et al. 2000, A&AS 143, 9). Details in [backend/app/pipeline/CATALOG.md](backend/app/pipeline/CATALOG.md).

Terms, limits and what is not used are in [docs/sky_data_licenses.md](docs/sky_data_licenses.md).

## Status

This is an alpha built by one person for a small group of imagers. Known limits: the Windows host is tested on a single machine; one-shot colour is the path that was built, and mono is stacked as luminance; auto-calibration and post-processing are not merged yet. This repository does not publish store listings for the apps.

`LICENSE` records that Star Party is copyright © 2026 Polaroy Technologies LLC. All rights reserved. Website: [polaroytech.com](https://polaroytech.com). Support: `info@polaroytech.com`.

## Built with

Built with Grok Bot and Grok Build.
