# Sky data licenses

Star Party's sky checker and the Bortle number on a profile use outside data.
The API stays free for members: no subscription, no ads, and no charge for a
forecast or a Bortle class. That is what makes the non-commercial sources below
usable. If the app later takes payment or runs ads, the Open-Meteo and 7Timer
pieces have to move to a paid or self-hosted source before that happens. The
Bortle estimate does not have that limit.

Checked against the publishers' pages on 2026-12-06.

## Open-Meteo (cloud, humidity, dew point, temperature, wind, visibility)

- Product: forecast API, hourly, `cloud_cover`, `cloud_cover_low`, `cloud_cover_mid`,
  `cloud_cover_high`, `relative_humidity_2m`, `dew_point_2m`, `temperature_2m`,
  `wind_speed_10m`, `wind_gusts_10m`, `visibility`.
- Data license: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
  Sharing and adaptation are allowed, including commercial use of the data, if
  we credit Open-Meteo, link the license, and do not imply they endorse us.
- Attribution we show on every forecast: "Weather data by Open-Meteo.com",
  linked to https://open-meteo.com/. The JSON field is `attribution`.
- API access is separate from the data license. The free API is non-commercial
  only: under 10,000 calls/day, 5,000/hour and 600/minute
  (https://open-meteo.com/en/terms). Open-Meteo treats ads, subscriptions and
  paid products as commercial, even when the forecast itself is free to the
  visitor. A free community app with no ads and no subscription fits the free
  tier (https://open-meteo.com/en/license and their October 2026 licensing note).
- What we do to stay inside the limit: one request per 0.1° cell, cached for an
  hour (10 minutes if that fetch failed), no retries, an 8 second timeout, and
  the User-Agent `StarParty/1.0 (+https://app.polaroystarparty.com; sky-forecast)`.
- Commercial-use block: yes, on the free API. Redistribution of forecasts we
  already fetched is allowed under CC BY 4.0 with the attribution above. We do
  not redistribute a bulk copy.

## 7Timer! (seeing, transparency, lifted index)

- Product: ASTRO, JSON, `https://www.7timer.info/bin/api.pl`.
- Terms on the about page (https://7timer.info/about.php): the data may be used,
  redistributed and reproduced without asking, as long as the use is not
  commercial. Forecasting is not guaranteed.
- The ASTRO product page also says the data may be used in free or paid software
  without asking. Where the two pages differ, we follow the stricter about-page
  rule and keep this API free.
- Attribution is not required. We still name 7Timer and the Shanghai
  Astronomical Observatory on the forecast, and we note that the underlying
  model is NOAA GFS. NOAA's own model output is US government work; 7Timer's
  processed ASTRO product is what their terms cover, and those are the terms we
  follow.
- No published per-minute cap. The same one-hour cache and single attempt apply.
  Seeing and transparency are a 3-hour step held across the nearest hour, and
  they stop about three days out. Later hours leave those fields null.
- Commercial-use block: yes, under the about-page terms. Not used as a reason
  to drop the source, because Star Party does not charge for the forecast.

## World Atlas 2015 (Falchi et al.) — not used

The New World Atlas of Artificial Night Sky Brightness (Falchi et al. 2016,
Science Advances, doi:10.1126/sciadv.1600377) and the GFZ raster
(doi:10.5880/GFZ.1.4.2016.001) are CC BY-NC 4.0. Non-commercial sharing of a
derived grid would be allowed with attribution. We still do not ship one:

- The raster is a 2.9 GB GeoTIFF released by request, not a file we can
  honestly downsample here. Inventing atlas pixel values would be worse than
  a clearly labeled model.
- CC BY-NC blocks commercial use of the map and of derivatives. A Bortle badge
  that could not survive a future paid app is a poor fit next to a manual
  override and an SQM reading, which have no such limit.

lightpollutionmap.info's point API can read that atlas, but it needs a key the
project does not have, and the atlas layer would bring the same NC terms.
It is not called.

## Bortle estimate that we do ship

- Input: Natural Earth 1:50m populated places, `pop_max`, bundled as
  `backend/app/bortle_places.json` (latitude, longitude, population
  only). Natural Earth is public domain
  (https://www.naturalearthdata.com/about/terms-of-use/). Rebuilt with
  `backend/tools/build_bortle_grid.py`. Nothing is downloaded at runtime.
- Method: evaluated at the member's coordinates, not sampled on a coarse cell
  that can miss a city. Each place contributes
  `sqrt(population) * exp(-distance / 55 km) / (distance/10 + 1)` out to 400 km.
  Brightness in mag/arcsec² is `22 − 2.5 log10(1 + glow / 50)`, so a site with
  no town inside 400 km is 22.0 (Bortle 1) and a site on a city of about 19
  million people is about 17 (Bortle 9). Constants live in `backend/app/bortle.py`.
- This is a population model, not a satellite map and not an SQM measurement.
  It ignores lighting laws, terrain and snow. A manual class or an SQM reading
  replaces it. The profile field `bortle_method` is `population_model` for
  these estimates.
- Commercial use and redistribution: allowed. The file is our extract of
  public-domain population counts. Credit Natural Earth if that file is
  republished on its own.
- SQM to Bortle uses the usual map thresholds (mag/arcsec², inclusive, higher
  is darker): 21.99 → 1, 21.89 → 2, 21.69 → 3, 20.49 → 4, 19.50 → 5,
  18.94 → 6, 18.38 → 7, 17.80 → 8, below that → 9. Bortle's scale is
  descriptive; these edges are the approximation shared by light-pollution maps.

## DSS2 / HiPS deep-sky background (live Sky view)

- Product: a tangent-plane JPEG cutout of the Digitized Sky Survey (DSS2 color),
  generated by CDS HiPS2FITS from the HiPS `CDS/P/DSS2/color`.
- Service: `https://alasky.cds.unistra.fr/hips-image-services/hips2fits`
  (documentation: https://alasky.cds.unistra.fr/hips-image-services/hips2fits).
- DSS credit: The Digitized Sky Survey was produced at the Space Telescope
  Science Institute under U.S. Government grant NAG W-2166. HiPS packaging and
  the cutout service are provided by CDS, Strasbourg.
- hips2fits acknowledgment: "This research made use of hips2fits, a service
  provided by CDS."
- What we do: the signed-in Sky view asks our API (`GET /api/sky/survey`) for a
  cutout centered on the party target. The server fetches CDS, caches the JPEG
  for an hour, and returns 503 when the survey is off or unreachable. The
  client then keeps the dark starfield from the Bright Star Catalogue. Tests
  mock the fetch or set `STARPARTY_SKY_SURVEY=0`; they do not call CDS.
- No API key. No member coordinates are sent: the request carries the target
  RA/Dec and the chart field of view only.

## Ephemeris

Moon phase, illumination, altitude, rise and set, astronomical twilight, and
target altitude are computed in-process with astropy's built-in ERFA sun and
moon. Nothing is downloaded at runtime, and there is no data license beyond
astropy's own BSD license.

## Catalog thumbnails

Create a Star Party Step 2 shows local DSS2 color cutouts generated once with
CDS hips2fits and stored under `backend/app/static/starboard/photos`. The
Digitized Sky Survey was produced at STScI from Palomar and UK Schmidt plates.
The picker credits that source. A local star-field fallback is used if a
thumbnail cannot be loaded. Nothing is fetched from the network at runtime.
