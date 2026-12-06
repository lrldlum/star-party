# Star Party · Sky Checker + Bortle profile (design only)

Mockups (no app code, no repo edits, no GPU, no spend). One fictional data set drives every screen: **Orion party · Dark Site, ME (44.91° N 69.63° W, Bortle 3)**, tonight = Sun Dec 6, 2026, target M42, member Justin (Bortle 4 estimated).

| File | What |
|---|---|
| `sky_checker_windows.png` (+`@2x`) | Windows host app, 1280×800, **Sky** selected in the sidebar (new item under Tonight) |
| `sky_checker_iphone.png` | iPhone, 390 pt wide at 3×, full scroll length |
| `bortle_profile_windows.png` (+`@2x`) / `bortle_profile_iphone.png` | Profile screens with the Bortle card in all three states |
| `bortle_chips_context.png` | Chip on live-array rows, rig cards, party-member list (Windows + iPhone) |
| `sky_checker_moonup_state.png` | Extra state crop: a moon-up night (Wed Dec 16, 50% moon) so the Fair-by-moon rule is visible |
| `*_red.png`, `00_overview.png`, `00_overview_red.png` | Red night versions and overviews |
| `html/` | Source. `./build_all.sh` rebuilds everything. `compute_astro.py` (needs `ephem`) produced `astro.json` (dusk, dawn, moon, M42 altitude for the fictional site). It is a mockup helper only. |

Shell, tokens and build pipeline are reused from `/workspace/starparty/design/phase1/html/` (copied, untouched). v5 tokens: `--pri #F2A65E`, `--acc #62D6BE`, `--surf2 #132233`, `--line #1E3043`, glass `rgba(13,24,35,.78)`, Inter, starfield, glass cards, pill chips. The phone pages import the real v5 phone CSS. Clear Outside is a functional reference only (hour-by-hour coloured grid); no branding, layout or palette is copied.

## 1 · Sky Checker

### Where it lives
- **Windows:** new sidebar item **Sky** directly under Tonight (cloud icon). Order: Tonight, Sky, Vote, Live, Telescopes / Array, Quality (soon), Calibration, Masters, Archive (soon), Chat, Gallery (soon).
- **iPhone:** pushed from Tonight (back button reads "Tonight"). Entry point on the Tonight screen is not drawn (open question 6).

### Windows layout (1280×800)
1. Header: "Sky Checker", site chip, subtitle (party, coordinates, forecast updated time). Actions: **M42 altitude** toggle (target row + best window use the party target), **°F · mph** units chip, Refresh.
2. KPI row, four cards: **Best window tonight** (+12-cell rating strip), **Astronomical darkness** (duration, dusk and dawn, bar), **Moon** (phase glyph, illumination, phase name, rise/set line), **Party site** (name, coordinates, Bortle chip).
3. Main grid card with **day tabs** (Tonight, Mon 7, Tue 8, Wed 9; each tab carries the night's verdict icon) and a 12-column hour grid, 6 PM to 5 AM, one column per hour. Rows: **Go / no-go** (icon and word), Cloud total, Low, Mid, High, Seeing, Transparency, Humidity, Dew point (drop icon when at risk), Wind / gust, Temperature, Moon altitude, **M42 altitude** (shaded teal and bold when ≥ 30°). An amber outline with a "Best · 10 PM – 3 AM" tag marks the best window.
4. Right column: **Next nights** cards (verdict, 12-cell strip, cloud average, best window, moon %) and a "How it is rated" key.

### iPhone layout
Back / refresh / ••• · kicker "Orion party · Sky" · h1 · site + Bortle chip + coordinates · segmented day picker (each day shows verdict icon and word) · **Best tonight** hero card · summary card (darkness, moon, average cloud) · **M42 altitude chart** (30° line, best window outlined, moon line only when it is up) · **Hour by hour** table (12 rows, columns: time, go/no-go icon, total, low, mid, high cloud, seeing, transparency, RH, dew point with drop flag, wind with gust, temperature) · dew-watch banner · **Next nights** list · footnote.

### Components
`RatingDot` (22 px, three shapes), `RatingPill` (Windows row: icon + GO / FAIR / NO / TWL), `DataCell` (tinted g / m / n or neutral), `NightStrip` (12 mini rating cells), `BestWindowOverlay`, `DayTab`, `MoonGlyph`, `DarknessBar`, `AltChart`, `SiteChip`, `DewFlag` (drop icon inside the dew cell).

### Go / no-go rating (per hour)
Evaluated for hours with the sun below −18°. Result is the **worst** of the checks below (go < fair < no-go). Units are US (°F, mph); the thresholds are stored in the converted metric values for °C / km/h users.

| Factor | Go | Fair | No-go |
|---|---|---|---|
| Total cloud (low, mid, high combined as 1 − Π(1 − c)) | ≤ 20 % | 21–50 % | > 50 % |
| Transparency (1–5, 5 = best) | ≥ 3 | 2 | 1 |
| Wind / gust | ≤ 10 mph and gust ≤ 15 | ≤ 20 mph and gust ≤ 30 | above that |
| Seeing (1–5, 5 = steadiest) | ≥ 3 | 1–2 (**cap at Fair, never no-go**) | – |
| Dew (temperature − dew point) | > 7 °F | **Watch** 4–7 °F: flag only. **High** ≤ 3 °F: flag and cap at Fair (heater needed) | – |
| Moon | below the horizon, altitude < 10°, or illumination < 25 % | up ≥ 10° with illumination ≥ 25 %: **cap at Fair** (broadband) | – |
| Twilight | sun above −18°: shown as "–" and not rated | | |

- The row is **sky only**. Target altitude does not change the rating; it only shapes the **best window**.
- **Best window** = longest run of consecutive **Go** hours where the target (default M42, or the party target) is ≥ 30° at mid-hour. If the toggle is off, target altitude is ignored. No qualifying run shows "none".
- **Night verdict** (day tab and Next nights cards): Excellent ≥ 9 go hours, Good ≥ 5, Fair when go + fair hours ≥ 5, otherwise Poor.
- Tint of the other cells uses the same cut-offs (cloud, transparency, seeing, wind). Humidity tints amber at ≥ 85 % and red at ≥ 95 %. This is informational only; humidity feeds the rating through the dew spread.
- **Red night version:** colour is never the only cue. Shapes: check (Go), ! in a circle (Fair), ✕ with a dashed outline (No-go), – (Twilight). Brightness: Go = solid bright red with black glyph, Fair = dark-red fill with a solid outline, No-go = black with a dashed dim outline, Twilight = hatched. Data cells follow the same brightness order (better = brighter).

### Moon block
Illumination %, phase name, phase glyph, rise line ("Rises 6:04 AM · after dawn" or "Up at dusk · sets 11:28 PM"), altitude row in the grid (and a dashed line on the phone chart when it is up). Tonight the moon is a 3% waning crescent that rises after dawn. The moon-up state crop shows the Fair-by-moon cells.

### Data fields needed (hourly unless noted)
`site {name, lat, lon, elevation, bortle}` · per night: `astro_dusk, astro_dawn, sunset, sunrise, moon_phase_name, moon_illum_pct, moon_waxing, moonrise, moonset` · per hour (local time, 6 PM to 6 AM): `cloud_total_pct, cloud_low_pct, cloud_mid_pct, cloud_high_pct, seeing_1_5, transparency_1_5, temp, dew_point, humidity_pct, wind, gust, moon_alt_deg` and, when a target is set, `target_alt_deg` (computed on device from lat, lon and the target's RA/Dec). `updated_at`, `source`. The rating, best window and verdict are computed client-side from these so thresholds can change without a backend change. Total cloud can be taken from the provider or derived from the three layers.

### Data source (TBD for GDL)
Not decided. Candidates: **Open-Meteo** (free, hourly low/mid/high cloud, humidity, dew point, wind and gusts, temperature; no seeing or transparency, so those would be derived or come from another feed), **7Timer! ASTRO** (cloud, seeing, transparency in 3-hour steps; coarse), **Met.no** (hourly cloud layers, humidity, wind; no seeing). Likely a blend: Open-Meteo or Met.no for weather plus 7Timer for seeing and transparency. Moon and darkness math is local (ephemeris on device). Check each provider's terms for attribution and caching.

### States still to draw (spec only)
Loading skeleton grid · no party location (prompt to set one) · offline (last forecast, "updated 3 h ago", amber) · forecast older than 6 h (amber banner) · target toggle off (row hidden, best window ignores altitude) · provider without seeing and transparency (those rows show "n/a", rating ignores them).

## 2 · Bortle number on profiles

### Profile card (three states, same layout)
Card "Sky darkness": large Bortle chip, "Bortle N", class name, typical sky brightness and limiting magnitude, a source row, a **Manual override** toggle with a 1–9 picker, and an **SQM reading** field (mag/arcsec², optional).

| State | Source badge | Source row | Override | SQM |
|---|---|---|---|---|
| 1 · **Estimated** (default) | pin, "Estimated" | "Estimated from location · Bortle 4" and the home location | toggle off, picker dimmed, dot under the estimate | empty ("e.g. 21.30") |
| 2 · **Manual override** | pencil, "Manual" (amber) | "Set by you · Bortle 3" and "Location estimate is Bortle 4" | toggle on, picker active, selected cell filled and ringed, dot under the estimate, "Reset to estimate" link | empty |
| 3 · **SQM measured** | gauge, "SQM measured" (teal) | "Measured · SQM 20.85 → Bortle 5" and "Overrides manual B3 and estimate B4" | locked and dimmed, dashed ring on the derived class | filled 20.85, "→ B5" chip, date and device, Clear |

**Precedence: SQM reading › manual pick › location estimate.** Clearing the SQM falls back to the manual pick if one exists, else to the estimate. "Reset to estimate" clears the manual pick.

### Estimation from location
Look up the member's saved observing location in a light-pollution atlas (artificial zenith sky brightness), convert to mag/arcsec² and then to a Bortle class with the table below. Source TBD: a bundled offline raster (for example the Falchi et al. 2016 World Atlas, or VIIRS-derived) avoids network calls and keys; lightpollutionmap.info needs an API key. Re-estimate when the location changes. Show the estimate as a whole class, never a decimal.

### SQM to Bortle (zenith, mag/arcsec²; approximate, validate before shipping)
| Bortle | SQM range | Limiting mag (NELM) | Class name | Typical (used for estimates) |
|---|---|---|---|---|
| 1 | ≥ 21.99 | 7.6–8.0 | Excellent dark site | 21.99 |
| 2 | 21.89–21.99 | 7.1–7.5 | Typical dark site | 21.94 |
| 3 | 21.69–21.89 | 6.6–7.0 | Rural sky | 21.79 |
| 4 | 21.25–21.69 | 6.1–6.5 | Rural / suburban transition | 21.47 |
| 5 | 20.49–21.25 | 5.6–6.0 | Suburban sky | 20.87 |
| 6 | 19.50–20.49 | 5.1–5.5 | Bright suburban sky | 19.95 |
| 7 | 18.94–19.50 | 4.6–5.0 | Suburban / urban transition | 19.22 |
| 8 | 18.38–18.94 | 4.1–4.5 | City sky | 18.66 |
| 9 | < 18.38 | ≤ 4.0 | Inner-city sky | 17.9 |

Validation: SQM input accepts 16.00–22.50; outside that range show "Check the reading". Boundary values belong to the darker class (21.69 = B3).

### Chip
Pill "B4": text colour, 16 % tint fill and 50 % border from a **dark-to-bright sky scale**: B1 indigo-blue, B2 blue, B3 cyan, B4 teal, B5 lime, B6 yellow, B7 orange, B8 coral, B9 near-white. Sizes: sm (17 px, rows), default (20 px), md (26 px, cards and headers), lg (58 px, profile card). The number is always in the chip, so colour is never the only cue. **Red night:** text stays red; fill and border get brighter as the sky gets brighter (B1 black with a faint outline … B7 dark red fill, B8 and B9 solid red with black text, B9 double ring).
- **Where it appears:** profile header, profile card, live-array rows (Windows: under the name beside the last-frame age; iPhone: after the name), rig cards on Telescopes / Array, party-member list, Sky Checker site card and subtitle (party site Bortle), future: join sheet.
- **Source glyph** (only next to the chip on dense Windows rows and rig cards): pencil = manual, gauge = SQM, none = estimated. On the phone the source is the caption under the chip in the member list; long-press shows the source elsewhere.
- **Party site Bortle** (Sky Checker): the host's, or the party location's, own number. Open question 3.

### Data fields
Profile: `observing_location {label, lat, lon}`, `bortle_estimated` (int), `bortle_manual` (int or null), `sqm` (float or null), `sqm_measured_at`, `sqm_device` (optional), derived `bortle_effective` and `bortle_source` (`sqm` | `manual` | `estimated`). Party telemetry (PR #24 array rows) and member list gain `bortle` and `bortle_source` so chips need no extra call. Party: `site {name, lat, lon, bortle}`.

## Open questions
1. **Weather and seeing source** (Open-Meteo, 7Timer, Met.no, or a blend) and whether seeing and transparency are shown at all if the provider has none.
2. **Per-session location.** Is Bortle per member profile (home) or per session, for members who travel to a dark site? Proposal: profile = home default, with a per-party override at join.
3. **Party site.** Does the party have its own site (host-set, as drawn), or does Sky Checker use the host's profile location? Does a member's own Sky Checker use their own location or the party's?
4. **Atlas for the estimate** (bundled raster vs API) and refresh policy.
5. **Rating rules.** Should seeing ever be a no-go for long focal lengths? Should the moon rule be filter-aware (ignore for Ha / OIII)? Should dew risk be a no-go for members without a dew heater (needs a profile setting)? Are 30° and the 20 / 50 % cloud cut-offs right for the group?
6. **Entry point on the Tonight screen** (card, chip or tab) is not drawn.
7. **Units** follow device locale; confirm a manual units switch is wanted.
8. Whether the Bortle chip should be tappable (opens the member's profile card) on rig rows.
9. Privacy: coordinates of a member's home are sensitive. Show only the Bortle number to the party, never the home coordinates (the Windows profile shows them to the member only).

---

## Decisions (Chief Of Staff, Dec 6 2026, 3:35 PM ET)
The mockups themselves still need Justin's approval. These answers settle the open questions above.

1. **Data sources:** Open-Meteo provides clouds (total/low/mid/high), humidity, dew point, wind and gust, and temperature. 7Timer provides seeing and transparency. Moon phase, illumination, rise/set, altitude and the astronomical darkness window are computed locally on the device.
2. **Bortle scope:** the default is the member's home location. A member can override it per session for dark-site trips, and the override applies to that session only.
3. **Party site:** each party has its own site, which defaults to the host's location. The host can change it.
4. **Rating rules:**
   - Seeing alone never makes an hour no-go. On its own it caps the hour at Fair at worst.
   - The moon rule relaxes for narrowband filters (Ha, OIII, SII, and dual- or tri-band). The moon does not cap a narrowband rig's hour at Fair.
5. **Entry point:** add a "Tonight's sky" summary card on the Tonight screen. It shows the best window, the go/no-go rating and the moon, and tapping it opens Sky Checker.
6. **Privacy:** the party sees only the member's Bortle number (and its source glyph). It never sees home coordinates or location, which stay visible to the member only.

## 7Timer seeing and transparency, 1–8 mapped to the grid's 1–5

7Timer ASTRO reports seeing and transparency as integers **1 (best) through 8 (worst)**. Transparency 1 is under 0.3 mag per airmass. The Sky Checker grid uses **1 (worst) through 5 (best)**, the same direction as a visual scale where a higher number is a better sky. The device maps a 7Timer step onto that grid before the go / fair / no-go rules (seeing ≥ 3 is Go, 1–2 caps the hour at Fair and never makes it No-go; transparency ≥ 3 is Go, 2 is Fair, 1 is No-go):

| 7Timer (1 best … 8 worst) | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
| Grid (5 best … 1 worst) | 5 | 5 | 4 | 3 | 2 | 2 | 1 | 1 |

A missing 7Timer step stays null and that check is left out of the hour. The map is `TO_FIVE = [5, 5, 4, 3, 2, 2, 1, 1]` indexed by the 7Timer value minus one, in `mobile/src/skyRating.ts` and `backend/app/static/host/sky_rating.js`.
