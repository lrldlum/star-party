# Join-request facts for the host view: note for the Windows app

Branch/PR: `cursor/join-request-profile` (based on `cursor/theme-starlinked-palette`, PR #51). Not merged.
The server change is live on app.polaroystarparty.com once deployed; the Windows app only has to read three more fields.

## API
`GET /api/parties/{id}` (as host or co-host, the same call the party page already makes)
-> `party.access.join_requests[]`, one entry per pending request:

| field | type | meaning |
|---|---|---|
| `user_id`, `display_name`, `role`, `created_at` | as before | |
| `rating` | object or `null` | `star_hours` (sum of stars x hours of integration over their accepted, rated subs, all parties, a file counted once), `hours`, `avg_stars` (1 dp or null), `subs`, `label` (e.g. `"1.8 ★·h"`). `null` = no rated subs yet |
| `rating_label` | string | `label`, or `"No data yet"` |
| `bortle` | int 1-9 or `null` | same chip other members see: their profile class, SQM or manual value, or an estimate from their saved location. `null` = unknown |
| `bortle_source` | `"estimated"`, `"manual"`, `"sqm"` or null | |
| `bortle_label` | string | `"Bortle 4"` or `"No data yet"` |
| `calibration` | object | `{known, flats, darks, bias}`. `known=false` (and the three are null) = they have uploaded nothing yet. `known=true`: each flag is true only if they really uploaded those frames or masters |
| `calibration_label` | string | `"flats, darks"`, `"No calibration frames"` or `"No data yet"` |

Never in the payload: coordinates, SQM reading, site. Non-approvers (contributors) get the old minimal entry
(`user_id`, `display_name`, `role`, `bortle`, `created_at`), so check for `rating !== undefined`.

Rating definition: points = minutes x stars per accepted sub (`backend/app/engine/quality.py`, SPEC rig_avatars 4);
star-hours = points / 60. Code: `backend/app/join_profile.py`.

## UI spec (copy `mobile/src/JoinRequestFacts.tsx`)
Under the name line of each request (`Name · role`), three rows with a small uppercase grey key (82 px wide):
1. **RATING** `1.8 ★·h · 0.5 h imaged · avg 3.7★`
2. **BORTLE** `Bortle 4 · estimated` (source text: estimated / set by them / SQM reading)
3. **CALIBRATION** three pills: `✓ Flats` `✓ Darks` `✗ Bias`. Pill on = teal `#3D8273` border on `#203946`, white text.
   Pill off = transparent, border `#2A3A52`, grey `#7F8EA6` text.
Unknown value (null / `known=false`): show the grey italic text **No data yet**. No placeholders, no zeros, no dashes.
Approve / Deny stay on the line below.

# Rig comparison ("…" menu on each request)

New in the same PR. Wide and narrow rigs may ALWAYS mix: the comparison never blocks Approve, it only shows the gap.

## API
- List: each `join_requests[]` entry also has `has_rig` (bool) and `rig_fit` (the disparity object below, or null).
- `GET /api/parties/{party_id}/join-requests/{user_id}/rig` (host / co-host only; 404 unless that person is pending) returns:
  `{user_id, display_name, theirs, host, disparity, not_set}`
  - `theirs` / `host`: the requester's and the party host's ACTIVE rig from their profiles, or `null` if they have none.
    Fields: `name, telescope, aperture_mm, native_focal_mm, focal_mm (effective), f_ratio, reducer, camera, color, sensor_w_mm,
    sensor_h_mm, sensor_px[w,h], pixel_um, binning, mount, filters, image_scale (arcsec/px), fov_deg[w,h], fov_arcmin[w,h]`.
    A field the owner did not fill is `null`: print **Not set**. Never invent values.
  - `disparity`: `{allowed: true, label, level, bar, scale_ratio, fov_ratio, their_scale, host_scale, their_field, note}`
    - image scale = 206.265 x pixel_um x binning / focal_mm; FOV = 2 atan(sensor / (2 x focal)).
    - `scale_ratio` = larger scale / smaller scale; `fov_ratio` = ratio of the field widths (sqrt of area ratio); gap = max of the two.
    - `label`: gap <= 1.25 "Close match" (level `close`), <= 2.0 "Moderate" (`moderate`), above "Very different scale" (`far`).
      No rig on either side: label "No data yet", `level`/`bar` null.
    - `bar` 0-100 on a log scale (0 = identical, 100 = 8x or more apart).

## UI spec (copy `mobile/src/RigCompare.tsx`)
A "…" button (36x28, round border) on the right of each request's name line toggles an inline panel under it:
1. Header "Rig comparison", columns: requester name | "You (host)".
2. Rows: Scope (model, aperture), Focal length (effective mm, f/ratio, reducer), Camera (model, colour/mono), Sensor (mm and px),
   Pixel size (µm, bin), Mount, Filters, Image scale, Field of view. Missing = grey italic "Not set".
3. "SCALE GAP" bar: 8 px track `#1E2A3D`, fill = `bar` %, teal `#3D8273` (close), light violet `#A997FF` (moderate), amber `#E0A94A` (far). Never red: a big gap is not an error.
4. Bold label in the same colour, then "Image scale 3.1"/px vs 0.78"/px (4.0x) · field 4.0x apart", then the `note` in grey.
5. Teal line: "Wide and narrow rigs can mix. This never blocks a request."

# Privacy hotfix (QA B1)
`join_requests` (with name, rating, Bortle, calibration, rig fit) is now returned ONLY to the host, or to a co-host when
"Let the co-host approve too" is on. Members, spectators, outsiders and anonymous callers get `join_requests: []` and a new
`access.pending_count` (a number, no details). The same applies to `GET /api/parties` and `/api/parties/current`, which use the
same payload. Don't show requester names or Bortle to anyone who can't approve.
Calibration pills also read `calib/<member>/<rig>/raw/frames.json`, so they are right immediately after upload, before masters rebuild.
